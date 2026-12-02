"""
OMNT Report – Rasterzellen (feste Segmentierung auf der Karte).

Mehrere Messreihen werden ortsbezogen vergleichbar gemacht, ohne dass die Einteilung von den Messungen abhängt:
Die Karte ist in ein festes Raster quadratischer Zellen geteilt (UTM-Gitter ETRS89 / UTM Zone 32N, EPSG:25832,
Kantenlänge Standard 500 m, Zellgrenzen auf Vielfachen der Kantenlänge). Jeder Messwert mit GPS-Position fällt in
genau eine Zelle; dieselbe Stelle landet in jedem Bericht in derselben Zelle. Je Zelle und Messreihe gibt es
Median, Quartile und n; verglichen werden Messreihen über die Zellwerte (gepaart, Wilcoxon-Vorzeichen-Rang-Test).

Nur Python-Standardbibliothek.
"""
from __future__ import annotations

import html
import json
import math
from collections import Counter, defaultdict

import i18n
import omnt_report as core

SEG_M = 500            # Kantenlänge der Rasterzellen in m (Standard)
MIN_N = 5              # Mindestanzahl Werte je Zelle und Messreihe, damit die Zelle verglichen wird
UTM_ZONE = 32          # ETRS89 / UTM 32N (EPSG:25832) – amtliches Gitter in Deutschland, deckt 6°–12° O ab

# key, Bezeichnung, Einheit, höher = besser, Gruppe – Reihenfolge = Reihenfolge im Bericht (5G zuerst, LTE getrennt)
SEG_METRICS = [
    ("nr_share", "5G verbunden (Anteil Messpunkte)", "%", True, "5g"),
    ("SSRSRP", "SS-RSRP 5G NR", "dBm", True, "5g"),
    ("SSSINR", "SS-SINR 5G NR", "dB", True, "5g"),
    ("SSRSRQ", "SS-RSRQ 5G NR", "dB", True, "5g"),
    ("iperf_dl", "iPerf3 Download", "Mbit/s", True, "other"),
    ("iperf_ul", "iPerf3 Upload", "Mbit/s", True, "other"),
    ("rx_mbps", "Datenverkehr Download (gemessen)", "Mbit/s", True, "other"),
    ("rtt", "Ping RTT", "ms", False, "other"),
    ("RSRP", "RSRP LTE", "dBm", True, "lte"),
    ("RSSNR", "SINR LTE (RSSNR)", "dB", True, "lte"),
    ("RSRQ", "RSRQ LTE", "dB", True, "lte"),
]
META = {k: (name, unit, hb) for k, name, unit, hb, _ in SEG_METRICS}
GROUP = {k: g for k, *_, g in SEG_METRICS}
GROUPS = [("5g", "5G NR"), ("other", "Durchsatz und Latenz"), ("lte", "4G LTE")]
# Farbklassen wie in der Karte des Berichts (Grenzen „ab“, absteigend); sonst relative Skala
COLOR_CLASSES = {"RSRP": [-80, -90, -100], "SSRSRP": [-80, -90, -100], "RSSNR": [20, 13, 0], "SSSINR": [20, 13, 0],
                 "RSRQ": [-10, -15], "SSRSRQ": [-10, -15], "nr_share": [90, 50, 10]}


def label(key: tuple) -> str:
    run, dev = key
    return f"{run or '(ohne Namen)'} · {dev or '?'}"


# ============================================================================ UTM (WGS84 ≈ ETRS89)

_A = 6378137.0
_F = 1 / 298.257223563
_E2 = _F * (2 - _F)
_EP2 = _E2 / (1 - _E2)
_K0 = 0.9996


def _lon0(zone: int) -> float:
    return math.radians(zone * 6 - 183)


