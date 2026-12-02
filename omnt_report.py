#!/usr/bin/env python3
"""
OMNT Report – statistische Auswertung eines Messtags.

Liest alle OMNT-Messwerte eines Tages aus der InfluxDB (oder aus einem Ordner mit
OMNT-Logdateien), rechnet je Fahrt (measurement_name) und Gerät die Kennzahlen
(Median, Perzentile, Ausreißer, Anteile, Roaming, Verbindungsabbrüche …) und schreibt
einen HTML-Bericht und eine CSV-Datei.

    python3 omnt_report.py 2026-11-17
    python3 omnt_report.py 2026-11-17 --logs ~/omnt_logs     # ohne Datenbank
    python3 omnt_report.py                                   # fragt nach dem Datum

Nur Python-Standardbibliothek (Python ≥ 3.11).
"""
from __future__ import annotations

import argparse
import bisect
import csv
import gzip
import html
import io
import json
import math
import os
import re
import subprocess
import sys
try:
    import tomllib
except ModuleNotFoundError:          # Python < 3.11 (z. B. /usr/bin/python3 auf macOS)
    tomllib = None
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import i18n

VERSION = "0.9.0"
HERE = Path(__file__).resolve().parent
TZ = ZoneInfo("Europe/Berlin")

# Android meldet „kein Wert“ als Integer.MAX_VALUE bzw. MIN_VALUE
SENTINELS = {2147483647, -2147483648, 9223372036854775807}

# Was je Measurement gelesen wird: Felder und Tags (außer measurement_name/device)
WANTED = {
    "SignalStrength": {"fields": ["RSRP", "RSRQ", "RSSNR", "SSRSRP", "SSRSRQ", "SSSINR", "CQI"], "tags": []},
    "CellInformation": {"fields": ["IsRegistered", "CellType", "CellConnectionStatus", "PCI", "MCC", "MNC",
                                   "Bands", "ARFCN", "NRARFCN", "RSRP", "RSRQ", "RSSNR", "SSRSRP", "SSRSRQ", "SSSINR"],
                        "tags": ["CI"]},
    "NetworkInformation": {"fields": ["NetworkOperatorName", "SimOperatorName", "DataState"], "tags": []},
    "Location": {"fields": ["latitude", "longitude", "accuracy", "speed"], "tags": []},
    "InterfaceThroughput": {"fields": ["downSpeed_kbps", "upSpeed_kbps", "MobileRxBytes", "MobileTxBytes"], "tags": []},
    "Ping": {"fields": ["rtt", "icmp_seq"], "tags": ["toHost"]},
    "Iperf3": {"fields": ["bits_per_second", "jitter_ms", "lost_percent"],
               "tags": ["sender", "run_uid", "protocol", "bandwidth", "bidir", "reversed"]},
}

# SignalStrength-Werte, die länger als FROZEN_S Sekunden exakt gleich bleiben, gelten als eingefroren:
# Android liefert dann keine neuen Werte (z. B. gesperrter Bildschirm), OMNT schreibt den letzten Wert weiter.
FROZEN_S = 30
SIG_KEYS = ("RSRP", "RSRQ", "RSSNR", "SSRSRP", "SSRSRQ", "SSSINR", "CQI")

# Höchste plausible Datenrate aus den Bytezählern (Mbit/s); darüber = Zählersprung
MAX_RATE_MBPS = 5000

# Plausible Wertebereiche; alles außerhalb gilt als ungültig (zusätzlich zu den Sentinels)
VALID_RANGE = {
    "RSRP": (-156, -31), "SSRSRP": (-156, -31),
    "RSRQ": (-43, 20), "SSRSRQ": (-43, 20),
    "RSSNR": (-23, 40), "SSSINR": (-23, 40),
    "CQI": (0, 15),
}

# Klassen (übliche Faustregeln); Grenzen jeweils „ab“, absteigend
CLASSES = {
    "RSRP": [(-80, "sehr gut ≥ −80"), (-90, "gut −80…−90"), (-100, "mittel −90…−100"), (-999, "schlecht < −100")],
    "SINR": [(20, "sehr gut > 20"), (13, "gut 13…20"), (0, "mittel 0…13"), (-999, "schlecht < 0")],
    "RSRQ": [(-10, "gut ≥ −10"), (-15, "mittel −10…−15"), (-999, "schlecht < −15")],
}

METRIC_INFO = {
    # key: (Bezeichnung, Einheit)
    "RSRP": ("RSRP LTE", "dBm"), "RSRQ": ("RSRQ LTE", "dB"), "RSSNR": ("SINR LTE (RSSNR)", "dB"),
    "SSRSRP": ("SS-RSRP 5G NR", "dBm"), "SSRSRQ": ("SS-RSRQ 5G NR", "dB"), "SSSINR": ("SS-SINR 5G NR", "dB"),
    "CQI": ("CQI (SignalStrength)", ""),
    "SIG_RSRP": ("RSRP LTE (SignalStrength)", "dBm"), "SIG_RSRQ": ("RSRQ LTE (SignalStrength)", "dB"),
    "SIG_RSSNR": ("SINR LTE (SignalStrength)", "dB"), "SIG_SSRSRP": ("SS-RSRP 5G NR (SignalStrength)", "dBm"),
    "SIG_SSRSRQ": ("SS-RSRQ 5G NR (SignalStrength)", "dB"), "SIG_SSSINR": ("SS-SINR 5G NR (SignalStrength)", "dB"),
    "rtt": ("Ping RTT", "ms"),
    "dl_mbps": ("Link-Bandbreite Download (Android-Schätzung)", "Mbit/s"),
    "ul_mbps": ("Link-Bandbreite Upload (Android-Schätzung)", "Mbit/s"),
    "rx_kbps": ("Datenverkehr Download (gemessen)", "Mbit/s"),
    "tx_kbps": ("Datenverkehr Upload (gemessen)", "Mbit/s"),
    "accuracy": ("GPS-Genauigkeit", "m"),
    "speed_kmh": ("Geschwindigkeit", "km/h"),
    "outage_s": ("Dauer Verbindungsabbruch", "s"),
}


# ============================================================================ Hilfen

class ReportError(Exception):
    """Fehler mit verständlicher Meldung (CLI: Ausgabe + Exit 1, GUI: Anzeige)."""

    def __init__(self, msg: str, suggestions: dict | None = None):
        super().__init__(msg)
        self.suggestions = suggestions or {}


def die(msg: str) -> None:
    raise ReportError(msg)


def fmt_num(v, nd=1) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "–"
    if isinstance(v, float) and 0 < abs(v) < 0.1:
        return f"{v:.3f}"
    if isinstance(v, int) or (isinstance(v, float) and v.is_integer() and abs(v) >= 100):
        return f"{int(round(v))}"
    return f"{v:.{nd}f}"


def fmt_dur(seconds: float | None) -> str:
    if seconds is None:
        return "–"
    s = int(round(seconds))
    h, rest = divmod(s, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d} h" if h else f"{m}:{s:02d} min"


def fmt_time(ms: int | None) -> str:
    if ms is None:
        return "–"
    return datetime.fromtimestamp(ms / 1000, TZ).strftime("%H:%M:%S")