def to_utm(lat: float, lon: float, zone: int = UTM_ZONE) -> tuple[float, float]:
    """Breite/Länge (Grad) → Rechtswert/Hochwert (m) in der angegebenen Zone (Nordhalbkugel)."""
    phi, lam = math.radians(lat), math.radians(lon)
    e2, e4, e6 = _E2, _E2 ** 2, _E2 ** 3
    n = _A / math.sqrt(1 - e2 * math.sin(phi) ** 2)
    t = math.tan(phi) ** 2
    c = _EP2 * math.cos(phi) ** 2
    a = math.cos(phi) * (lam - _lon0(zone))
    m = _A * ((1 - e2 / 4 - 3 * e4 / 64 - 5 * e6 / 256) * phi
              - (3 * e2 / 8 + 3 * e4 / 32 + 45 * e6 / 1024) * math.sin(2 * phi)
              + (15 * e4 / 256 + 45 * e6 / 1024) * math.sin(4 * phi)
              - (35 * e6 / 3072) * math.sin(6 * phi))
    east = _K0 * n * (a + (1 - t + c) * a ** 3 / 6 + (5 - 18 * t + t * t + 72 * c - 58 * _EP2) * a ** 5 / 120) + 500000.0
    north = _K0 * (m + n * math.tan(phi) * (a * a / 2 + (5 - t + 9 * c + 4 * c * c) * a ** 4 / 24
                                             + (61 - 58 * t + t * t + 600 * c - 330 * _EP2) * a ** 6 / 720))
    return east, north


def from_utm(east: float, north: float, zone: int = UTM_ZONE) -> tuple[float, float]:
    """Rechtswert/Hochwert (m) → Breite/Länge (Grad)."""
    e2, e4, e6 = _E2, _E2 ** 2, _E2 ** 3
    m = north / _K0
    mu = m / (_A * (1 - e2 / 4 - 3 * e4 / 64 - 5 * e6 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    p1 = (mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu) + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu)
          + (151 * e1 ** 3 / 96) * math.sin(6 * mu) + (1097 * e1 ** 4 / 512) * math.sin(8 * mu))
    c1 = _EP2 * math.cos(p1) ** 2
    t1 = math.tan(p1) ** 2
    n1 = _A / math.sqrt(1 - e2 * math.sin(p1) ** 2)
    r1 = _A * (1 - e2) / (1 - e2 * math.sin(p1) ** 2) ** 1.5
    d = (east - 500000.0) / (n1 * _K0)
    phi = p1 - (n1 * math.tan(p1) / r1) * (d * d / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1 * c1 - 9 * _EP2) * d ** 4 / 24
                                           + (61 + 90 * t1 + 298 * c1 + 45 * t1 * t1 - 252 * _EP2 - 3 * c1 * c1) * d ** 6 / 720)
    lam = _lon0(zone) + (d - (1 + 2 * t1 + c1) * d ** 3 / 6
                         + (5 - 2 * c1 + 28 * t1 - 3 * c1 * c1 + 8 * _EP2 + 24 * t1 * t1) * d ** 5 / 120) / math.cos(p1)
    return math.degrees(phi), math.degrees(lam)


def cell_of(lat: float, lon: float, size: float) -> tuple[int, int]:
    e, n = to_utm(lat, lon)
    return int(math.floor(e / size)), int(math.floor(n / size))


def cell_info(c: tuple[int, int], size: float) -> dict:
    """Kennung, Ecke unten links (UTM) und Umriss (Breite/Länge) einer Rasterzelle."""
    e0, n0 = c[0] * size, c[1] * size
    corners = [(e0, n0), (e0 + size, n0), (e0 + size, n0 + size), (e0, n0 + size)]
    poly = [[round(v, 6) for v in from_utm(e, n)] for e, n in corners]
    lat, lon = from_utm(e0 + size / 2, n0 + size / 2)
    return {"id": f"{UTM_ZONE}N E{e0:.0f} N{n0:.0f}", "e": e0, "n": n0, "poly": poly,
            "center": [round(lat, 6), round(lon, 6)]}


# ============================================================================ Statistik

def seg_stat(vals: list[float], share: bool = False) -> dict | None:
    """share=True: Werte 0/100 (5G ja/nein) – „Median“ ist dann der Anteil (Mittelwert)."""
    v = sorted(vals)
    if not v:
        return None
    if share:
        a = sum(v) / len(v)
        return {"n": len(v), "median": a, "p25": a, "p75": a, "mean": a, "min": v[0], "max": v[-1]}
    return {"n": len(v), "median": core.percentile(v, 50), "p25": core.percentile(v, 25),
            "p75": core.percentile(v, 75), "mean": sum(v) / len(v), "min": v[0], "max": v[-1]}


def wilcoxon(deltas: list[float]) -> float | None:
    """Zweiseitiger p-Wert des Wilcoxon-Vorzeichen-Rang-Tests (Normalnäherung mit Bindungs- und
    Stetigkeitskorrektur). Nullen werden verworfen. None bei weniger als 6 Differenzen ≠ 0."""
    d = [x for x in deltas if x != 0]
    n = len(d)
    if n < 6:
        return None
    order = sorted(range(n), key=lambda i: abs(d[i]))
    ranks = [0.0] * n
    ties = 0.0
    i = 0
    while i < n:
        j = i
        while j + 1 < n and abs(d[order[j + 1]]) == abs(d[order[i]]):
            j += 1
        r = (i + j + 2) / 2
        for k in range(i, j + 1):
            ranks[order[k]] = r
        t = j - i + 1
        ties += t ** 3 - t
        i = j + 1
    w_plus = sum(r for r, x in zip(ranks, d) if x > 0)
    mu = n * (n + 1) / 4
    var = n * (n + 1) * (2 * n + 1) / 24 - ties / 48
    if var <= 0:
        return None
    z = (abs(w_plus - mu) - 0.5) / math.sqrt(var)
    return max(0.0, min(1.0, math.erfc(max(z, 0) / math.sqrt(2))))


def analyze(results: dict, seg_m: float = SEG_M, ref: str | None = None, min_n: int = MIN_N) -> dict | None:
    """Rasterzellen für alle Messreihen. ref: Name der Referenz-Messreihe (Vergleichsbasis und Reihenfolge der
    Zellen; Standard: die Messreihe mit der längsten Strecke)."""
    if not seg_m or seg_m <= 0:
        return None
    keys = list(results)
    if not any(results[k].get("pts") for k in keys):
        return None
    notes = []
    refk = None
    if ref:
        refk = next((k for k in keys if ref in (k[0], label(k)) and results[k].get("pts")), None)
        if refk is None:
            notes.append(f"Referenz {ref!r} hat keine Messwerte mit Position in der Auswahl – stattdessen die längste Strecke.")
    if refk is None:
        refk = max((k for k in keys if results[k].get("pts")), key=lambda k: (results[k].get("dist_km", 0), len(results[k]["pts"])))

    # Zuordnung: Messwert → Zelle
    raw: dict = {k: defaultdict(lambda: defaultdict(list)) for k in keys}
    tech: dict = {k: defaultdict(Counter) for k in keys}
    first: dict = {k: {} for k in keys}           # Zelle → Zeitpunkt des ersten Messwerts
    assign = {}
    for k in keys:
        pts = sorted(results[k].get("pts") or [], key=lambda p: p[0])
        for t, lat, lon, vals in pts:
            c = cell_of(lat, lon, seg_m)
            first[k].setdefault(c, t)
            for m, v in vals.items():
                if m == "tech":
                    if v:
                        tech[k][c][v] += 1
                        raw[k][c]["nr_share"].append(100.0 if v.startswith("5G") else 0.0)
                elif v is not None:
                    raw[k][c][m].append(v)
        assign[k] = (len(pts), len(first[k]))

    # Reihenfolge der Zellen: wie die Referenz sie durchfährt, danach die übrigen in Fahrtreihenfolge der anderen
    order = sorted(first[refk], key=first[refk].get)
    seen = set(order)
    for k in keys:
        for c in sorted(first[k], key=first[k].get):
            if c not in seen:
                order.append(c)
                seen.add(c)
    # ungefähre Streckenposition der Referenz beim ersten Eintritt (km), zur Orientierung
    km_at: dict = {}
    track = results[refk].get("track") or []
    dist, prev = 0.0, None
    for p in track:
        if prev is not None:
            dist += core.haversine_m(prev[0], prev[1], p[0], p[1])
        prev = p
        km_at.setdefault(cell_of(p[0], p[1], seg_m), dist / 1000)
    cells = []
    for i, c in enumerate(order):
        info = cell_info(c, seg_m)
        info["nr"] = i + 1
        info["km"] = km_at.get(c)
        cells.append(info)
    n_seg = len(cells)

    metrics = [m for m, *_ in SEG_METRICS if any(raw[k][c].get(m) for k in keys for c in raw[k])]
    stats = {k: {m: [seg_stat(raw[k][c].get(m, []), m == "nr_share") if c in raw[k] else None for c in order]
                 for m in metrics} for k in keys}
    share5g = {}
    for k in keys:
        row = []
        for c in order:
            cnt = tech[k].get(c)
            tot = sum(cnt.values()) if cnt else 0
            row.append(100 * sum(v for t, v in cnt.items() if t.startswith("5G")) / tot if tot else None)
        share5g[k] = row

    # Vergleichsbasis je Messgröße: die Referenz, wenn sie dafür Werte hat, sonst die Messreihe mit den meisten
    # Zellen mit n ≥ min_n (z. B. Referenz ohne 5G-Messwerte)
    def covered(k, m):
        return sum(1 for st in stats[k][m] if st and st["n"] >= min_n)
    base = {}
    for m in metrics:
        base[m] = refk if covered(refk, m) else max(keys, key=lambda k: covered(k, m))
        if base[m] != refk and covered(base[m], m):
            notes.append(f"{META[m][0]}: Die Referenz hat dafür keine Werte; verglichen wird gegen {label(base[m])}.")
    compare = []
    for k in keys:
        for m in metrics:
            if k == base[m]:
                continue
            a, b = stats[k][m], stats[base[m]][m]
            deltas = [x["median"] - y["median"] for x, y in zip(a, b)
                      if x and y and x["n"] >= min_n and y["n"] >= min_n]
            if not deltas:
                continue
            ds = sorted(deltas)
            hb = META[m][2]
            better = sum(1 for d in deltas if (d > 0 if hb else d < 0))
            worse = sum(1 for d in deltas if (d < 0 if hb else d > 0))
            compare.append({"key": k, "metric": m, "base": base[m], "n_seg": len(deltas), "median": core.percentile(ds, 50),
                            "mean": sum(ds) / len(ds), "p25": core.percentile(ds, 25), "p75": core.percentile(ds, 75),
                            "better": better, "worse": worse, "p": wilcoxon(deltas)})
    if any(abs(lon - 9) > 3.5 for k in keys for _, _, lon, _ in (results[k].get("pts") or [])[:1]):
        notes.append("Ein Teil der Messwerte liegt außerhalb von UTM-Zone 32 (6°–12° O). Das Raster gilt dort weiter, "
                     "die Zellen sind aber nicht mehr genau quadratisch.")
    return {"seg_m": seg_m, "min_n": min_n, "ref": refk, "cells": cells, "n_seg": n_seg, "keys": keys,
            "assign": assign, "metrics": metrics, "stats": stats, "share5g": share5g, "compare": compare, "notes": notes}