def to_value(raw: str):
    """Feldwert aus Line Protocol oder InfluxDB-CSV in Python-Typ wandeln."""
    if raw is None:
        return None
    if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
        return raw[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    if raw in ("t", "T", "true", "True", "TRUE"):
        return True
    if raw in ("f", "F", "false", "False", "FALSE"):
        return False
    s = raw[:-1] if raw[-1:] in ("i", "u") and raw[:-1].lstrip("+-").isdigit() else raw
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        return raw


def num(v):
    """Zahl oder None (Sentinels, Strings, NaN → None)."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        if isinstance(v, float) and math.isnan(v):
            return None
        if (isinstance(v, int) or v.is_integer()) and int(v) in SENTINELS:
            return None
        return v
    return None


def valid_metric(key: str, v):
    v = num(v)
    if v is None:
        return None
    lo_hi = VALID_RANGE.get(key)
    if lo_hi and not (lo_hi[0] <= v <= lo_hi[1]):
        return None
    return v


def percentile(sorted_vals: list[float], p: float) -> float:
    """Lineare Interpolation (wie numpy 'linear' / Excel QUANTIL.INKL)."""
    n = len(sorted_vals)
    if n == 1:
        return float(sorted_vals[0])
    k = (n - 1) * p / 100.0
    f = math.floor(k)
    c = min(f + 1, n - 1)
    return sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)


CDF_STEPS = [i / 2 for i in range(201)]          # Perzentile 0, 0,5, 1, … 100 für CDF-Kurven
Z95 = 1.959964


def lag1_autocorr(series: list[float]) -> float:
    """Autokorrelation erster Ordnung einer zeitlich geordneten Reihe (0 bei zu wenig Daten)."""
    n = len(series)
    if n < 3:
        return 0.0
    m = sum(series) / n
    den = sum((x - m) ** 2 for x in series)
    if den == 0:
        return 0.0
    return sum((series[i] - m) * (series[i + 1] - m) for i in range(n - 1)) / den


def describe(values: list[float], series: bool = True) -> dict | None:
    """Kennzahlen inkl. Ausreißer nach Tukey und 95-%-Konfidenzintervallen.

    values in zeitlicher Reihenfolge (series=True): aufeinanderfolgende Messpunkte hängen voneinander ab.
    Die effektive Stichprobengröße n_eff = n·(1 − ρ)/(1 + ρ) (AR(1)-Näherung, ρ = Autokorrelation 1. Ordnung)
    ersetzt n in den Konfidenzintervallen – sonst wären sie viel zu schmal.
    Median-KI: verteilungsfrei über Ordnungsstatistiken (Rang n/2 ± 1,96·n/(2·√n_eff)).
    """
    ordered = [v for v in values if v is not None]
    vals = sorted(ordered)
    n = len(vals)
    if n == 0:
        return None
    mean = sum(vals) / n
    std = math.sqrt(sum((v - mean) ** 2 for v in vals) / (n - 1)) if n > 1 else 0.0
    q1, med, q3 = percentile(vals, 25), percentile(vals, 50), percentile(vals, 75)
    iqr = q3 - q1
    lo_f, hi_f = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    low = [v for v in vals if v < lo_f]
    high = [v for v in vals if v > hi_f]
    rho = max(0.0, min(0.99, lag1_autocorr(ordered))) if series else 0.0
    n_eff = max(1.0, n * (1 - rho) / (1 + rho))
    ci_med = ci_mean = None
    if n_eff >= 6:
        half = Z95 * n / (2 * math.sqrt(n_eff))
        i_lo = max(0, int(math.floor((n - 1) / 2 - half)))
        i_hi = min(n - 1, int(math.ceil((n - 1) / 2 + half)))
        ci_med = (vals[i_lo], vals[i_hi])
        se = std / math.sqrt(n_eff)
        ci_mean = (mean - Z95 * se, mean + Z95 * se)
    return {
        "n": n, "min": vals[0], "p5": percentile(vals, 5), "p25": q1, "median": med, "mean": mean,
        "p75": q3, "p95": percentile(vals, 95), "max": vals[-1], "std": std, "iqr": iqr,
        "fence_lo": lo_f, "fence_hi": hi_f,
        "out_low": len(low), "out_high": len(high), "out_pct": 100.0 * (len(low) + len(high)) / n,
        "out_low_ex": low[:5], "out_high_ex": high[-5:],
        "rho": rho, "n_eff": n_eff, "ci_median": ci_med, "ci_mean": ci_mean,
        "cdf": [percentile(vals, p) for p in CDF_STEPS],
    }


def classify(values: list[float], scheme: str, strict_upper: bool = False) -> list[tuple[str, int, float]]:
    vals = [v for v in values if v is not None]
    if not vals:
        return []
    bounds = CLASSES[scheme]
    counts = Counter()
    for v in vals:
        for thr, label in bounds:
            if (v > thr) if (strict_upper and thr == bounds[0][0]) else (v >= thr):
                counts[label] += 1
                break
    return [(label, counts[label], 100.0 * counts[label] / len(vals)) for _, label in bounds]


def haversine_m(lat1, lon1, lat2, lon2) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def norm_op(s) -> str:
    return (s or "").strip().lower() if isinstance(s, str) else ""


# ============================================================================ Datenquellen

def day_range(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, dtime(0, 0), TZ)
    return start, start + timedelta(days=1)


def load_config(path: Path | None) -> dict:
    candidates = [path] if path else [HERE / "config.toml", Path.home() / ".config/omnt-report/config.toml"]
    for p in candidates:
        if p and p.is_file():
            if tomllib:
                with open(p, "rb") as fh:
                    cfg = tomllib.load(fh)
            else:
                cfg = simple_toml(p.read_text(encoding="utf-8"))
            db = cfg.get("influxdb", {})
            missing = [k for k in ("url", "org", "bucket", "token") if not db.get(k)]
            if missing:
                die(f"In {p} fehlt unter [influxdb]: {', '.join(missing)}")
            cfg["_path"] = str(p)
            return cfg
    die("Keine config.toml gefunden. Kopiere config.example.toml nach config.toml und trage "
        "URL, Org, Bucket und Token ein – oder nutze --logs ORDNER für die Auswertung ohne Datenbank.")


def simple_toml(text: str) -> dict:
    """Minimaler TOML-Leser für [abschnitt] und key = "wert" / Zahl (Ersatz für tomllib)."""
    cfg: dict = {}
    cur = cfg
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^\[([^\]]+)\]", line)
        if m:
            cur = cfg.setdefault(m.group(1).strip(), {})
            continue
        k, sep, v = line.partition("=")
        if not sep:
            continue
        v = v.strip()
        m = re.match(r'^"((?:[^"\\]|\\.)*)"', v)
        if m:
            v = m.group(1).replace('\\"', '"').replace("\\\\", "\\")
        else:
            v = v.split("#", 1)[0].strip()
            v = int(v) if v.lstrip("-").isdigit() else v
        cur[k.strip()] = v
    return cfg


def flux_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def flux_iso(d: datetime) -> str:
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_query(bucket: str, meas: str, start: datetime, stop: datetime,
                runs: list[str], device: str | None) -> str:
    w = WANTED[meas]
    fields = " or ".join(f"r._field == {flux_str(f)}" for f in w["fields"])
    flt = [f"r._measurement == {flux_str(meas)}"]
    if runs:
        flt.append(" or ".join(f"r.measurement_name == {flux_str(x)}" for x in runs))
    if device:
        flt.append(f"r.device == {flux_str(device)}")
    keep = ["_time", "_field", "_value", "measurement_name", "device"] + w["tags"]
    return (
        f"from(bucket: {flux_str(bucket)})\n"
        f"  |> range(start: {flux_iso(start)}, stop: {flux_iso(stop)})\n"
        f"  |> filter(fn: (r) => {' and '.join('(' + x + ')' for x in flt)})\n"
        f"  |> filter(fn: (r) => {fields})\n"
        f"  |> keep(columns: {json.dumps(keep)})\n"
    )


def parse_flux_csv(text: str):
    """InfluxDB-CSV (ohne Annotationen, Header je Tabelle) → Zeilen als dict."""
    header = None
    for row in csv.reader(io.StringIO(text)):
        if not row or all(c == "" for c in row):
            header = None
            continue
        if row[0].startswith("#"):
            continue
        if header is None or (len(row) > 2 and row[1] == "result" and row[2] == "table"):
            header = row
            continue
        yield dict(zip(header, row))


def rfc3339_ms(s: str) -> int:
    # 2026-11-17T14:20:19.123Z  (Nachkommastellen variabel)
    m = re.match(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d+))?Z$", s)
    if not m:
        return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)
    base = datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    frac = (m.group(2) or "0")[:3].ljust(3, "0")
    return int(base.timestamp()) * 1000 + int(frac)


def flux_query(cfg: dict, q: str) -> str:
    db = cfg["influxdb"]
    url = db["url"].rstrip("/") + "/api/v2/query?org=" + urllib.request.quote(db["org"])
    body = json.dumps({"query": q, "type": "flux",
                       "dialect": {"header": True, "annotations": [], "delimiter": ","}}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Token {db['token']}", "Content-Type": "application/json",
        "Accept": "application/csv", "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
    except urllib.error.HTTPError as e:
        die(f"InfluxDB antwortet mit HTTP {e.code}: {e.read().decode(errors='replace')[:300]}")
    except (urllib.error.URLError, OSError) as e:
        die(f"InfluxDB nicht erreichbar ({getattr(e, 'reason', e)}). Netzwerk bzw. VPN prüfen "
            f"oder --logs ORDNER nutzen.")
    return raw.decode("utf-8", errors="replace")


# Für die Liste der Messreihen genügt je Measurement ein Feld
LIST_PROBES = [("SignalStrength", "RSRP"), ("Location", "latitude"), ("Ping", "rtt"), ("Iperf3", "bits_per_second")]


def list_runs_db(cfg: dict, start: datetime, stop: datetime, device: str | None) -> list[dict]:
    probe = " or ".join(f"(r._measurement == {flux_str(m)} and r._field == {flux_str(f)})" for m, f in LIST_PROBES)
    dev = f"\n  |> filter(fn: (r) => r.device == {flux_str(device)})" if device else ""
    q = (f"d = from(bucket: {flux_str(cfg['influxdb']['bucket'])})\n"
         f"  |> range(start: {flux_iso(start)}, stop: {flux_iso(stop)})\n"
         f"  |> filter(fn: (r) => {probe}){dev}\n"
         f"  |> keep(columns: [\"_time\", \"_measurement\", \"measurement_name\", \"device\"])\n"
         f"  |> group(columns: [\"measurement_name\", \"device\", \"_measurement\"])\n"
         f"union(tables: [d |> first(column: \"_time\"), d |> last(column: \"_time\")])\n")
    runs: dict[tuple, dict] = {}
    for rec in parse_flux_csv(flux_query(cfg, q)):
        key = (rec.get("measurement_name", ""), rec.get("device", ""))
        t = rfc3339_ms(rec["_time"])
        r = runs.setdefault(key, {"run": key[0], "device": key[1], "first": t, "last": t, "kinds": set()})
        r["first"], r["last"] = min(r["first"], t), max(r["last"], t)
        r["kinds"].add(rec.get("_measurement", ""))
    return sorted(runs.values(), key=lambda r: r["first"])


def list_runs_data(data: dict[str, list[dict]]) -> list[dict]:
    runs: dict[tuple, dict] = {}
    for meas, rows in data.items():
        for x in rows:
            key = (x["run"], x["device"])
            r = runs.setdefault(key, {"run": key[0], "device": key[1], "first": x["t"], "last": x["t"], "kinds": set()})
            r["first"], r["last"] = min(r["first"], x["t"]), max(r["last"], x["t"])
            r["kinds"].add(meas)
    return sorted(runs.values(), key=lambda r: r["first"])


def print_run_list(runs: list[dict], header: str) -> None:
    print(header)
    if not runs:
        print("  (keine)")
        return
    w = max(len(r["run"] or "(ohne Namen)") for r in runs)
    for r in runs:
        a = datetime.fromtimestamp(r["first"] / 1000, TZ)
        b = datetime.fromtimestamp(r["last"] / 1000, TZ)
        kinds = ", ".join(k for k in ("SignalStrength", "Location", "Ping", "Iperf3") if k in r["kinds"])
        kinds = kinds.replace("SignalStrength", "Signal").replace("Location", "GPS")
        end = b.strftime("%H:%M" if b.date() == a.date() else "%d.%m.%Y %H:%M")
        print(f"  {(r['run'] or '(ohne Namen)'):<{w}}  {r['device'] or '?':<12} {a:%d.%m.%Y %H:%M} – {end}  "
              f"({fmt_dur((r['last'] - r['first']) / 1000)}; {kinds})")


def fetch_db(cfg: dict, start: datetime, stop: datetime, runs: list[str], device: str | None) -> dict[str, list[dict]]:
    db = cfg["influxdb"]
    data: dict[str, list[dict]] = {}
    for meas, w in WANTED.items():
        print(f"  lade {meas} …", end="", flush=True)
        text = flux_query(cfg, build_query(db["bucket"], meas, start, stop, runs, device))
        rows: dict[tuple, dict] = {}
        for rec in parse_flux_csv(text):
            if (runs and rec.get("measurement_name") not in runs) or (device and rec.get("device") != device):
                continue
            t = rfc3339_ms(rec["_time"])
            tagvals = tuple(rec.get(k, "") for k in w["tags"])
            key = (t, rec.get("measurement_name", ""), rec.get("device", ""), tagvals)
            row = rows.get(key)
            if row is None:
                row = {"t": t, "run": rec.get("measurement_name", ""), "device": rec.get("device", "")}
                row.update(zip(w["tags"], tagvals))
                rows[key] = row
            row[rec["_field"]] = to_value(rec["_value"])
        data[meas] = sorted(rows.values(), key=lambda r: r["t"])
        print(f" {len(data[meas])} Zeitpunkte")
    return data


# --- Logdateien (OMNT Line Protocol, Zeitstempel in ms)

def _split_unescaped(s: str, sep: str, respect_quotes: bool = False) -> list[str]:
    parts, buf, i, in_q = [], [], 0, False
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            buf.append(s[i:i + 2]); i += 2; continue
        if respect_quotes and c == '"':
            in_q = not in_q
        if c == sep and not in_q:
            parts.append("".join(buf)); buf = []
        else:
            buf.append(c)
        i += 1
    parts.append("".join(buf))
    return parts


def _find_space(s: str, start: int, respect_quotes: bool) -> int:
    i, in_q = start, False
    while i < len(s):
        c = s[i]
        if c == "\\":
            i += 2; continue
        if respect_quotes and c == '"':
            in_q = not in_q
        elif c == " " and not in_q:
            return i
        i += 1
    return -1


def parse_lp_line_any(line: str) -> bool:
    """Formal gültige Zeile mit 13-stelligem Zeitstempel (Measurement egal)."""
    tag_end = _find_space(line, 0, False)
    field_end = _find_space(line, tag_end + 1, True) if tag_end > 0 else -1
    ts = line[field_end + 1:].strip() if field_end > 0 else ""
    return len(ts) == 13 and ts.isdigit()


def parse_lp_line(line: str):
    tag_end = _find_space(line, 0, False)
    if tag_end < 0:
        return None
    field_end = _find_space(line, tag_end + 1, True)
    if field_end < 0:
        return None
    ts = line[field_end + 1:].strip()
    if not (len(ts) == 13 and ts.isdigit()):
        return None
    parts = _split_unescaped(line[:tag_end], ",")
    meas = parts[0]
    if meas not in WANTED:
        return None
    tags = {}
    for p in parts[1:]:
        k, sep, v = p.partition("=")
        if not sep:
            return None
        tags[k] = v.replace("\\ ", " ").replace("\\,", ",").replace("\\=", "=")
    fields = {}
    for f in _split_unescaped(line[tag_end + 1:field_end], ",", True):
        k, sep, v = f.partition("=")
        if not sep or not v:
            return None
        fields[k] = to_value(v)
    return meas, tags, fields, int(ts)


_LOG_CACHE: dict = {}     # Ordner → (Dateistand, eingelesene Daten); spart erneutes Einlesen in der Oberfläche


def _parse_folder(folder: Path) -> dict[str, list[dict]]:
    """Alle Logdateien eines Ordners einlesen (ohne Filter). Ergebnis wird zwischengespeichert, solange sich
    keine Datei ändert (Name, Größe, Änderungszeit)."""
    files = sorted(p for p in folder.rglob("*") if p.is_file() and re.search(r"\.(txt(_\d+)?|lp)$", p.name))
    if not files:
        die(f"Keine OMNT-Logdateien (*.txt, *.txt_1, *.lp) in {folder}")
    stamp = tuple((str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in files)
    cached = _LOG_CACHE.get(str(folder))
    if cached and cached[0] == stamp:
        return cached[1]
    data: dict[str, dict[tuple, dict]] = defaultdict(dict)
    n_lines = n_bad = n_other = 0
    known = {"NetworkInformation", "InterfaceThroughput", "SignalStrength", "CellInformation", "IPAddressInformation",
             "Location", "BuildInformation", "BatteryInformation", "Ping", "Iperf3"}
    for p in files:
        with open(p, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.rstrip("\r\n")
                if not line:
                    continue
                n_lines += 1
                parsed = parse_lp_line(line)
                if not parsed:
                    if line.split(",", 1)[0] in known and parse_lp_line_any(line):
                        n_other += 1      # gültig, wird für die Auswertung nicht gebraucht
                    else:
                        n_bad += 1
                    continue
                meas, tags, fields, t = parsed
                r, d = tags.get("measurement_name", ""), tags.get("device", "")
                w = WANTED[meas]
                tagvals = tuple(tags.get(k, "") for k in w["tags"])
                key = (t, r, d, tagvals)
                row = data[meas].setdefault(key, {"t": t, "run": r, "device": d, **dict(zip(w["tags"], tagvals))})
                row.update({k: v for k, v in fields.items() if k in w["fields"]})
    print(f"  {len(files)} Dateien, {n_lines} Zeilen; {n_other} ohne Bedeutung für die Auswertung "
          f"(Akku, Build, IP-Adressen), {n_bad} fehlerhaft übersprungen")
    result = {m: sorted(data[m].values(), key=lambda r: r["t"]) for m in WANTED}
    _LOG_CACHE.clear()
    _LOG_CACHE[str(folder)] = (stamp, result)
    return result


def load_logs(folder: Path, start: datetime | None, stop: datetime | None, runs: list[str],
              device: str | None) -> dict[str, list[dict]]:
    t0 = int(start.timestamp() * 1000) if start else 0
    t1 = int(stop.timestamp() * 1000) if stop else 1 << 62
    out = {}
    for meas, rows in _parse_folder(folder).items():
        i = bisect.bisect_left([r["t"] for r in rows], t0) if t0 else 0
        sel = []
        for r in rows[i:]:
            if r["t"] >= t1:
                break
            if (runs and r["run"] not in runs) or (device and r["device"] != device):
                continue
            sel.append(r)
        out[meas] = sel
    return out


# ============================================================================ Auswertung

class LocIndex:
    """Nächster GPS-Punkt zu einem Zeitpunkt (für Karte und „nur Fahrt“-Filter)."""

    def __init__(self, locs: list[dict]):
        self.locs = [l for l in locs if num(l.get("latitude")) is not None and num(l.get("longitude")) is not None]
        self.ts = [l["t"] for l in self.locs]

    def near(self, t: int, max_dt_ms: int = 5000):
        if not self.ts:
            return None
        i = bisect.bisect_left(self.ts, t)
        best = None
        for j in (i - 1, i):
            if 0 <= j < len(self.ts):
                dt = abs(self.ts[j] - t)
                if dt <= max_dt_ms and (best is None or dt < best[0]):
                    best = (dt, self.locs[j])
        return best[1] if best else None


def frozen_indices(rows: list[dict], keys: tuple, min_s: float) -> set[int]:
    """Indizes von Messpunkten, deren Werte (alle keys) seit mehr als min_s Sekunden exakt gleich sind.
    Der erste Punkt eines solchen Laufs bleibt (das ist der Zeitpunkt, an dem der Wert tatsächlich gemeldet wurde)."""
    out: set[int] = set()
    start = 0
    for i in range(1, len(rows) + 1):
        if i < len(rows) and tuple(rows[i].get(k) for k in keys) == tuple(rows[start].get(k) for k in keys):
            continue
        if (rows[i - 1]["t"] - rows[start]["t"]) / 1000 > min_s:
            out.update(range(start + 1, i))
        start = i
    return out


def time_weights(ts: list[int], cap_s: float = 30.0) -> list[float]:
    """Gewicht je Messpunkt = Zeit bis zum nächsten Punkt (gedeckelt), letzter = Median."""
    if not ts:
        return []
    d = [min((ts[i + 1] - ts[i]) / 1000.0, cap_s) for i in range(len(ts) - 1)]
    tail = sorted(d)[len(d) // 2] if d else 1.0
    return d + [tail]


def analyze_group(data: dict[str, list[dict]], moving_only: bool) -> dict:
    res: dict = {"metrics": {}, "classes": {}, "facts": {}, "events": [], "notes": [], "map": [], "iperf": [], "ping": []}
    locs = data.get("Location", [])
    li = LocIndex(locs)

    def moving(t: int) -> bool:
        if not moving_only:
            return True
        loc = li.near(t)
        sp = num(loc.get("speed")) if loc else None
        return sp is not None and sp >= 1.0

    # --- Strecke, Dauer, GPS
    all_ts = [r["t"] for rows in data.values() for r in rows]
    if all_ts:
        a_, b_ = (datetime.fromtimestamp(x / 1000, TZ) for x in (min(all_ts), max(all_ts)))
        res["date"] = a_.date().isoformat()
        res["facts"]["Beginn"] = a_.strftime("%d.%m.%Y %H:%M:%S")
        res["facts"]["Ende"] = b_.strftime("%H:%M:%S" if a_.date() == b_.date() else "%d.%m.%Y %H:%M:%S")
        res["facts"]["Dauer"] = fmt_dur((max(all_ts) - min(all_ts)) / 1000)
    good = [l for l in li.locs if (num(l.get("accuracy")) or 999) <= 20]
    dist = 0.0
    for a, b in zip(good, good[1:]):
        dt = (b["t"] - a["t"]) / 1000
        if 0 < dt <= 30:
            d = haversine_m(a["latitude"], a["longitude"], b["latitude"], b["longitude"])
            if d / dt <= 70:  # > 250 km/h: GPS-Sprung
                dist += d
    res["dist_km"] = dist / 1000
    # Spur für die Rasterzellen (km der Referenz; ohne GPS-Sprünge): [Breite, Länge, Zeit, Geschwindigkeit m/s]
    track = []
    for l in good:
        if track:
            dt = (l["t"] - track[-1][2]) / 1000
            if dt <= 0 or haversine_m(track[-1][0], track[-1][1], l["latitude"], l["longitude"]) / dt > 70:
                continue
        track.append([l["latitude"], l["longitude"], l["t"], num(l.get("speed"))])
    res["track"] = track
    seg_vals: list[tuple[int, dict]] = []      # (Zeit, {Metrik: Wert}) für die ortsbezogene Auswertung
    res["facts"]["Strecke"] = f"{dist / 1000:.2f} km" if li.locs else "– (keine GPS-Daten)"
    speeds = [num(l.get("speed")) for l in li.locs]
    speeds = [s for s in speeds if s is not None]
    if speeds:
        res["facts"]["Anteil Stillstand (< 3,6 km/h)"] = f"{100 * sum(1 for s in speeds if s < 1) / len(speeds):.0f} %"
        res["metrics"]["speed_kmh"] = describe([s * 3.6 for s in speeds])
    acc = [num(l.get("accuracy")) for l in li.locs]
    res["metrics"]["accuracy"] = describe([a for a in acc if a is not None])
    if acc and any(a is not None and a > 20 for a in acc):
        share = 100 * sum(1 for a in acc if a is not None and a > 20) / len(acc)
        res["notes"].append(f"{share:.1f} % der GPS-Punkte ungenauer als 20 m (für Strecke und Karte ignoriert).")

    # --- SignalStrength: eingefrorene Werte erkennen und verwerfen
    ss_all = data.get("SignalStrength", [])
    frozen = frozen_indices(ss_all, SIG_KEYS, FROZEN_S)
    ss = [r for i, r in enumerate(ss_all) if i not in frozen and moving(r["t"])]
    if ss_all:
        share = 100 * len(frozen) / len(ss_all)
        res["frozen_pct"] = share
        res["facts"]["SignalStrength eingefroren"] = f"{share:.0f} % ({len(frozen)} von {len(ss_all)} Messpunkten verworfen)"
        if share >= 20:
            res["notes"].append(f"{share:.0f} % der SignalStrength-Werte waren eingefroren (länger als {FROZEN_S} s exakt "
                                f"gleich) und sind verworfen. Android hat OMNT keine neuen Werte geliefert, z. B. bei "
                                f"gesperrtem Bildschirm. Hauptquelle der Signalwerte ist deshalb die registrierte Zelle "
                                f"aus CellInformation.")
    for key in SIG_KEYS:
        vals = [valid_metric(key, r.get(key)) for r in ss]
        d = describe(vals)
        if d:
            d["invalid"] = sum(1 for r in ss if key in r) - d["n"]
        res["metrics"]["CQI" if key == "CQI" else "SIG_" + key] = d

    # --- Registrierte Zelle (CellInformation) je Zeitpunkt: Hauptquelle für Signalwerte und Technik
    by_t: dict[int, list[dict]] = defaultdict(list)
    for r in data.get("CellInformation", []):
        by_t[r["t"]].append(r)
    samples = []
    for t in sorted(by_t):
        rows = by_t[t]
        reg = [c for c in rows if c.get("IsRegistered") is True]
        prim = next((c for c in reg if num(c.get("CellConnectionStatus")) == 1), reg[0] if reg else None)
        ptype = prim.get("CellType") if prim else None
        # NR als Zweitzelle (5G NSA): CellConnectionStatus 2 = SECONDARY; Android meldet sie meist ohne Messwerte
        nr_cells = [c for c in rows if c.get("CellType") == "NR" and c is not prim
                    and (num(c.get("CellConnectionStatus")) == 2 or c.get("IsRegistered") is True)]
        tech = ("5G SA" if ptype == "NR" else "5G NSA (LTE + NR)" if ptype == "LTE" and nr_cells
                else ptype or "keine registrierte Zelle")
        lte = {k: valid_metric(k, prim.get(k)) for k in ("RSRP", "RSRQ", "RSSNR")} if ptype == "LTE" else {}
        nr = {}
        for c in ([prim] if ptype == "NR" else []) + nr_cells:
            v = valid_metric("SSRSRP", c.get("SSRSRP"))
            if v is not None:      # SS-SINR nur zusammen mit gültigem SS-RSRP (sonst oft Platzhalter 0)
                nr = {"SSRSRP": v, "SSRSRQ": valid_metric("SSRSRQ", c.get("SSRSRQ")),
                      "SSSINR": valid_metric("SSSINR", c.get("SSSINR"))}
                break
        samples.append({"t": t, "prim": prim, "ptype": ptype, "tech": tech, "lte": lte, "nr": nr,
                        "nr_src": "CellInformation" if nr else None})
    cell_src = any(sm["prim"] for sm in samples)
    # 5G NR: Android meldet die NR-Zelle in CellInformation oft ohne Messwerte, SignalStrength aber manchmal mit.
    # Fehlen sie in CellInformation, nicht eingefrorene SignalStrength-Werte (höchstens 1,5 s entfernt) verwenden.
    ss_nr = [r for i, r in enumerate(ss_all) if i not in frozen and valid_metric("SSRSRP", r.get("SSRSRP")) is not None]
    ss_nr_t = [r["t"] for r in ss_nr]
    nr_cells_seen = any(sm["tech"].startswith("5G") for sm in samples)
    for sm in samples:
        # nur wo 5G verbunden war (sonst könnte ein alter NR-Wert an einem reinen LTE-Punkt landen);
        # meldet CellInformation nie eine NR-Zelle, entscheidet SignalStrength allein
        if sm["nr"] or not ss_nr_t or (nr_cells_seen and not sm["tech"].startswith("5G")):
            continue
        j = bisect.bisect_left(ss_nr_t, sm["t"])
        best = min((k for k in (j - 1, j) if 0 <= k < len(ss_nr_t)), key=lambda k: abs(ss_nr_t[k] - sm["t"]))
        if abs(ss_nr_t[best] - sm["t"]) <= 1500:
            r = ss_nr[best]
            sm["nr"] = {"SSRSRP": valid_metric("SSRSRP", r.get("SSRSRP")), "SSRSRQ": valid_metric("SSRSRQ", r.get("SSRSRQ")),
                        "SSSINR": valid_metric("SSSINR", r.get("SSSINR"))}
            sm["nr_src"] = "SignalStrength"
    res["signal_source"] = "CellInformation" if cell_src else "SignalStrength"

    if cell_src:
        cs = [sm for sm in samples if moving(sm["t"])]
        for key in ("RSRP", "RSRQ", "RSSNR"):
            vals = [sm["lte"].get(key) for sm in cs]
            d = describe(vals)
            if d:
                d["invalid"] = sum(1 for sm in cs if sm["ptype"] == "LTE") - d["n"]
            res["metrics"][key] = d
        for key in ("SSRSRP", "SSRSRQ", "SSSINR"):
            res["metrics"][key] = describe([sm["nr"].get(key) for sm in cs])
        for sm in cs:
            seg_vals.append((sm["t"], {**{k: sm["lte"].get(k) for k in ("RSRP", "RSRQ", "RSSNR")},
                                       "SSRSRP": sm["nr"].get("SSRSRP"), "SSSINR": sm["nr"].get("SSSINR"),
                                       "SSRSRQ": sm["nr"].get("SSRSRQ"),
                                       "tech": sm["tech"]}))
        base_total = len(cs)
        cls_vals = {k: [sm["lte"].get(k) for sm in cs] for k in ("RSRP", "RSRQ", "RSSNR")}
        cls_vals.update({k: [sm["nr"].get(k) for sm in cs] for k in ("SSRSRP", "SSSINR", "SSRSRQ")})
        res["facts"]["Quelle Signalwerte"] = "registrierte Zelle (CellInformation)"
    else:      # ältere Logs ohne CellInformation: nicht eingefrorene SignalStrength-Werte
        for key in ("RSRP", "RSRQ", "RSSNR", "SSRSRP", "SSRSRQ", "SSSINR"):
            res["metrics"][key] = res["metrics"].get("SIG_" + key)
        base_total = len(ss)
        cls_vals = {k: [valid_metric(k, r.get(k)) for r in ss] for k in ("RSRP", "RSRQ", "RSSNR", "SSRSRP", "SSSINR", "SSRSRQ")}
        for r in ss:
            seg_vals.append((r["t"], {k: valid_metric(k, r.get(k)) for k in ("RSRP", "RSRQ", "RSSNR", "SSRSRP", "SSSINR", "SSRSRQ")}))
        res["facts"]["Quelle Signalwerte"] = "SignalStrength (keine CellInformation im Log)"
    res["class_base"] = {}
    for name, key, scheme, strict in (("SS-RSRP 5G NR", "SSRSRP", "RSRP", False), ("SS-SINR 5G NR", "SSSINR", "SINR", True),
                                      ("SS-RSRQ 5G NR", "SSRSRQ", "RSRQ", False),
                                      ("RSRP LTE", "RSRP", "RSRP", False), ("SINR LTE", "RSSNR", "SINR", True),
                                      ("RSRQ LTE", "RSRQ", "RSRQ", False)):
        vals = cls_vals.get(key, [])
        res["classes"][name] = classify(vals, scheme, strict)
        res["class_base"][name] = (sum(1 for v in vals if v is not None), base_total)

    # Technik, Land, Bänder, Zellwechsel (zeitgewichtet, alle Zeitpunkte)
    if samples:
        w = time_weights([sm["t"] for sm in samples])
        tech, country, bands = Counter(), Counter(), Counter()
        handovers, prev_cell, nsa_w = 0, None, 0.0
        for sm, wt in zip(samples, w):
            tech[sm["tech"]] += wt
            prim = sm["prim"]
            if not prim:
                continue
            if sm["tech"].startswith("5G NSA"):
                nsa_w += wt
            mcc = prim.get("MCC")
            country[{"262": "DE (262)", "208": "FR (208)"}.get(str(mcc), f"MCC {mcc}")] += wt
            if prim.get("Bands") not in (None, "", "[]"):
                bands[f"{sm['ptype']} {prim.get('Bands')}"] += wt
            cell_id = (sm["ptype"], prim.get("CI"), num(prim.get("PCI")))
            if prev_cell is not None and cell_id != prev_cell:
                handovers += 1
            prev_cell = cell_id
        tot = sum(w) or 1
        res["tech"] = {k: 100 * v / tot for k, v in tech.items()}
        res["facts"]["Technik (Zeitanteil)"] = " · ".join(f"{k} {100 * v / tot:.0f} %" for k, v in tech.most_common())
        if country:
            res["facts"]["Land der Zelle (Zeitanteil)"] = " · ".join(f"{k} {100 * v / tot:.0f} %" for k, v in country.most_common())
        if bands:
            res["facts"]["Bänder (Zeitanteil)"] = " · ".join(f"{k} {100 * v / tot:.0f} %" for k, v in bands.most_common(6))
        res["facts"]["Zellwechsel"] = (f"{handovers}" + (f" · {handovers / res['dist_km']:.1f} je km" if res["dist_km"] > 0.5 else ""))
        n_nr = sum(1 for sm in samples if sm["nr"])
        n_5g = sum(1 for sm in samples if sm["tech"].startswith("5G"))
        src = Counter(sm["nr_src"] for sm in samples if sm["nr"])
        sa_w = sum(wt for sm, wt in zip(samples, w) if sm["tech"] == "5G SA")
        res["nr"] = {"share": 100 * (nsa_w + sa_w) / tot, "nsa": 100 * nsa_w / tot, "sa": 100 * sa_w / tot,
                     "n_5g": n_5g, "n_vals": n_nr, "src": dict(src)}
        res["facts"]["5G verbunden (Zeitanteil)"] = (f"{100 * (nsa_w + sa_w) / tot:.0f} %"
                                                     + (f" (NSA {100 * nsa_w / tot:.0f} %, SA {100 * sa_w / tot:.0f} %)" if nsa_w + sa_w else ""))
        res["facts"]["5G-Messwerte"] = (f"{n_nr} Messpunkte" + (" (" + ", ".join(f"{k} {v}" for k, v in src.most_common()) + ")" if src else "")
                                        + f" · 5G verbunden an {n_5g} Messpunkten")
        if nsa_w > 0 and n_nr == 0:
            res["notes"].append(f"Zu {100 * nsa_w / tot:.0f} % der Zeit war eine 5G-Zweitzelle (NSA) verbunden, Android hat "
                                f"für sie aber keine Messwerte geliefert (SS-RSRP „nicht verfügbar“). 5G-Signalwerte "
                                f"fehlen deshalb, obwohl 5G NSA genutzt wurde.")
        unchanged = frozen_indices([{"t": sm["t"], **({"CI": sm["prim"].get("CI"), "PCI": sm["prim"].get("PCI")} if sm["prim"] else {}),
                                     **sm["lte"], **sm["nr"]} for sm in samples],
                                   ("CI", "PCI", "RSRP", "RSRQ", "RSSNR", "SSRSRP", "SSRSRQ", "SSSINR"), FROZEN_S)
        res["facts"]["Zellwerte > 30 s unverändert"] = f"{100 * len(unchanged) / len(samples):.0f} % (zur Information, nicht verworfen)"

    # Lücken in der Signalaufzeichnung
    ts = [r["t"] for r in (data.get("CellInformation") and [{"t": t} for t in sorted(by_t)] or ss_all)]
    if len(ts) > 2:
        gaps = [(ts[i + 1] - ts[i]) / 1000 for i in range(len(ts) - 1)]
        step = sorted(gaps)[len(gaps) // 2]
        big = [g for g in gaps if g > max(5.0, 5 * step)]
        res["facts"]["Messintervall Signal (Median)"] = f"{step:.1f} s"
        res["facts"]["Lücken im Log (> 5 s)"] = f"{len(big)} · zusammen {fmt_dur(sum(big))} · längste {fmt_dur(max(big) if big else 0)}"

    # Karte: RSRP bzw. SS-RSRP je Punkt (aus derselben Quelle wie die Kennzahlen)
    if cell_src:
        pts = [(sm["t"], sm["lte"].get("RSRP"), sm["nr"].get("SSRSRP")) for sm in samples]
    else:
        pts = [(r["t"], valid_metric("RSRP", r.get("RSRP")), valid_metric("SSRSRP", r.get("SSRSRP"))) for r in ss_all]
    for t, lte, nr in pts:
        loc = li.near(t)
        if not loc or (num(loc.get("accuracy")) or 999) > 20:
            continue
        res["map"].append([round(loc["latitude"], 6), round(loc["longitude"], 6), lte, nr, t])

    # --- Netz, Roaming, Datenverbindung
    ni = data.get("NetworkInformation", [])
    if ni:
        w = time_weights([r["t"] for r in ni])
        total = sum(w) or 1
        ops = Counter()
        roam = 0.0
        for r, wt in zip(ni, w):
            op = r.get("NetworkOperatorName") or "?"
            ops[op] += wt
            if norm_op(r.get("NetworkOperatorName")) and norm_op(r.get("SimOperatorName")) and \
                    norm_op(r.get("NetworkOperatorName")) != norm_op(r.get("SimOperatorName")):
                roam += wt
        res["facts"]["Netzbetreiber (Zeitanteil)"] = " · ".join(f"{k} {100 * v / total:.0f} %" for k, v in ops.most_common())
        res["facts"]["Roaming (Netz ≠ SIM)"] = f"{100 * roam / total:.1f} % der Zeit"
        prev = None
        changes = 0
        for r in ni:
            op = r.get("NetworkOperatorName")
            if prev is not None and op and op != prev:
                changes += 1
                loc = li.near(r["t"], 15000)
                res["events"].append({"t": r["t"], "art": "Netzwechsel", "text": f"{prev} → {op}",
                                      "lat": loc["latitude"] if loc else None, "lon": loc["longitude"] if loc else None})
            if op:
                prev = op
        res["facts"]["Netzwechsel"] = str(changes)

        # Datenverbindung: DataState 2 = verbunden
        outages, cur = [], None
        for r in ni:
            ds = num(r.get("DataState"))
            if ds is None:
                continue
            if ds != 2 and cur is None:
                cur = r["t"]
            elif ds == 2 and cur is not None:
                outages.append((cur, r["t"]))
                cur = None
        if cur is not None:
            outages.append((cur, ni[-1]["t"]))
        durs = [(b - a) / 1000 for a, b in outages]
        res["facts"]["Abbrüche Datenverbindung"] = (
            f"{len(outages)} · zusammen {fmt_dur(sum(durs))}" if outages else "0")
        res["metrics"]["outage_s"] = describe(durs, series=False) if durs else None
        for a, b in outages:
            loc = li.near(a, 15000)
            res["events"].append({"t": a, "art": "Datenverbindung weg", "text": f"{fmt_dur((b - a) / 1000)}",
                                  "lat": loc["latitude"] if loc else None, "lon": loc["longitude"] if loc else None})

    # --- Mobilfunk-Schnittstelle: Android-Bandbreitenschätzung und tatsächlicher Verkehr
    it_all = data.get("InterfaceThroughput", [])
    it = [r for r in it_all if moving(r["t"])]
    if it:
        dl = [num(r.get("downSpeed_kbps")) for r in it]
        ul = [num(r.get("upSpeed_kbps")) for r in it]
        # Android meldet „unbekannt“ als −1 bzw. negative Werte → entfernen
        res["metrics"]["dl_mbps"] = describe([v / 1000 for v in dl if v is not None and v >= 0])
        res["metrics"]["ul_mbps"] = describe([v / 1000 for v in ul if v is not None and v >= 0])
        rx_rates, tx_rates, rx_sum, tx_sum = [], [], 0, 0
        for a_, b_ in zip(it_all, it_all[1:]):
            dt = (b_["t"] - a_["t"]) / 1000
            if not (0 < dt <= 30) or not moving(b_["t"]):
                continue
            for key, rates in (("MobileRxBytes", rx_rates), ("MobileTxBytes", tx_rates)):
                x0, x1 = num(a_.get(key)), num(b_.get(key))
                if x0 is not None and x1 is not None and x1 >= x0:
                    rate = (x1 - x0) * 8 / 1e6 / dt
                    if rate > MAX_RATE_MBPS:          # Zählersprung (z. B. Neustart der Schnittstelle), physikalisch unmöglich
                        continue
                    rates.append(rate)
                    if key == "MobileRxBytes":
                        seg_vals.append((b_["t"], {"rx_mbps": rate}))
                    if key == "MobileRxBytes":
                        rx_sum += x1 - x0
                    else:
                        tx_sum += x1 - x0
        res["metrics"]["rx_kbps"] = describe(rx_rates)
        res["metrics"]["tx_kbps"] = describe(tx_rates)
        if rx_rates or tx_rates:
            mb = lambda b: f"{b / 1e9:.2f} GB" if b >= 1e9 else f"{b / 1e6:.1f} MB"
            res["facts"]["Übertragene Daten (Mobilfunk)"] = f"{mb(rx_sum)} ↓ · {mb(tx_sum)} ↑"
        res["notes"].append("„Link-Bandbreite“ ist die Schätzung von Android (downSpeed_kbps/upSpeed_kbps), keine Messung. "
                            "„Datenverkehr“ ist aus den Bytezählern berechnet und zeigt, was tatsächlich übertragen wurde. "
                            "Die Kapazität misst nur iPerf3.")

    # --- Ping je Ziel
    pings = defaultdict(list)
    for r in data.get("Ping", []):
        if moving(r["t"]):
            pings[r.get("toHost", "?")].append(r)
    for host, rows in pings.items():
        rows.sort(key=lambda r: r["t"])
        rtts = [num(r.get("rtt")) for r in rows]
        lost, prev = 0, None
        for r in rows:
            s = num(r.get("icmp_seq"))
            if s is None:
                continue
            if prev is not None and 1 < s - prev < 10000:
                lost += s - prev - 1
            prev = s
        received = sum(1 for v in rtts if v is not None)
        seg_vals += [(r["t"], {"rtt": v}) for r, v in zip(rows, rtts) if v is not None]
        res["ping"].append({"host": host, "stats": describe([v for v in rtts if v is not None]),
                            "received": received, "lost": lost,
                            "loss_pct": 100 * lost / (received + lost) if received + lost else None})
    if res["ping"]:
        res["notes"].append("Ping-Verlust ist geschätzt aus Lücken in icmp_seq – OMNT schreibt verlorene Pings nicht mit.")

    # --- iPerf3 je Test und Richtung
    tests = defaultdict(list)
    for r in data.get("Iperf3", []):
        if moving(r["t"]):
            tests[(r.get("run_uid", "?"), r.get("sender", "?"))].append(r)
    for (uid, sender), rows in sorted(tests.items(), key=lambda kv: kv[1][0]["t"]):
        first = rows[0]
        direction = "Upload (Handy sendet)" if str(sender).lower() == "true" else "Download (Handy empfängt)"
        bps = describe([num(r.get("bits_per_second")) / 1e6 for r in rows if num(r.get("bits_per_second")) is not None])
        jit = describe([num(r.get("jitter_ms")) for r in rows if num(r.get("jitter_ms")) is not None])
        loss = describe([num(r.get("lost_percent")) for r in rows if num(r.get("lost_percent")) is not None])
        ikey = "iperf_ul" if str(sender).lower() == "true" else "iperf_dl"
        seg_vals += [(r["t"], {ikey: num(r.get("bits_per_second")) / 1e6}) for r in rows
                     if num(r.get("bits_per_second")) is not None]
        res["iperf"].append({"uid": uid, "start": first["t"], "direction": direction,
                             "setup": f"{first.get('protocol', '')} {first.get('bandwidth', '')}".strip()
                                      + (" bidir" if str(first.get("bidir")).lower() == "true" else "")
                                      + (" reverse" if str(first.get("reversed")).lower() == "true" else ""),
                             "mbps": bps, "jitter": jit, "loss": loss})
        if loss and str(first.get("protocol", "")).upper() == "UDP" and loss["median"] > 20:
            res["notes"].append(f"iPerf3 {uid[:8]}, {direction}: Median-Verlust {loss['median']:.0f} % – die "
                                f"Senderate ({first.get('bandwidth', '?')}) liegt über der Kapazität. Verlust ist hier "
                                f"Überlast, nicht Verbindungsqualität; aussagekräftig ist der Durchsatz.")
    res["events"].sort(key=lambda e: e["t"])
    # Durchsatz und Latenz nach Technik zum Messzeitpunkt (5G verbunden ja/nein)
    res["by_tech"] = []
    if samples:
        st = [sm["t"] for sm in samples]
        def tech_at(t):
            j = bisect.bisect_left(st, t)
            k = min((x for x in (j - 1, j) if 0 <= x < len(st)), key=lambda x: abs(st[x] - t))
            if abs(st[k] - t) > 2000:
                return None
            tc = samples[k]["tech"]
            return "5G (SA/NSA)" if tc.startswith("5G") else "nur LTE" if tc == "LTE" else None
        groups = defaultdict(lambda: defaultdict(list))
        for t, vals in seg_vals:
            for key in ("iperf_dl", "iperf_ul", "rx_mbps", "rtt"):
                if vals.get(key) is not None:
                    tc = tech_at(t)
                    if tc:
                        groups[key][tc].append(vals[key])
        for key, name, unit in (("iperf_dl", "iPerf3 Download", "Mbit/s"), ("iperf_ul", "iPerf3 Upload", "Mbit/s"),
                                ("rx_mbps", "Datenverkehr Download (gemessen)", "Mbit/s"), ("rtt", "Ping RTT", "ms")):
            if groups.get(key):
                res["by_tech"].append((name, unit, {tc: describe(groups[key].get(tc, [])) for tc in ("5G (SA/NSA)", "nur LTE")}))
    # Messwerte mit Position (GPS-Punkt höchstens 5 s entfernt, Genauigkeit ≤ 20 m) für die Rasterzellen
    res["pts"] = []
    for t, vals in seg_vals:
        loc = li.near(t)
        if loc and (num(loc.get("accuracy")) or 999) <= 20:
            res["pts"].append((t, loc["latitude"], loc["longitude"], vals))
    return res


def split_groups(data: dict[str, list[dict]]) -> dict[tuple[str, str], dict[str, list[dict]]]:
    groups: dict[tuple, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for meas, rows in data.items():
        for r in rows:
            groups[(r["run"], r["device"])][meas].append(r)
    return dict(sorted(groups.items(), key=lambda kv: min(r["t"] for rows in kv[1].values() for r in rows)))


# ============================================================================ Ausgabe

STAT_COLS = [("n", "n"), ("median", "Median"), ("mean", "Mittel"), ("p5", "P5"), ("p25", "P25"), ("p75", "P75"),
             ("p95", "P95"), ("min", "Min"), ("max", "Max"), ("std", "σ")]
NR_KEYS = ["SSRSRP", "SSRSRQ", "SSSINR", "SIG_SSRSRP", "SIG_SSRSRQ", "SIG_SSSINR"]
LTE_KEYS = ["RSRP", "RSRQ", "RSSNR", "CQI", "SIG_RSRP", "SIG_RSRQ", "SIG_RSSNR"]
OTHER_KEYS = ["dl_mbps", "ul_mbps", "rx_kbps", "tx_kbps", "outage_s", "speed_kmh", "accuracy"]
METRIC_ORDER = NR_KEYS + LTE_KEYS + OTHER_KEYS


def metric_area(key: str) -> str:
    return "5G NR" if key in NR_KEYS else "4G LTE" if key in LTE_KEYS else "Messwerte"


def ci_txt(d: dict) -> str:
    ci = d.get("ci_median")
    return f"{fmt_num(ci[0])} … {fmt_num(ci[1])}" if ci else "–"


def print_summary(results: dict) -> None:
    print()
    for (run, dev), res in results.items():
        print(f"═══ {run or '(ohne Namen)'} · {dev or '?'} ═══")
        for k, v in res["facts"].items():
            print(f"  {k:<54} {v}")
        print(f"  {'Metrik':<54} {'n':>6} {'Median':>8} {'95-%-KI Median':>17} {'P5':>8} {'P95':>8} {'Ausreißer':>10}")
        for key in METRIC_ORDER:
            d = res["metrics"].get(key)
            if d:
                name, unit = METRIC_INFO[key]
                print(f"  {(name + (' [' + unit + ']' if unit else '')):<54} {d['n']:>6} {fmt_num(d['median']):>8} "
                      f"{ci_txt(d):>17} {fmt_num(d['p5']):>8} {fmt_num(d['p95']):>8} {d['out_pct']:>9.1f}%")
        for p in res["ping"]:
            s = p["stats"]
            if s:
                print(f"  {'Ping ' + p['host'] + ' [ms]':<54} {s['n']:>6} {fmt_num(s['median']):>8} {ci_txt(s):>17} {fmt_num(s['p5']):>8} "
                      f"{fmt_num(s['p95']):>8} {s['out_pct']:>9.1f}%   Verlust ≈ {fmt_num(p['loss_pct'])} %")
        for t in res["iperf"]:
            s = t["mbps"]
            if s:
                print(f"  {'iPerf3 ' + t['direction'].split(' (')[0] + ' [Mbit/s]':<54} {s['n']:>6} {fmt_num(s['median']):>8} "
                      f"{ci_txt(s):>17} {fmt_num(s['p5']):>8} {fmt_num(s['p95']):>8} {s['out_pct']:>9.1f}%   ({t['setup']}, {fmt_time(t['start'])})")
        print()


KENNZAHL_COLS = ["Datum", "Fahrt", "Geraet", "Bereich", "Metrik", "Einheit", "n", "Median", "Mittel", "P5", "P25",
                 "P75", "P95", "Min", "Max", "Std", "IQR", "Ausreisser_unten", "Ausreisser_oben", "Ausreisser_pct",
                 "Grenze_unten", "Grenze_oben", "KI95_Median_unten", "KI95_Median_oben", "KI95_Mittel_unten",
                 "KI95_Mittel_oben", "n_eff", "Autokorrelation_rho1"]
CDF_COLS = ["Fahrt", "Geraet", "Metrik", "Einheit", "Perzentil", "P", "Wert"]


def metric_series(res: dict) -> list[tuple[str, str, str, dict]]:
    """Alle Kennzahl-Reihen einer Messreihe: (Bereich, Name, Einheit, describe-Ergebnis)."""
    out = [(metric_area(k), METRIC_INFO[k][0], METRIC_INFO[k][1], res["metrics"].get(k)) for k in METRIC_ORDER]
    out += [("Ping", f"RTT {p['host']}", "ms", p["stats"]) for p in res["ping"]]
    for t in res["iperf"]:
        area = f"iPerf3 {t['uid'][:8]} {t['setup']}"
        out += [(area, f"Durchsatz {t['direction']}", "Mbit/s", t["mbps"]),
                (area, f"Jitter {t['direction']}", "ms", t["jitter"]),
                (area, f"Verlust {t['direction']}", "%", t["loss"])]
    return [x for x in out if x[3]]


def kennzahl_rows(results: dict) -> list[list]:
    """Zeilen der Kennzahl-Tabelle mit Zahlen als float/int (None = leer)."""
    rows = []
    for (run, dev), res in results.items():
        for area, name, unit, d in metric_series(res):
            ci, cm = d.get("ci_median"), d.get("ci_mean")
            rows.append([res.get("date", ""), run, dev, area, name, unit, d["n"]] +
                        [d[k] for k in ("median", "mean", "p5", "p25", "p75", "p95", "min", "max", "std", "iqr")] +
                        [d["out_low"], d["out_high"], d["out_pct"], d["fence_lo"], d["fence_hi"],
                         ci[0] if ci else None, ci[1] if ci else None, cm[0] if cm else None, cm[1] if cm else None,
                         d["n_eff"], d["rho"]])
    return rows


def cdf_rows(results: dict) -> list[list]:
    rows = []
    for (run, dev), res in results.items():
        series = [(METRIC_INFO[k][0], METRIC_INFO[k][1], res["metrics"].get(k)) for k in METRIC_ORDER]
        series += [(f"Ping RTT {p['host']}", "ms", p["stats"]) for p in res["ping"]]
        series += [(f"iPerf3 {t['direction']} {t['setup']} {fmt_time(t['start'])}", "Mbit/s", t["mbps"]) for t in res["iperf"]]
        for name, unit, d in series:
            if d:
                rows += [[run, dev, name, unit, p, p / 100, v] for p, v in zip(CDF_STEPS, d["cdf"])]
    return rows


def write_csv(path: Path, results: dict) -> None:
    def f(v, i):
        if v is None:
            return ""
        col = KENNZAHL_COLS[i]
        if isinstance(v, (int, float)) and not isinstance(v, bool) and col not in ("n", "Ausreisser_unten", "Ausreisser_oben"):
            return f"{v:.2f}" if col == "Ausreisser_pct" else f"{v:.1f}" if col == "n_eff" else f"{v:.3f}"
        return v
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow([i18n.tr(c) for c in KENNZAHL_COLS])
        for r in kennzahl_rows(results):
            w.writerow([i18n.tr_cell(f(v, i)) for i, v in enumerate(r)])


def write_cdf_csv(path: Path, results: dict) -> None:
    """CDF-Stützpunkte (Perzentile 0 … 100 in 0,5er-Schritten) für eigene Diagramme, z. B. pgfplots/matplotlib."""
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow([i18n.tr(c) for c in CDF_COLS])
        for run, dev, name, unit, p, pp, v in cdf_rows(results):
            w.writerow([run, dev, i18n.tr(name), unit, f"{p:g}", f"{pp:.3f}", f"{v:.4f}"])


def svg_box(d: dict, lo: float, hi: float, width: int = 220) -> str:
    """Kleiner horizontaler Boxplot: Whisker P5–P95, Box P25–P75, Strich = Median, Punkte = Min/Max."""
    if not d or hi <= lo:
        return ""
    x = lambda v: 6 + (width - 12) * (v - lo) / (hi - lo)
    return (f'<svg width="{width}" height="22" viewBox="0 0 {width} 22" role="img" aria-label="Boxplot">'
            f'<line x1="{x(d["p5"]):.1f}" x2="{x(d["p95"]):.1f}" y1="11" y2="11" stroke="#94a3b8"/>'
            f'<rect x="{x(d["p25"]):.1f}" y="4" width="{max(1, x(d["p75"]) - x(d["p25"])):.1f}" height="14" '
            f'fill="#bfdbfe" stroke="#1e3a8a" stroke-width="0.8"/>'
            f'<line x1="{x(d["median"]):.1f}" x2="{x(d["median"]):.1f}" y1="3" y2="19" stroke="#1e3a8a" stroke-width="2"/>'
            f'<circle cx="{x(d["min"]):.1f}" cy="11" r="2" fill="#dc2626"/><circle cx="{x(d["max"]):.1f}" cy="11" r="2" fill="#dc2626"/>'
            f'</svg>')


PALETTE = ["#1e3a8a", "#dc2626", "#059669", "#d97706", "#7c3aed", "#0891b2", "#db2777", "#4b5563"]
DASHES = ["", "6 3", "2 3", "8 3 2 3"]


def nice_ticks(lo: float, hi: float, n: int = 6) -> list[float]:
    if hi <= lo:
        hi = lo + 1
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    t = math.ceil(lo / step) * step
    out = []
    while t <= hi + 1e-9:
        out.append(round(t, 10))
        t += step
    return out


def svg_cdf(series: list[tuple[str, dict]], title: str, unit: str, width: int = 560, height: int = 300) -> str:
    """CDF-Diagramm (empirische Verteilungsfunktion) mehrerer Reihen als SVG.
    series: (Beschriftung, describe()-Ergebnis). x-Achse P0,5 … P99,5 aller Reihen."""
    series = [(lbl, d) for lbl, d in series if d and d.get("cdf")]
    if not series:
        return ""
    lo = min(d["cdf"][1] for _, d in series)
    hi = max(d["cdf"][-2] for _, d in series)
    if hi <= lo:
        lo, hi = lo - 1, hi + 1
    ml, mr, mt, mb = 52, 14, 30, 42 + 16 * len(series)
    pw, ph = width - ml - mr, height - mt - 42
    total_h = height + 16 * len(series)
    x = lambda v: ml + pw * (min(max(v, lo), hi) - lo) / (hi - lo)
    y = lambda p: mt + ph * (1 - p)
    out = [f'<svg class="cdf" width="{width}" height="{total_h}" viewBox="0 0 {width} {total_h}" role="img" '
           f'aria-label="{html.escape(title)}"><title>{html.escape(title)}</title>',
           f'<text x="{ml}" y="18" font-size="13" font-weight="600" fill="#111827">{html.escape(title)}</text>']
    for t in nice_ticks(lo, hi):
        if lo <= t <= hi:
            out.append(f'<line x1="{x(t):.1f}" x2="{x(t):.1f}" y1="{mt}" y2="{mt + ph}" stroke="#eef0f3"/>'
                       f'<text x="{x(t):.1f}" y="{mt + ph + 14}" font-size="10" text-anchor="middle" fill="#6b7280">{fmt_num(t)}</text>')
    for p in (0, 0.25, 0.5, 0.75, 1):
        grid = 'stroke="#c7cdd6" stroke-dasharray="4 3"' if p == 0.5 else 'stroke="#eef0f3"'
        out.append(f'<line x1="{ml}" x2="{ml + pw}" y1="{y(p):.1f}" y2="{y(p):.1f}" {grid}/>'
                   f'<text x="{ml - 6}" y="{y(p) + 3:.1f}" font-size="10" text-anchor="end" fill="#6b7280">{p:.2f}</text>')
    out.append(f'<rect x="{ml}" y="{mt}" width="{pw}" height="{ph}" fill="none" stroke="#d1d5db"/>')
    out.append(f'<text x="{ml + pw / 2:.1f}" y="{mt + ph + 30}" font-size="11" text-anchor="middle" fill="#374151">'
               f'{html.escape(unit)}</text>')
    out.append(f'<text x="12" y="{mt + ph / 2:.1f}" font-size="11" text-anchor="middle" fill="#374151" '
               f'transform="rotate(-90 12 {mt + ph / 2:.1f})">P(X ≤ x)</text>')
    for i, (lbl, d) in enumerate(series):
        col, dash = PALETTE[i % len(PALETTE)], DASHES[(i // len(PALETTE)) % len(DASHES)]
        pts = " ".join(f"{x(v):.1f},{y(p / 100):.1f}" for v, p in zip(d["cdf"], CDF_STEPS))
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        out.append(f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="1.8"{dash_attr}/>')
        ly = mt + ph + 46 + 16 * i
        ci = d.get("ci_median")
        ci_txt = f", 95-%-KI {fmt_num(ci[0])} … {fmt_num(ci[1])}" if ci else ""
        out.append(f'<line x1="{ml}" x2="{ml + 22}" y1="{ly - 4}" y2="{ly - 4}" stroke="{col}" stroke-width="2"{dash_attr}/>'
                   f'<text x="{ml + 28}" y="{ly}" font-size="11" fill="#374151">{html.escape(lbl)} – Median '
                   f'{fmt_num(d["median"])}{ci_txt}, n = {d["n"]}</text>')
    out.append("</svg>")
    return "".join(out)


def cdf_panels(res: dict, group: str | None = None) -> list[tuple[str, str, list[tuple[str, dict]]]]:
    """CDF-Diagramme je Messreihe: (Titel, Einheit, Reihen). group: "5g", "lte", "other" oder None (alle, 5G zuerst)."""
    m = res["metrics"]
    def pair(key, label):
        sig = m.get("SIG_" + key) if res.get("signal_source") == "CellInformation" else None
        return [(label, m.get(key))] + ([(label + " (nur SignalStrength)", sig)] if sig else [])
    panels = {
        "5g": [("5G Signalpegel", "SS-RSRP [dBm]", pair("SSRSRP", "5G NR SS-RSRP")),
               ("5G Störabstand", "SS-SINR [dB]", pair("SSSINR", "5G NR SS-SINR")),
               ("5G Signalqualität", "SS-RSRQ [dB]", pair("SSRSRQ", "5G NR SS-RSRQ"))],
        "lte": [("LTE Signalpegel", "RSRP [dBm]", [("LTE RSRP", m.get("RSRP"))]),
                ("LTE Störabstand", "SINR [dB]", [("LTE RSSNR", m.get("RSSNR"))]),
                ("LTE Signalqualität", "RSRQ [dB]", [("LTE RSRQ", m.get("RSRQ"))])],
        "other": [("Ping", "RTT [ms]", [(f"{p['host']}", p["stats"]) for p in res["ping"]]),
                  ("iPerf3 Durchsatz", "Mbit/s", [(f"{t['direction'].split(' (')[0]} {t['setup']} {fmt_time(t['start'])}", t["mbps"])
                                                  for t in res["iperf"]])],
    }
    sel = [panels[group]] if group else [panels["5g"], panels["lte"], panels["other"]]
    return [(t, u, [(l, d) for l, d in ser if d]) for grp in sel for t, u, ser in grp if any(d for _, d in ser)]


COMPARE = {"5g": [("SSRSRP", "5G NR SS-RSRP", "dBm"), ("SSSINR", "5G NR SS-SINR", "dB"), ("SSRSRQ", "5G NR SS-RSRQ", "dB")],
           "lte": [("RSRP", "LTE RSRP", "dBm"), ("RSSNR", "LTE SINR (RSSNR)", "dB"), ("RSRQ", "LTE RSRQ", "dB")]}
GROUP_TITLE = {"5g": "5G NR", "lte": "4G LTE", "other": "Durchsatz und Latenz"}


def compare_panels(results: dict, group: str | None = None) -> list[tuple[str, str, list[tuple[str, dict]]]]:
    """CDF-Vergleich mehrerer Messreihen: je Messgröße eine Kurve pro Messreihe. group wie bei cdf_panels."""
    label = lambda run, dev: f"{run or '(ohne Namen)'} · {dev or '?'}"
    out = {"5g": [], "lte": [], "other": []}
    for grp in ("5g", "lte"):
        for key, name, unit in COMPARE[grp]:
            ser = [(label(r, d), res["metrics"].get(key)) for (r, d), res in results.items()]
            ser = [(l, x) for l, x in ser if x]
            if len(ser) >= 2:
                out[grp].append((name, f"{name} [{unit}]", ser))
    ping = [(label(r, d) + f" → {p['host']}", p["stats"]) for (r, d), res in results.items() for p in res["ping"] if p["stats"]]
    if len(ping) >= 2:
        out["other"].append(("Ping RTT", "RTT [ms]", ping))
    for direction in ("Download", "Upload"):
        ip = [(label(r, d) + f" {t['setup']} {fmt_time(t['start'])}", t["mbps"]) for (r, d), res in results.items()
              for t in res["iperf"] if t["mbps"] and t["direction"].startswith(direction)]
        if len(ip) >= 2:
            out["other"].append((f"iPerf3 {direction}", "Durchsatz [Mbit/s]", ip))
    return out[group] if group else out["5g"] + out["lte"] + out["other"]


def stats_table(rows: list[tuple[str, str, dict]]) -> str:
    rows = [r for r in rows if r[2]]
    if not rows:
        return "<p class='muted'>Keine Daten.</p>"
    h = ["<table class='stats'><thead><tr><th>Metrik</th>"]
    h += [f"<th>{lbl}</th>" for _, lbl in STAT_COLS]
    h.append("<th title='95-%-Konfidenzintervall des Medians, Autokorrelation berücksichtigt (n_eff)'>95-%-KI Median</th>"
             "<th title='außerhalb Q1 − 1,5·IQR … Q3 + 1,5·IQR'>Ausreißer</th><th>Verteilung (P5–P95, Box P25–P75)</th></tr></thead><tbody>")
    for name, unit, d in rows:
        cells = [f"<td>{d['n']}</td>"] + [f"<td>{fmt_num(d[k])}</td>" for k, _ in STAT_COLS[1:]]
        out = f"{d['out_low']} ↓ / {d['out_high']} ↑ ({d['out_pct']:.1f} %)"
        tip = html.escape(f"Grenzen {fmt_num(d['fence_lo'])} … {fmt_num(d['fence_hi'])}"
                          + (f"; niedrigste: {', '.join(fmt_num(v) for v in d['out_low_ex'])}" if d['out_low_ex'] else "")
                          + (f"; höchste: {', '.join(fmt_num(v) for v in d['out_high_ex'])}" if d['out_high_ex'] else "")
                          + (f"; {d['invalid']} ungültige Werte entfernt" if d.get('invalid') else ""))
        ci = d.get("ci_median")
        ci_cell = f"{fmt_num(ci[0])} … {fmt_num(ci[1])}" if ci else "–"
        ci_tip = html.escape(f"n_eff = {d['n_eff']:.0f} von n = {d['n']} (Autokorrelation ρ = {d['rho']:.2f})"
                             + (f"; 95-%-KI Mittelwert {fmt_num(d['ci_mean'][0])} … {fmt_num(d['ci_mean'][1])}" if d.get('ci_mean') else "")
                             + ("" if ci else "; zu wenig unabhängige Werte für ein KI"))
        h.append(f"<tr><th>{html.escape(name)}{(' <span class=muted>[' + unit + ']</span>') if unit else ''}</th>"
                 + "".join(cells) + f"<td title='{ci_tip}'>{ci_cell}</td><td title='{tip}'>{out}</td>"
                 f"<td>{svg_box(d, d['min'], d['max'])}</td></tr>")
    h.append("</tbody></table>")
    return "".join(h)


def base_text(base: tuple | None) -> str:
    """„bezogen auf n von N Messpunkten (x %)“ – Bezugsgröße der Klassenanteile."""
    if not base or not base[1]:
        return ""
    n, total = base
    return f"bezogen auf {n} von {total} Messpunkten ({100 * n / total:.0f} %)"


def class_bars(classes: dict, bases: dict | None = None) -> str:
    colors = ["#15803d", "#65a30d", "#f59e0b", "#dc2626"]
    out = []
    for name, parts in classes.items():
        if not parts:
            base = (bases or {}).get(name)
            if base and base[1]:
                out.append(f"<div class='cls'><div class='clsname'>{html.escape(name)} <span class=muted>– keine Messwerte "
                           f"(0 von {base[1]} Messpunkten)</span></div></div>")
            continue
        cols = colors if len(parts) == 4 else [colors[0], colors[2], colors[3]]
        bar = "".join(f"<span style='width:{pct:.2f}%;background:{c}' title='{html.escape(lbl)}: {pct:.1f} %'></span>"
                      for (lbl, _, pct), c in zip(parts, cols) if pct > 0)
        legend = " · ".join(f"<span class='dot' style='background:{c}'></span>{html.escape(lbl)} <b>{pct:.0f} %</b>"
                            for (lbl, _, pct), c in zip(parts, cols))
        bt = base_text((bases or {}).get(name))
        out.append(f"<div class='cls'><div class='clsname'>{html.escape(name)}"
                   f"{(' <span class=muted>– ' + html.escape(bt) + '</span>') if bt else ''}</div><div class='bar'>{bar}</div>"
                   f"<div class='legend'>{legend}</div></div>")
    return "".join(out) or "<p class='muted'>Keine Signalwerte.</p>"


def write_html(path: Path, title: str, source: str, results: dict, moving_only: bool, with_map: bool,
               seg: dict | None = None) -> None:
    secs, maps = [], []
    for i, ((run, dev), res) in enumerate(results.items()):
        facts = "".join(f"<tr><th>{html.escape(k)}</th><td>{html.escape(str(v))}</td></tr>" for k, v in res["facts"].items())
        m = res["metrics"]
        nr_tab = stats_table([(METRIC_INFO[k][0], METRIC_INFO[k][1], m.get(k)) for k in NR_KEYS])
        lte_tab = stats_table([(METRIC_INFO[k][0], METRIC_INFO[k][1], m.get(k)) for k in LTE_KEYS])
        nr_cls = {k: v for k, v in res["classes"].items() if "5G" in k}
        lte_cls = {k: v for k, v in res["classes"].items() if "5G" not in k}
        nr_info = res.get("nr")
        nr_line = (f"<p><b>5G verbunden {nr_info['share']:.0f} % der Zeit</b> (NSA {nr_info['nsa']:.0f} %, SA {nr_info['sa']:.0f} %) · "
                   f"5G-Messwerte an {nr_info['n_vals']} Messpunkten"
                   + (" (" + ", ".join(f"{html.escape(k)} {v}" for k, v in nr_info["src"].items()) + ")" if nr_info["src"] else "")
                   + "</p>") if nr_info else ""
        def cdf_block(group):
            c = "".join(svg_cdf(ser, t, u) for t, u, ser in cdf_panels(res, group))
            return f"<div class='cdfgrid'>{c}</div>" if c else ""
        bt = ""
        if res.get("by_tech"):
            rows = []
            for name, unit, d in res["by_tech"]:
                rows += [(f"{name} · {tc}", unit, x) for tc, x in d.items()]
            bt = "<h4>Nach Technik zum Messzeitpunkt</h4>" + stats_table(rows)
        other = stats_table([(METRIC_INFO[k][0], METRIC_INFO[k][1], m.get(k))
                             for k in ("dl_mbps", "ul_mbps", "rx_kbps", "tx_kbps", "outage_s", "speed_kmh", "accuracy")])
        ping = stats_table([(f"RTT {p['host']}", "ms", p["stats"]) for p in res["ping"]])
        ping_loss = "".join(f"<li>{html.escape(p['host'])}: {p['received']} Antworten, ≈ {p['lost']} verloren "
                            f"({fmt_num(p['loss_pct'])} %)</li>" for p in res["ping"])
        iperf = ""
        for t in res["iperf"]:
            iperf += (f"<h4>{html.escape(t['direction'])} · {html.escape(t['setup'])} · Start {fmt_time(t['start'])} "
                      f"<span class='muted'>({html.escape(t['uid'][:8])})</span></h4>"
                      + stats_table([("Durchsatz", "Mbit/s", t["mbps"]), ("Jitter", "ms", t["jitter"]),
                                     ("Verlust", "%", t["loss"])]))
        def pos(e):
            return "" if e["lat"] is None else f"{e['lat']:.5f}, {e['lon']:.5f}"
        events = "".join(f"<tr><td>{fmt_time(e['t'])}</td><td>{html.escape(e['art'])}</td>"
                         f"<td>{html.escape(e['text'])}</td><td>{pos(e)}</td></tr>" for e in res["events"][:200])
        notes = "".join(f"<li>{html.escape(n)}</li>" for n in dict.fromkeys(res["notes"]))
        map_div = f"<div id='map{i}' class='map'></div>" if with_map and res["map"] else ""
        secs.append(f"""
<section>
  <h2>{html.escape(run or '(ohne Fahrtnamen)')} <span class="muted">· {html.escape(dev or '?')}</span></h2>
  <div class="grid"><table class="facts">{facts}</table><div>{map_div}{("<p class='muted'>Farbe: SS-RSRP (5G), wo ein 5G-Wert vorliegt, sonst RSRP (LTE); grün ≥ −80, hellgrün ≥ −90, orange ≥ −100, rot &lt; −100 dBm.</p>") if map_div else ""}</div></div>
  <h3 class="grp">5G NR</h3>{nr_line}{class_bars(nr_cls, res.get('class_base'))}{nr_tab}{cdf_block('5g')}
  <h3>Durchsatz, Verbindung, Bewegung</h3>{other}{bt}
  <h3>Ping</h3>{ping}{('<ul>' + ping_loss + '</ul>') if ping_loss else ''}
  <h3>iPerf3</h3>{iperf or "<p class='muted'>Keine iPerf3-Messung.</p>"}{cdf_block('other')}
  <h3 class="grp">4G LTE</h3>{class_bars(lte_cls, res.get('class_base'))}{lte_tab}{cdf_block('lte')}
  <h3>Ereignisse</h3>{('<table class="events"><thead><tr><th>Zeit</th><th>Art</th><th>Details</th><th>Position</th></tr></thead><tbody>' + events + '</tbody></table>') if events else "<p class='muted'>Keine Netzwechsel oder Abbrüche.</p>"}
  {('<h3>Hinweise</h3><ul class="notes">' + notes + '</ul>') if notes else ''}
</section>""")
        if with_map and res["map"]:
            pts = res["map"]
            step = max(1, len(pts) // 4000)
            ev = [[e["lat"], e["lon"], fmt_time(e["t"]) + " " + e["art"] + ": " + e["text"]]
                  for e in res["events"] if e["lat"] is not None]
            maps.append({"id": f"map{i}", "pts": pts[::step], "ev": ev})

    compare = ""
    if len(results) > 1:
        parts = []
        for grp in ("5g", "other", "lte"):
            cp = "".join(svg_cdf(ser, t, u) for t, u, ser in compare_panels(results, grp))
            if cp:
                parts.append(f"<h3 class='grp'>{GROUP_TITLE[grp]}</h3><div class='cdfgrid'>{cp}</div>")
        if parts:
            compare = (f"<section><h2>Vergleich der Messreihen</h2><p class='muted'>Empirische Verteilungsfunktionen (CDF) "
                       f"je Messgröße, eine Kurve pro Messreihe und Gerät. Achse P0,5 … P99,5.</p>{''.join(parts)}</section>")
    seg_html, seg_js = "", ""
    if seg:
        import segments
        seg_html, seg_data = segments.html_section(seg)
        seg_js = segments.html_js(seg_data)
    leaflet = ('<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">\n'
               '<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>') if with_map and (maps or seg) else ""
    map_js = ""
    if maps:
        map_js = f"""
<script>
const MAPS = {json.dumps(maps)};
function col(v) {{ if (v === null) return '#9ca3af'; if (v >= -80) return '#15803d'; if (v >= -90) return '#65a30d';
  if (v >= -100) return '#f59e0b'; return '#dc2626'; }}
function fallback(m) {{
  // ohne Internet: Strecke als SVG ohne Hintergrundkarte
  const el = document.getElementById(m.id), W = el.clientWidth || 600, H = el.clientHeight || 380, pad = 14;
  const la = m.pts.map(p => p[0]), lo = m.pts.map(p => p[1]);
  const la0 = Math.min(...la), la1 = Math.max(...la), lo0 = Math.min(...lo), lo1 = Math.max(...lo);
  const k = Math.cos((la0 + la1) / 2 * Math.PI / 180);
  const sx = (W - 2 * pad) / Math.max((lo1 - lo0) * k, 1e-9), sy = (H - 2 * pad) / Math.max(la1 - la0, 1e-9), s = Math.min(sx, sy);
  const X = v => pad + (v - lo0) * k * s, Y = v => H - pad - (v - la0) * s;
  let svg = `<svg width="${{W}}" height="${{H}}" xmlns="http://www.w3.org/2000/svg">`;
  for (const [a, b, lte, nr] of m.pts) svg += `<circle cx="${{X(b).toFixed(1)}}" cy="${{Y(a).toFixed(1)}}" r="2.5" fill="${{col(nr !== null ? nr : lte)}}"/>`;
  for (const [a, b] of m.ev) svg += `<circle cx="${{X(b).toFixed(1)}}" cy="${{Y(a).toFixed(1)}}" r="6" fill="none" stroke="#111" stroke-width="2"/>`;
  el.innerHTML = svg + `<text x="8" y="${{H - 6}}" font-size="11" fill="#6b7280">ohne Hintergrundkarte (offline)</text></svg>`;
}}
for (const m of MAPS) {{
  if (typeof L === 'undefined') {{ fallback(m); continue; }}
  const map = L.map(m.id);
  L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{maxZoom: 19,
    attribution: '&copy; OpenStreetMap-Mitwirkende'}}).addTo(map);
  const ll = [];
  for (const [la, lo, lte, nr, t] of m.pts) {{
    const v = nr !== null ? nr : lte;
    L.circleMarker([la, lo], {{radius: 4, weight: 0, fillOpacity: .85, fillColor: col(v)}})
      .bindTooltip(new Date(t).toLocaleTimeString('de-DE') + ' · RSRP ' + (lte ?? '–') + ' · SS-RSRP ' + (nr ?? '–')).addTo(map);
    ll.push([la, lo]);
  }}
  for (const [la, lo, txt] of m.ev) L.marker([la, lo]).bindPopup(txt).addTo(map);
  map.fitBounds(ll, {{padding: [10, 10]}});
}}
</script>"""

    doc = f"""<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8">