# ============================================================================ Tabellen (CSV/Excel)

SEG_COLS = ["Nr", "Zelle", "UTM32_E", "UTM32_N", "Breite_Mitte", "Laenge_Mitte", "km_Referenz", "Messreihe", "Geraet",
            "Referenz", "Metrik", "Einheit", "n", "Median", "P25", "P75", "Mittel", "Min", "Max", "Anteil_5G_pct"]
CMP_COLS = ["Messreihe", "Geraet", "Vergleichsbasis", "Metrik", "Einheit", "Zellen", "Delta_Median", "Delta_Mittel",
            "Delta_P25", "Delta_P75", "besser", "schlechter", "p_Wilcoxon"]


def seg_rows(seg: dict) -> list[list]:
    rows = []
    for k in seg["keys"]:
        for m in seg["metrics"]:
            for i, st in enumerate(seg["stats"][k][m]):
                if not st:
                    continue
                c = seg["cells"][i]
                rows.append([c["nr"], c["id"], c["e"], c["n"], c["center"][0], c["center"][1],
                             None if c["km"] is None else round(c["km"], 2), k[0], k[1], k == seg["ref"],
                             META[m][0], META[m][1], st["n"], st["median"], st["p25"], st["p75"], st["mean"],
                             st["min"], st["max"], seg["share5g"][k][i]])
    return rows


def cmp_rows(seg: dict) -> list[list]:
    return [[c["key"][0], c["key"][1], label(c["base"]), META[c["metric"]][0], META[c["metric"]][1], c["n_seg"],
             c["median"], c["mean"], c["p25"], c["p75"], c["better"], c["worse"], c["p"]] for c in seg["compare"]]


def write_csv(path, seg: dict) -> None:
    import csv
    def f(v):
        if v is None:
            return ""
        if isinstance(v, bool):
            return i18n.tr("ja") if v else ""
        if isinstance(v, float):
            return f"{v:.3f}"
        return v
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow([i18n.tr(c) for c in SEG_COLS])
        for r in seg_rows(seg):
            w.writerow([i18n.tr_cell(f(v)) if i not in (4, 5) else f"{v:.6f}" for i, v in enumerate(r)])
        if seg["compare"]:
            w.writerow([])
            w.writerow([i18n.tr(c) for c in CMP_COLS])
            for r in cmp_rows(seg):
                w.writerow([i18n.tr_cell(f(v)) for v in r])


# ============================================================================ HTML

def fmt_delta(v) -> str:
    return "–" if v is None else ("+" if v > 0 else "") + core.fmt_num(v)


def fmt_p(p) -> str:
    dec = "," if i18n.get_lang() == "de" else "."
    return "–" if p is None else (f"< 0{dec}001" if p < 0.001 else f"{p:.3f}".replace(".", dec))


def profile_series(seg: dict, m: str):
    """Je Messreihe Punkte (Zellen-Nr., Wert) der Zellen mit n ≥ min_n; None = Lücke."""
    out = []
    for k in seg["keys"]:
        pts = [(c["nr"], st["median"]) if st and st["n"] >= seg["min_n"] else None
               for c, st in zip(seg["cells"], seg["stats"][k][m])]
        if any(pts):
            out.append((label(k) + (" (Referenz)" if k == seg["ref"] else ""), pts))
    return out


def svg_profile(seg: dict, m: str, width: int = 1100, height: int = 260) -> str:
    series = profile_series(seg, m)
    if not series:
        return ""
    name, unit, hb = META[m]
    vals = [p[1] for _, pts in series for p in pts if p]
    lo, hi = min(vals), max(vals)
    if hi - lo < 1e-9:
        lo, hi = lo - 1, hi + 1
    pad = (hi - lo) * 0.08
    lo, hi = (lo - pad, hi + pad) if m != "nr_share" else (0, 100)
    L0, L1 = 0.5, seg["n_seg"] + 0.5
    ml, mr, mt = 52, 14, 28
    ph = height - mt - 36
    pw = width - ml - mr
    total = height + 16 * len(series)
    X = lambda x: ml + pw * (x - L0) / (L1 - L0)
    Y = lambda v: mt + ph * (1 - (v - lo) / (hi - lo))
    o = [f'<svg class="cdf" width="{width}" height="{total}" viewBox="0 0 {width} {total}" role="img" '
         f'aria-label="{html.escape(name)}"><title>{html.escape(name)} je Rasterzelle</title>',
         f'<text x="{ml}" y="17" font-size="13" font-weight="600" fill="#111827">{html.escape(name)} – '
         f'{"Anteil" if m == "nr_share" else "Median"} je Rasterzelle ({seg["seg_m"]:g} m)</text>']
    for t in core.nice_ticks(lo, hi, 5):
        if lo <= t <= hi:
            o.append(f'<line x1="{ml}" x2="{ml + pw}" y1="{Y(t):.1f}" y2="{Y(t):.1f}" stroke="#eef0f3"/>'
                     f'<text x="{ml - 6}" y="{Y(t) + 3:.1f}" font-size="10" text-anchor="end" fill="#6b7280">{core.fmt_num(t)}</text>')
    for t in core.nice_ticks(1, seg["n_seg"], 10):
        if 1 <= t <= seg["n_seg"] and t == int(t):
            o.append(f'<line x1="{X(t):.1f}" x2="{X(t):.1f}" y1="{mt}" y2="{mt + ph}" stroke="#eef0f3"/>'
                     f'<text x="{X(t):.1f}" y="{mt + ph + 14}" font-size="10" text-anchor="middle" fill="#6b7280">{int(t)}</text>')
    o.append(f'<rect x="{ml}" y="{mt}" width="{pw}" height="{ph}" fill="none" stroke="#d1d5db"/>'
             f'<text x="{ml + pw / 2:.1f}" y="{mt + ph + 30}" font-size="11" text-anchor="middle" fill="#374151">'
             f'Rasterzelle Nr. (Reihenfolge der Durchfahrt der Referenz)</text>'
             f'<text x="12" y="{mt + ph / 2:.1f}" font-size="11" text-anchor="middle" fill="#374151" '
             f'transform="rotate(-90 12 {mt + ph / 2:.1f})">{html.escape(unit)}</text>')
    for i, (lbl, pts) in enumerate(series):
        col = core.PALETTE[i % len(core.PALETTE)]
        runs, cur = [], []
        for p in pts:
            if p is None:
                if cur:
                    runs.append(cur)
                cur = []
            else:
                cur.append(p)
        if cur:
            runs.append(cur)
        for r in runs:
            if len(r) > 1:
                o.append(f'<polyline points="{" ".join(f"{X(a):.1f},{Y(v):.1f}" for a, v in r)}" fill="none" '
                         f'stroke="{col}" stroke-width="1.6"/>')
            o += [f'<circle cx="{X(a):.1f}" cy="{Y(v):.1f}" r="2.6" fill="{col}"/>' for a, v in r]
        ly = mt + ph + 46 + 16 * i
        o.append(f'<line x1="{ml}" x2="{ml + 22}" y1="{ly - 4}" y2="{ly - 4}" stroke="{col}" stroke-width="2"/>'
                 f'<text x="{ml + 28}" y="{ly}" font-size="11" fill="#374151">{html.escape(lbl)} – '
                 f'{sum(1 for p in pts if p)} von {seg["n_seg"]} Zellen mit n ≥ {seg["min_n"]}</text>')
    o.append("</svg>")
    return "".join(o)