<title>OMNT-Auswertung {html.escape(title)}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
 body {{ font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 24px auto; max-width: 1200px;
        padding: 0 16px; color: #111827; }}
 h1 {{ font-size: 22px; margin-bottom: 0; }} h2 {{ font-size: 18px; margin-top: 36px; border-bottom: 2px solid #1e3a8a; }}
 h3 {{ font-size: 15px; margin: 22px 0 6px; }} h4 {{ font-size: 13px; margin: 12px 0 4px; font-weight: 600; }}
 .muted {{ color: #6b7280; font-weight: normal; }}
 table {{ border-collapse: collapse; }} th, td {{ padding: 3px 8px; text-align: right; border-bottom: 1px solid #e5e7eb; }}
 th:first-child {{ text-align: left; }} thead th {{ background: #f3f4f6; font-weight: 600; }}
 table.stats td:last-child {{ padding: 0 4px; }} table.stats td {{ white-space: nowrap; }} table.facts th, table.facts td {{ text-align: left; }}
 table.facts th {{ font-weight: 600; white-space: nowrap; color: #374151; }}
 table.events td, table.events th {{ text-align: left; }}
 .grid {{ display: grid; grid-template-columns: minmax(320px, 1fr) 1.2fr; gap: 16px; align-items: start; }}
 .map {{ height: 380px; border-radius: 8px; border: 1px solid #e5e7eb; }}
 .cls {{ margin: 6px 0 10px; }} .clsname {{ font-weight: 600; font-size: 13px; }}
 .bar {{ display: flex; height: 12px; border-radius: 6px; overflow: hidden; background: #f3f4f6; max-width: 640px; }}
 .bar span {{ display: block; height: 100%; }} .legend {{ font-size: 12px; color: #374151; }}
 .dot {{ display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin: 0 4px 0 8px; }}
 ul.notes li {{ color: #92400e; }}
 h3.grp {{ font-size: 16px; margin-top: 28px; padding: 3px 8px; background: #eef2ff; border-left: 4px solid #1e3a8a; }}
 .cdfgrid {{ display: flex; flex-wrap: wrap; gap: 8px 24px; }} svg.cdf {{ max-width: 100%; height: auto; }}
 @media print {{ .map {{ display: none; }} .grid {{ display: block; }} }}
</style></head><body>
<h1>OMNT-Auswertung {html.escape(title)}</h1>
<p class="muted">Quelle: {html.escape(source)} · {'nur Fahrt (Geschwindigkeit ≥ 3,6 km/h)' if moving_only else 'alle Messpunkte'} ·
erstellt {datetime.now(TZ).strftime('%d.%m.%Y %H:%M')} · OMNT Report {VERSION}</p>
<p class="muted">Kennzahlen je Messpunkt. Ausreißer nach Tukey: außerhalb Q1 − 1,5·IQR bzw. Q3 + 1,5·IQR
(Maus über die Zahl zeigt Grenzen und Beispiele). 95-%-Konfidenzintervall des Medians verteilungsfrei über
Ordnungsstatistiken; weil aufeinanderfolgende Messpunkte voneinander abhängen, wird statt n die effektive
Stichprobengröße n_eff = n·(1 − ρ)/(1 + ρ) verwendet (ρ = Autokorrelation 1. Ordnung, Maus über das KI). Werte 2147483647 („nicht verfügbar“) und physikalisch unmögliche Werte
sind entfernt. Klassen: RSRP ≥ −80 / −90 / −100 dBm, SINR 20 / 13 / 0 dB, RSRQ −10 / −15 dB.</p>
{compare}
{seg_html}
{''.join(secs)}
{leaflet}
{map_js}
{seg_js}
</body></html>"""
    if i18n.get_lang() != "de":
        doc = i18n.tr(doc).replace('<html lang="de">', f'<html lang="{i18n.get_lang()}">', 1)
    path.write_text(doc, encoding="utf-8")


# ============================================================================ main

def try_day(s: str) -> date | None:
    t = s.strip().lower()
    today = datetime.now(TZ).date()
    if t in ("heute", "today"):
        return today
    if t in ("gestern", "yesterday"):
        return today - timedelta(days=1)
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            pass
    return None


def ask_target() -> list[str]:
    today = datetime.now(TZ).date()
    print("Was soll ausgewertet werden?")
    print("  · ein Messtag, z. B. 17.11.2026, heute, gestern")
    print("  · der exakte Name einer Messreihe (measurement_name), mehrere mit Komma getrennt")
    print("  · ? zeigt die Messreihen der letzten 30 Tage")
    try:
        s = input(f"Eingabe [{today.strftime('%d.%m.%Y')}]: ").strip()
    except EOFError:
        s = ""
    if not s:
        return [today.isoformat()]
    if s == "?":
        return ["?"]
    return [x.strip() for x in s.split(",") if x.strip()]


def parse_when(s: str, day: date | None = None) -> datetime:
    """Zeitpunkt für --from/--to: '2026-11-18 16:30', '18.11.2026 16:30[:15]', ISO '2026-11-18T16:30',
    oder nur Uhrzeit '16:30' (dann zusammen mit einem Messtag). Zeitzone Europe/Berlin."""
    t = s.strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d.%m.%y %H:%M"):
        try:
            return datetime.strptime(t, fmt).replace(tzinfo=TZ)
        except ValueError:
            pass
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            tm = datetime.strptime(t, fmt).time()
        except ValueError:
            continue
        if not day:
            die(f"Nur Uhrzeit {s!r} angegeben – bitte mit Messtag kombinieren oder Datum mit angeben, "
                f"z. B. '18.11.2026 {s}'.")
        return datetime.combine(day, tm, TZ)
    die(f"Zeit nicht erkannt: {s!r} (Beispiele: 16:30, 18.11.2026 16:30, 2026-11-18 16:30:00)")


def time_range(day: date | None, t_from: datetime | None, t_to: datetime | None,
               default_start: datetime | None = None) -> tuple[datetime, datetime]:
    """Abfragezeitraum: Messtag bzw. alles, eingegrenzt durch von/bis."""
    now = datetime.now(TZ)
    start, stop = day_range(day) if day else (default_start or EPOCH, now + timedelta(days=1))
    if t_from:
        start = max(start, t_from)
    if t_to:
        stop = min(stop, t_to)
    if stop <= start:
        die("Der Zeitraum ist leer: „bis“ liegt vor „von“ bzw. außerhalb des Messtags.")
    return start, stop


def window_text(t_from: datetime | None, t_to: datetime | None, day: date | None = None) -> str:
    if not t_from and not t_to:
        return ""
    def f(d):
        if d is None:
            return "…"
        return d.strftime("%H:%M:%S" if d.second else "%H:%M") if day and d.date() == day else \
            d.strftime("%d.%m.%Y %H:%M:%S" if d.second else "%d.%m.%Y %H:%M")
    return f"{f(t_from)} – {f(t_to)}"


def stem_for(day: date | None, runs: list[str], t_from: datetime | None = None, t_to: datetime | None = None) -> str:
    safe = lambda x: re.sub(r"[^A-Za-z0-9_.-]+", "-", x).strip("-")
    parts = ["omnt-report"]
    if day:
        parts.append(day.isoformat())
    if runs:
        parts.append(safe(runs[0]) + (f"+{len(runs) - 1}" if len(runs) > 1 else ""))
    if t_from or t_to:
        fmt = (lambda d: d.strftime("%H%M%S" if d.second else "%H%M")) if day else \
              (lambda d: d.strftime("%Y-%m-%d-%H%M%S" if d.second else "%Y-%m-%d-%H%M"))
        parts.append(f"{fmt(t_from) if t_from else 'anfang'}-bis-{fmt(t_to) if t_to else 'ende'}")
    return "_".join(parts)


def open_source(logs: Path | None, config: Path | None) -> dict:
    if logs:
        folder = Path(logs).expanduser()
        if not folder.is_dir():
            die(f"Ordner nicht gefunden: {folder}")
        return {"logs": folder, "label": f"Logdateien {folder}"}
    cfg = load_config(config)
    return {"cfg": cfg, "label": f"InfluxDB {cfg['influxdb']['url']} · Bucket {cfg['influxdb']['bucket']}"}


EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def available_runs(src: dict, start: datetime | None, stop: datetime | None, device: str | None = None) -> list[dict]:
    start = start or EPOCH
    stop = stop or datetime.now(TZ) + timedelta(days=1)
    if "logs" in src:
        return list_runs_data(load_logs(src["logs"], start, stop, [], device))
    return list_runs_db(src["cfg"], start, stop, device)


def make_title(day: date | None, runs: list[str], t_from: datetime | None = None, t_to: datetime | None = None) -> str:
    label = []
    if runs:
        label.append(("Messreihe " if len(runs) == 1 else "Messreihen ") + ", ".join(runs))
    if day:
        label.append(f"{'am ' if runs else ''}{day:%d.%m.%Y}")
    win = window_text(t_from, t_to, day)
    if win:
        label.append(f"{'· ' if label else 'Zeitraum '}{win}")
    return " ".join(label)


def make_report(src: dict, day: date | None, runs: list[str], device: str | None, moving_only: bool,
                with_map: bool, out: Path, t_from: datetime | None = None, t_to: datetime | None = None,
                seg_m: float = 500, seg_ref: str | None = None, seg_min_n: int = 5, lang: str | None = None) -> dict:
    """Daten holen, auswerten, HTML und CSV schreiben. Gibt Pfade, Ergebnisse und fehlende Namen zurück.
    t_from/t_to grenzen zeitlich ein (zusätzlich zu Messtag und Messreihen)."""
    if lang:
        i18n.set_lang(lang)
    if not day and not runs and not (t_from or t_to):
        die("Bitte einen Messtag, eine Messreihe oder einen Zeitraum (von/bis) angeben.")
    start, stop = time_range(day, t_from, t_to)
    title = make_title(day, runs, t_from, t_to)
    print(f"Auswertung: {title} (Zeitzone Europe/Berlin)")
    print(f"Lese aus {src['label']} …")
    data = (load_logs(src["logs"], start, stop, runs, device) if "logs" in src
            else fetch_db(src["cfg"], start, stop, runs, device))

    found = {r["run"] for rows in data.values() for r in rows}
    missing = [r for r in runs if r not in found]
    suggestions: dict[str, list[str]] = {}
    outside: dict[str, str] = {}          # Name existiert, liegt aber außerhalb von Tag/Zeitfenster
    if missing:
        import difflib
        known = available_runs(src, None, None, device)
        spans: dict[str, list[int]] = {}
        for r in known:
            sp = spans.setdefault(r["run"], [r["first"], r["last"]])
            sp[0], sp[1] = min(sp[0], r["first"]), max(sp[1], r["last"])
        for m in missing:
            if m in spans:
                a_, b_ = (datetime.fromtimestamp(x / 1000, TZ) for x in spans[m])
                outside[m] = f"{a_:%d.%m.%Y %H:%M} – {b_:%H:%M}" if a_.date() == b_.date() else \
                    f"{a_:%d.%m.%Y %H:%M} – {b_:%d.%m.%Y %H:%M}"
            else:
                suggestions[m] = difflib.get_close_matches(m, sorted(spans), n=3, cutoff=0.5)
    if not any(data.values()):
        msg = f"Keine Messwerte für {title}" + (f" auf Gerät {device!r}" if device else "") + " gefunden."
        hints = [f"Meintest du statt {m!r}: {', '.join(c)}?" for m, c in suggestions.items() if c]
        hints += [f"{m!r} hat Daten nur {span} – außerhalb des gewählten Zeitraums." for m, span in outside.items()]
        raise ReportError(" ".join([msg] + hints), suggestions)

    groups = split_groups(data)
    print(f"{len(groups)} Messreihe(n): " + ", ".join(f"{r or '(ohne Namen)'} · {d or '?'}" for r, d in groups))
    results = {k: analyze_group(v, moving_only) for k, v in groups.items()}
    import segments
    seg = segments.analyze(results, seg_m, seg_ref, seg_min_n) if seg_m else None
    if seg:
        print(f"Rasterzellen: {seg['n_seg']} Zellen à {seg_m:g} m × {seg_m:g} m (UTM 32N), Referenz {segments.label(seg['ref'])}")
    out = Path(out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    stem = stem_for(day, runs, t_from, t_to) + ("_" + re.sub(r"[^A-Za-z0-9_.-]+", "-", device) if device else "")
    if seg_m and seg_m != 500:
        stem += f"_raster{seg_m:g}m"
    if i18n.get_lang() != "de":
        stem += "_" + i18n.get_lang()
    html_path, csv_path = out / f"{stem}.html", out / f"{stem}.csv"
    write_html(html_path, title, src["label"], results, moving_only, with_map, seg)
    write_csv(csv_path, results)
    seg_path = out / f"{stem}_raster.csv"
    if seg:
        segments.write_csv(seg_path, seg)
    elif seg_path.exists():
        seg_path.unlink()
    cdf_path = out / f"{stem}_cdf.csv"
    write_cdf_csv(cdf_path, results)
    import export
    xlsx_path, pdf_path = out / f"{stem}.xlsx", out / f"{stem}.pdf"
    export.write_xlsx(xlsx_path, title, results, seg)
    charts_dir, charts_zip = out / f"{stem}_diagramme", out / f"{stem}_diagramme.zip"
    n_charts = len(export.write_charts(charts_dir, charts_zip, results, seg)) // 2
    print("Erzeuge PDF" + (" (lade Kartenkacheln) …" if with_map else " …"), flush=True)
    export.write_pdf(pdf_path, title, src["label"], results, moving_only, with_map, seg)
    return {"title": title, "html": html_path, "csv": csv_path, "cdf": cdf_path, "xlsx": xlsx_path, "pdf": pdf_path,
            "outside": outside, "seg": seg, "seg_csv": seg_path if seg else None,
            "charts_dir": charts_dir, "charts_zip": charts_zip, "n_charts": n_charts, "results": results,
            "missing": missing, "suggestions": suggestions}


def main(argv=None) -> None:
    try:
        _main(argv)
    except ReportError as e:
        sys.stdout.flush()
        print(f"\nFehler: {e}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print()
        sys.exit(130)


def _main(argv=None) -> None:
    # Sprache vor dem Aufbau der Hilfe setzen: --lang, sonst Umgebungsvariable OMNT_REPORT_LANG
    args = list(sys.argv[1:] if argv is None else argv)
    lang = None                       # Standard: OMNT_REPORT_LANG bzw. Systemsprache (i18n.DEFAULT)
    for i, x in enumerate(args):
        if x == "--lang" and i + 1 < len(args):
            lang = args[i + 1]
        elif x.startswith("--lang="):
            lang = x.split("=", 1)[1]
    if i18n.set_lang(lang) != "de" and not isinstance(sys.stdout, i18n.TrStream):
        sys.stdout, sys.stderr = i18n.TrStream(sys.stdout), i18n.TrStream(sys.stderr)
    ap = argparse.ArgumentParser(
        description="Statistische Auswertung von OMNT-Messungen – nach Messtag oder nach Messreihe (measurement_name).",
        epilog="Beispiele:  omnt_report.py 17.11.2026   ·   omnt_report.py drive-01   ·   "
               "omnt_report.py --list   ·   omnt_report.py --gui")
    ap.add_argument("targets", nargs="*", metavar="TAG_ODER_NAME",
                    help="Messtag (2026-11-17, 17.11.2026, heute, gestern) und/oder exakte Namen von Messreihen")
    ap.add_argument("--gui", action="store_true", help="grafische Oberfläche im Browser starten")
    ap.add_argument("--run", action="append", default=[], metavar="NAME",
                    help="Messreihe (measurement_name); mehrfach möglich")
    ap.add_argument("--list", action="store_true",
                    help="vorhandene Messreihen auflisten (am angegebenen Tag, sonst der letzten 30 Tage)")
    ap.add_argument("--days", type=int, default=30, help="Zeitraum für --list ohne Tag (Standard 30)")
    ap.add_argument("--logs", type=Path, help="Ordner mit OMNT-Logdateien statt InfluxDB")
    ap.add_argument("--config", type=Path, help="config.toml (Standard: neben dem Skript)")
    ap.add_argument("--from", dest="t_from", metavar="ZEIT",
                    help="nur Daten ab dieser Zeit: 16:30 (mit Messtag) oder 18.11.2026 16:30 / 2026-11-18 16:30")
    ap.add_argument("--to", dest="t_to", metavar="ZEIT", help="nur Daten bis zu dieser Zeit (Format wie --from)")
    ap.add_argument("--device", help="nur dieses Gerät")
    ap.add_argument("--moving-only", action="store_true", help="nur Messpunkte bei Fahrt (≥ 3,6 km/h)")
    ap.add_argument("--out", type=Path, default=HERE / "reports", help="Ausgabeordner (Standard: ./reports)")
    ap.add_argument("--no-map", action="store_true", help="ohne Karte (Bericht funktioniert dann offline)")
    ap.add_argument("--no-open", action="store_true", help="Bericht bzw. Oberfläche nicht automatisch öffnen")
    ap.add_argument("--segment", type=float, default=500, metavar="M",
                    help="Kantenlänge der festen Rasterzellen (UTM 32N) in m für den ortsbezogenen Vergleich "
                         "(Standard 500, 0 = aus)")
    ap.add_argument("--segment-ref", metavar="NAME",
                    help="Referenz-Messreihe: Vergleichsbasis und Reihenfolge der Zellen (Standard: längste Strecke)")
    ap.add_argument("--segment-min-n", type=int, default=5, metavar="N",
                    help="Mindestanzahl Werte je Zelle für Profil und Vergleich (Standard 5)")
    ap.add_argument("--port", type=int, default=8765, help="Port der Oberfläche (Standard 8765)")
    ap.add_argument("--lang", choices=i18n.LANGS, default=i18n.get_lang(),
                    help="Sprache der Ausgaben: de oder en")
    ap.add_argument("--version", action="version", version=f"OMNT Report {VERSION}")
    a = ap.parse_args(argv)

    if a.gui:
        import gui
        gui.serve(a.config, a.logs, a.out, a.port, not a.no_open, a.segment, a.lang)
        return

    targets = list(a.targets)
    if not targets and not a.run and not a.list and not (a.t_from or a.t_to):
        targets = ask_target()
    if targets == ["?"]:
        targets, a.list = [], True

    day, runs = None, list(a.run)
    for t in targets:
        d = try_day(t)
        if d and day and d != day:
            die("Bitte nur einen Messtag angeben.")
        if d:
            day = d
        else:
            runs.append(t)
    runs = list(dict.fromkeys(runs))

    print(f"OMNT Report {VERSION}")
    src = open_source(a.logs, a.config)

    t_from = parse_when(a.t_from, day) if a.t_from else None
    t_to = parse_when(a.t_to, day) if a.t_to else None

    if a.list:
        now = datetime.now(TZ)
        start, stop = time_range(day, t_from, t_to, None if (t_from or t_to) else now - timedelta(days=a.days))
        win = window_text(t_from, t_to, day)
        span = " ".join(x for x in ((f"am {day:%d.%m.%Y}" if day else "" if win else f"der letzten {a.days} Tage"), win) if x)
        print(f"Lese Messreihen {span} aus {src['label']} …")
        print_run_list(available_runs(src, start, stop, a.device), f"Messreihen {span}:")
        return

    if a.segment < 0 or a.segment_min_n < 1:
        die("--segment ≥ 0 und --segment-min-n ≥ 1 angeben.")
    rep = make_report(src, day, runs, a.device, a.moving_only, not a.no_map, a.out, t_from, t_to,
                      a.segment, a.segment_ref, a.segment_min_n)
    for m, span in rep.get("outside", {}).items():
        print(f"\n{m!r}: keine Daten im gewählten Zeitraum (Messreihe läuft {span}).")
    if [m for m in rep["missing"] if m not in rep.get("outside", {})]:
        print("\nNicht gefunden: " + ", ".join(repr(m) for m in rep["missing"] if m not in rep.get("outside", {})))
        for m, close in rep["suggestions"].items():
            if close:
                print(f"  Meintest du statt {m!r}: {', '.join(close)}")
        print("  Alle Namen: omnt_report.py --list (bzw. --list --days 365)")
    print_summary(rep["results"])
    if rep.get("seg"):
        import segments
        sg = rep["seg"]
        print(f"Rasterzellen ({sg['seg_m']:g} m, Referenz {segments.label(sg['ref'])}):")
        for c in sg["compare"]:
            print(f"  {segments.label(c['key'])} vs. {segments.label(c['base'])} · {segments.META[c['metric']][0]}: Δ Median {segments.fmt_delta(c['median'])} "
                  f"{segments.META[c['metric']][1]} über {c['n_seg']} Zellen, besser/schlechter {c['better']}/{c['worse']}, "
                  f"p = {segments.fmt_p(c['p'])}")
    print(f"Bericht:    {rep['html']}\nPDF:        {rep['pdf']}\nExcel:      {rep['xlsx']}\n"
          f"CSV:        {rep['csv']}\nCDF-CSV:    {rep['cdf']}\nDiagramme:  {rep['charts_dir']}/ ({rep['n_charts']} × SVG + PDF, "
          f"auch als {rep['charts_zip'].name})"
          + (f"\nRaster-CSV: {rep['seg_csv']}" if rep.get("seg_csv") else ""))
    if not a.no_open and sys.platform == "darwin":
        subprocess.run(["open", str(rep["html"])], check=False)


if __name__ == "__main__":
    main()