def _cmp_table(seg: dict, comps: list) -> str:
    rows = "".join(
        f"<tr><th>{html.escape(label(c['key']))}</th><td style='text-align:left'>{html.escape(META[c['metric']][0])}</td>"
        f"<td style='text-align:left'>{html.escape(label(c['base']))}</td>"
        f"<td>{c['n_seg']}</td><td><b>{fmt_delta(c['median'])}</b> {html.escape(META[c['metric']][1])}</td>"
        f"<td>{fmt_delta(c['p25'])} … {fmt_delta(c['p75'])}</td><td>{fmt_delta(c['mean'])}</td>"
        f"<td>{c['better']} / {c['worse']}</td><td>{fmt_p(c['p'])}</td></tr>" for c in comps)
    return (f"<table class='stats'><thead><tr><th>Messreihe</th><th style='text-align:left'>Metrik</th>"
            f"<th style='text-align:left'>gegen</th>"
            f"<th>Zellen</th><th>Δ Median</th><th>Δ P25 … P75</th><th>Δ Mittel</th><th>besser / schlechter</th>"
            f"<th>p</th></tr></thead><tbody>{rows}</tbody></table>")


def km_txt(c: dict) -> str:
    return "" if c["km"] is None else f"{c['km']:.1f}"


def _value_table(seg: dict, m: str) -> str:
    ref, keys = seg["ref"], seg["keys"]
    name, unit, _ = META[m]
    head = "".join(f"<th>{html.escape(label(k))}{' (Ref.)' if k == ref else ''}</th>" for k in keys)
    body = []
    for i, c in enumerate(seg["cells"]):
        cells, any_val = [], False
        for k in keys:
            st = seg["stats"][k][m][i]
            if not st:
                cells.append("<td class='muted'>–</td>")
                continue
            any_val = True
            weak = st["n"] < seg["min_n"]
            tip = "" if m == "nr_share" else f" title='P25 {core.fmt_num(st['p25'])} · P75 {core.fmt_num(st['p75'])}'"
            cells.append(f"<td{' class=muted' if weak else ''}{tip}>{core.fmt_num(st['median'])} <span class=muted>({st['n']})</span></td>")
        if any_val:
            body.append(f"<tr><th>{c['nr']}</th><td style='text-align:left'>{c['id']}</td><td>{km_txt(c)}</td>{''.join(cells)}</tr>")
    what = "Anteil" if m == "nr_share" else "Median"
    return (f"<details><summary>{html.escape(name)} [{html.escape(unit)}] je Rasterzelle ({what} (n))</summary>"
            f"<table class='stats'><thead><tr><th>Nr.</th><th style='text-align:left'>Zelle (UTM 32N, Ecke SW)</th>"
            f"<th>km Ref.</th>{head}</tr></thead><tbody>{''.join(body)}</tbody></table></details>")


def html_section(seg: dict) -> tuple[str, dict]:
    """Abschnitt für den HTML-Bericht und Daten für die Karte. Gruppen: 5G NR, Durchsatz/Latenz, 4G LTE (getrennt)."""
    ref, keys = seg["ref"], seg["keys"]
    assign = "".join(
        f"<tr><th>{html.escape(label(k))}{' <span class=muted>(Referenz)</span>' if k == ref else ''}</th>"
        f"<td>{seg['assign'][k][0]}</td><td>{seg['assign'][k][1]}</td></tr>" for k in keys)
    groups = []
    for g, title in GROUPS:
        ms = [m for m in seg["metrics"] if GROUP[m] == g]
        if not ms:
            if g == "5g":
                groups.append("<h3 class='grp'>5G NR</h3><p class='muted'>Keine 5G-Informationen mit Position.</p>")
            continue
        comps = [c for m in ms for c in seg["compare"] if c["metric"] == m]
        part = [f"<h3 class='grp'>{title}</h3>"]
        if g == "5g" and "SSRSRP" not in ms:
            part.append("<p style='color:#92400e'>Keine 5G-Signalwerte (SS-RSRP) – Android hat für die 5G-Zelle keine "
                        "Messwerte geliefert. Ausgewertet ist nur, wo 5G verbunden war.</p>")
        if comps:
            part.append("<h4>Vergleich (gegen die Referenz bzw. die Vergleichsbasis)</h4>" + _cmp_table(seg, comps))
        part.append("<div class='cdfgrid'>" + "".join(svg_profile(seg, m) for m in ms) + "</div>")
        part += [_value_table(seg, m) for m in ms]
        groups.append("".join(part))
    notes = "".join(f"<li>{html.escape(n)}</li>" for n in seg["notes"])
    mapdata = {"cells": [{"poly": c["poly"], "id": c["id"], "nr": c["nr"], "km": c["km"]} for c in seg["cells"]],
               "keys": [label(k) + (" (Referenz)" if k == ref else "") for k in keys],
               "metrics": [{"key": m, "name": META[m][0], "unit": META[m][1], "hb": META[m][2],
                            "cls": COLOR_CLASSES.get(m)} for m in seg["metrics"]],
               "med": {m: [[None if not st else [round(st["median"], 2), st["n"]] for st in seg["stats"][k][m]]
                           for k in keys] for m in seg["metrics"]},
               "min_n": seg["min_n"]}
    sec = f"""
<section id="abschnitte">
  <h2>Rasterzellen <span class="muted">· {seg['seg_m']:g} m × {seg['seg_m']:g} m · Referenz {html.escape(label(ref))}</span></h2>
  <p class="muted">Die Karte ist in ein <b>festes Raster</b> quadratischer Zellen geteilt: UTM-Gitter ETRS89 / UTM 32N
  (EPSG:25832), Kantenlänge {seg['seg_m']:g} m, Zellgrenzen auf vollen Vielfachen von {seg['seg_m']:g} m. Die Einteilung
  hängt nicht von den Messungen ab – dieselbe Stelle liegt in jedem Bericht in derselben Zelle (Kennung = Rechts-/Hochwert
  der Südwestecke). Jeder Messwert mit GPS-Position fällt in genau eine Zelle. Je Zelle zählt der Median aller Werte
  darin (beim 5G-Anteil der Anteil der Messpunkte mit 5G) – so werden Messreihen am selben Ort verglichen, unabhängig
  von Geschwindigkeit, Standzeiten und Fahrtrichtung. Nummeriert sind die Zellen in der Reihenfolge, in der die
  Referenz sie durchfährt (danach die übrigen); „km Ref.“ ist die ungefähre Position auf der Referenzfahrt.
  Vergleich: Δ = Wert der Messreihe − Wert der Vergleichsbasis je Zelle, nur Zellen mit mindestens {seg['min_n']} Werten
  in beiden; „besser/schlechter“ zählt Zellen (bei Ping ist kleiner besser); p = Wilcoxon-Vorzeichen-Rang-Test
  (ab 6 Zellen), p &lt; 0,05 = Unterschied vermutlich nicht zufällig. Profile: Zellen mit weniger als {seg['min_n']}
  Werten fehlen (Lücke); Tabellen: grau = weniger als {seg['min_n']} Werte.</p>
  <table class="stats"><thead><tr><th>Messreihe</th><th>Messwerte mit Position</th><th>Zellen mit Daten</th>
  </tr></thead><tbody>{assign}</tbody></table>
  <h3>Karte</h3><p class="muted">Farbe = Wert der Zelle (Signal: Klassen wie im Bericht, 5G-Anteil ≥ 90/50/10 %,
  sonst Quartile aller Zellen); grau = weniger als {seg['min_n']} Werte; ohne Rand = keine Werte dieser Messreihe.
  Maus über eine Zelle zeigt alle Messreihen.</p>
  <div style="margin-bottom:6px">Größe <select id="segm"></select> · Messreihe <select id="segk"></select></div>
  <div id="segmap" class="map" style="height:460px"></div>
  {''.join(groups)}
  {('<h3>Hinweise</h3><ul class="notes">' + notes + '</ul>') if notes else ''}
</section>"""
    return sec, mapdata


SEG_JS = r"""
<script>
(function () {
  const S = SEGDATA;
  if (!S) return;
  const selM = document.getElementById('segm'), selK = document.getElementById('segk');
  selM.innerHTML = S.metrics.map((m, i) => `<option value="${i}">${m.name}</option>`).join('');
  selK.innerHTML = S.keys.map((k, i) => `<option value="${i}">${k}</option>`).join('');
  const COL = ['#15803d', '#65a30d', '#f59e0b', '#dc2626'];
  function colorFn(mi) {
    const m = S.metrics[mi];
    if (m.cls) return v => { for (let i = 0; i < m.cls.length; i++) if (v >= m.cls[i]) return COL[m.cls.length === 2 ? [0, 2][i] : i];
                             return COL[3]; };
    const all = [].concat(...S.med[m.key]).filter(x => x).map(x => x[0]).sort((a, b) => a - b);
    const q = p => all[Math.min(all.length - 1, Math.floor(p * all.length))];
    const t = [q(.75), q(.5), q(.25)];
    return v => { const r = m.hb ? (v >= t[0] ? 0 : v >= t[1] ? 1 : v >= t[2] ? 2 : 3)
                                 : (v <= t[2] ? 0 : v <= t[1] ? 1 : v <= t[0] ? 2 : 3); return COL[r]; };
  }
  function tip(mi, i) {
    const m = S.metrics[mi], c = S.cells[i];
    let s = `Zelle ${c.nr} · ${c.id}${c.km !== null ? ' · km ' + c.km.toFixed(1) : ''}<br>${m.name} (n):`;
    S.keys.forEach((k, ki) => { const x = S.med[m.key][ki][i]; s += `<br>${k}: ${x ? x[0] + ' ' + m.unit + ' (' + x[1] + ')' : '–'}`; });
    return s;
  }
  function style(mi, ki, i) {
    const x = S.med[S.metrics[mi].key][ki][i];
    if (!x) return {color: '#9ca3af', weight: 0.6, fill: false, opacity: .6};
    const col = x[1] >= S.min_n ? colorFn(mi)(x[0]) : '#9ca3af';
    return {color: '#374151', weight: 0.6, fillColor: col, fillOpacity: .6};
  }
  const el = document.getElementById('segmap');
  let draw;
  if (typeof L !== 'undefined') {
    const map = L.map(el);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {maxZoom: 19, attribution: '&copy; OpenStreetMap-Mitwirkende'}).addTo(map);
    const layer = L.layerGroup().addTo(map);
    const all = S.cells.map(c => c.poly).flat();
    if (all.length) map.fitBounds(all, {padding: [10, 10]});
    draw = () => {
      layer.clearLayers();
      const mi = +selM.value, ki = +selK.value;
      S.cells.forEach((c, i) => L.polygon(c.poly, style(mi, ki, i)).bindTooltip(tip(mi, i), {sticky: true}).addTo(layer));
    };
  } else {
    draw = () => {
      const W = el.clientWidth || 600, H = el.clientHeight || 380, pad = 14;
      const pts = S.cells.map(c => c.poly).flat(); if (!pts.length) return;
      const la = pts.map(p => p[0]), lo = pts.map(p => p[1]);
      const la0 = Math.min(...la), la1 = Math.max(...la), lo0 = Math.min(...lo), lo1 = Math.max(...lo);
      const k = Math.cos((la0 + la1) / 2 * Math.PI / 180);
      const s = Math.min((W - 2 * pad) / Math.max((lo1 - lo0) * k, 1e-9), (H - 2 * pad) / Math.max(la1 - la0, 1e-9));
      const X = v => pad + (v - lo0) * k * s, Y = v => H - pad - (v - la0) * s;
      const mi = +selM.value, ki = +selK.value;
      let svg = `<svg width="${W}" height="${H}" xmlns="http://www.w3.org/2000/svg">`;
      S.cells.forEach((c, i) => { const st = style(mi, ki, i);
        svg += `<polygon points="${c.poly.map(p => X(p[1]).toFixed(1) + ',' + Y(p[0]).toFixed(1)).join(' ')}" fill="${st.fill === false ? 'none' : st.fillColor}" fill-opacity="${st.fillOpacity || 0}" stroke="${st.color}" stroke-width="0.6"><title>Zelle ${c.nr} · ${c.id}</title></polygon>`; });
      el.innerHTML = svg + `<text x="8" y="${H - 6}" font-size="11" fill="#6b7280">ohne Hintergrundkarte (offline)</text></svg>`;
    };
  }
  selM.onchange = selK.onchange = draw;
  draw();
})();
</script>"""


def html_js(mapdata: dict | None) -> str:
    if not mapdata:
        return ""
    return f"<script>const SEGDATA = {json.dumps(mapdata)};</script>" + SEG_JS
