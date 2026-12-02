"""
OMNT Report – grafische Oberfläche im Browser.

Startet einen kleinen Webserver nur auf 127.0.0.1 und öffnet die Oberfläche im Standardbrowser:
Zeitraum oder Messtag wählen → Messreihen laden → anhaken → Auswerten → Bericht erscheint rechts.

    python3 omnt_report.py --gui
"""
from __future__ import annotations

import html
import json
import secrets
import subprocess
import sys
import threading
import webbrowser
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import i18n
import omnt_report as core


class State:
    def __init__(self, config: Path | None, logs: Path | None, out: Path, seg_m: float = 500, lang: str = "de"):
        self.config = config
        self.seg_m = seg_m
        self.lang = lang
        self.out = Path(out).expanduser()
        self.lock = threading.Lock()
        self.src: dict | None = None
        self.error = ""
        self.set_source(logs)

    def set_source(self, logs: Path | None) -> None:
        try:
            self.src = core.open_source(logs, self.config)
            self.error = ""
        except core.ReportError as e:
            self.src, self.error = None, str(e)


def run_json(r: dict) -> dict:
    a = datetime.fromtimestamp(r["first"] / 1000, core.TZ)
    b = datetime.fromtimestamp(r["last"] / 1000, core.TZ)
    kinds = [k for k in ("SignalStrength", "Location", "Ping", "Iperf3") if k in r["kinds"]]
    names = {"SignalStrength": "Signal", "Location": "GPS", "Ping": "Ping", "Iperf3": "iPerf3"}
    return {"run": r["run"], "device": r["device"], "day": a.date().isoformat(),
            "start": a.strftime("%d.%m.%Y %H:%M"),
            "end": b.strftime("%H:%M" if a.date() == b.date() else "%d.%m.%Y %H:%M"),
            "duration": core.fmt_dur((r["last"] - r["first"]) / 1000), "kinds": [names[k] for k in kinds]}


def summary_json(results: dict) -> list[dict]:
    out = []
    for (run, dev), res in results.items():
        m = res["metrics"]
        key = {}
        if res.get("nr"):
            key["5G verbunden"] = f"{res['nr']['share']:.0f} % der Zeit"
        for k in ("SSRSRP", "SSSINR", "RSRP", "RSSNR"):
            if m.get(k):
                key[core.METRIC_INFO[k][0]] = f"{core.fmt_num(m[k]['median'])} {core.METRIC_INFO[k][1]}"
        for p in res["ping"]:
            if p["stats"]:
                key[f"Ping {p['host']}"] = f"{core.fmt_num(p['stats']['median'])} ms"
        for t in res["iperf"]:
            if t["mbps"]:
                key[f"iPerf3 {t['direction'].split(' (')[0]}"] = f"{core.fmt_num(t['mbps']['median'])} Mbit/s"
        facts = {k: v for k, v in res["facts"].items()
                 if k in ("Dauer", "Strecke", "Technik (Zeitanteil)", "Roaming (Netz ≠ SIM)", "Abbrüche Datenverbindung")}
        out.append({"run": run, "device": dev, "facts": facts, "medians": key})
    return out


EXPORTS = [("PDF", ".pdf"), ("Excel", ".xlsx"), ("CSV", ".csv"), ("CDF-CSV", "_cdf.csv"), ("Raster-CSV", "_raster.csv"),
           ("Diagramme (ZIP)", "_diagramme.zip")]


def files_for(out: Path, stem: str) -> list[dict]:
    """Vorhandene Exporte zu einem Bericht, für die Knöpfe in der Oberfläche."""
    return [{"label": lbl, "url": "/reports/" + stem + suf} for lbl, suf in EXPORTS if (out / (stem + suf)).is_file()]


def make_handler(state: State, token: str, server_ref: list):
    class H(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").split(":")[0]
            return host in ("127.0.0.1", "localhost")

        def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            obj = i18n.tr_obj(obj)
            self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, b"forbidden", "text/plain")
            url = urlparse(self.path)
            path = url.path
            if path == "/":
                q = parse_qs(url.query)
                lang = i18n.set_lang((q.get("lang") or [state.lang])[0])
                page = i18n.tr(PAGE).replace("__TOKEN__", token).replace("__VERSION__", core.VERSION)
                page = page.replace("__LANG__", lang).replace('<html lang="de">', f'<html lang="{lang}">', 1)
                return self._send(200, page.encode(), "text/html; charset=utf-8")
            if path.startswith("/reports/"):
                name = Path(unquote(path[len("/reports/"):])).name
                f = state.out / name
                types = {".html": "text/html; charset=utf-8", ".csv": "text/csv; charset=utf-8",
                         ".pdf": "application/pdf", ".zip": "application/zip",
                         ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
                if f.suffix in types and f.is_file():
                    inline = f.suffix in (".html", ".pdf")
                    extra = None if inline else {"Content-Disposition": f'attachment; filename="{name}"'}
                    return self._send(200, f.read_bytes(), types[f.suffix], extra)
            self._send(404, b"not found", "text/plain")

        def do_POST(self):
            if not self._host_ok() or self.headers.get("X-Token") != token:
                return self._send(403, b"forbidden", "text/plain")
            n = int(self.headers.get("Content-Length") or 0)
            try:
                req = json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                return self._json({"error": "Ungültige Anfrage"}, 400)
            i18n.set_lang(req.get("lang") or state.lang)
            path = urlparse(self.path).path
            try:
                if path == "/api/info":
                    return self._json(self._info())
                if path == "/api/source":
                    with state.lock:
                        state.set_source(Path(req["path"]).expanduser() if req.get("mode") == "logs" and req.get("path") else None)
                    return self._json(self._info())
                if path == "/api/runs":
                    return self._json(self._runs(req))
                if path == "/api/report":
                    return self._json(self._report(req))
                if path == "/api/reports":
                    return self._json(self._reports())
                if path == "/api/quit":
                    self._json({"ok": True})
                    threading.Thread(target=server_ref[0].shutdown, daemon=True).start()
                    return
            except core.ReportError as e:
                return self._json({"error": str(e), "suggestions": e.suggestions})
            except Exception as e:  # noqa: BLE001 – Fehler in der Oberfläche anzeigen statt Absturz
                return self._json({"error": f"{type(e).__name__}: {e}"})
            self._send(404, b"not found", "text/plain")

        def _info(self):
            src = state.src
            return {"version": core.VERSION, "error": state.error,
                    "mode": ("logs" if src and "logs" in src else "db") if src else None,
                    "source": src["label"] if src else "", "logs": str(src["logs"]) if src and "logs" in src else "",
                    "out": str(state.out), "today": datetime.now(core.TZ).date().isoformat(), "seg_m": state.seg_m}

        def _need_src(self):
            if not state.src:
                raise core.ReportError(state.error or "Keine Datenquelle eingerichtet.")
            return state.src

        def _window(self, req, day):
            tf = core.parse_when(req["t_from"], day) if req.get("t_from") else None
            tt = core.parse_when(req["t_to"], day) if req.get("t_to") else None
            return tf, tt

        def _runs(self, req):
            src = self._need_src()
            now = datetime.now(core.TZ)
            day = None
            if req.get("day"):
                day = core.try_day(req["day"])
                if not day:
                    raise core.ReportError(f"Datum nicht erkannt: {req['day']}")
            tf, tt = self._window(req, day)
            if day or tf or tt:
                start, stop = core.time_range(day, tf, tt)
            elif req.get("days"):
                start, stop = now - timedelta(days=int(req["days"])), now + timedelta(days=1)
            else:
                start, stop = None, None
            with state.lock:
                runs = core.available_runs(src, start, stop, req.get("device") or None)
            return {"runs": [run_json(r) for r in sorted(runs, key=lambda r: -r["first"])]}

        def _report(self, req):
            src = self._need_src()
            day = core.try_day(req["day"]) if req.get("day") else None
            if req.get("day") and not day:
                raise core.ReportError(f"Datum nicht erkannt: {req['day']}")
            runs = list(dict.fromkeys(x.strip() for x in req.get("runs", []) if x and x.strip()))
            tf, tt = self._window(req, day)
            try:
                seg_m = float(req.get("seg_m", state.seg_m) or 0)
            except (TypeError, ValueError):
                raise core.ReportError("Rastergröße bitte als Zahl in Metern angeben.")
            if seg_m < 0:
                raise core.ReportError("Rastergröße ≥ 0 m angeben (0 = aus).")
            with state.lock:
                rep = core.make_report(src, day, runs, req.get("device") or None, bool(req.get("moving_only")),
                                       bool(req.get("map", True)), state.out, tf, tt,
                                       seg_m, req.get("seg_ref") or None, lang=i18n.get_lang())
            return {"title": rep["title"], "html_url": "/reports/" + rep["html"].name,
                    "csv_url": "/reports/" + rep["csv"].name, "cdf_url": "/reports/" + rep["cdf"].name,
                    "files": files_for(state.out, rep["html"].stem),
                    "missing": [m for m in rep["missing"] if m not in rep.get("outside", {})],
                    "outside": rep.get("outside", {}),
                    "suggestions": rep["suggestions"], "summary": summary_json(rep["results"])}

        def _reports(self):
            if not state.out.is_dir():
                return {"reports": []}
            files = sorted(state.out.glob("omnt-report_*.html"), key=lambda p: -p.stat().st_mtime)[:30]
            return {"reports": [{"name": f.stem.replace("omnt-report_", ""), "url": "/reports/" + f.name,
                                 "files": files_for(state.out, f.stem),
                                 "csv_url": "/reports/" + f.with_suffix(".csv").name if f.with_suffix(".csv").exists() else "",
                                 "cdf_url": "/reports/" + f.stem + "_cdf.csv" if (state.out / (f.stem + "_cdf.csv")).exists() else "",
                                 "time": datetime.fromtimestamp(f.stat().st_mtime, core.TZ).strftime("%d.%m. %H:%M")}
                                for f in files]}

    return H


def serve(config: Path | None, logs: Path | None, out: Path, port: int = 8765, open_browser: bool = True,
          seg_m: float = 500, lang: str = "de") -> None:
    state = State(config, logs, out, seg_m, lang)
    token = secrets.token_urlsafe(18)
    server_ref: list = []
    httpd = None
    for p in range(port, port + 20):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", p), make_handler(state, token, server_ref))
            break
        except OSError:
            continue
    if httpd is None:
        core.die(f"Kein freier Port zwischen {port} und {port + 19}.")
    server_ref.append(httpd)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    print(f"OMNT Report {core.VERSION} – Oberfläche: {url}")
    print(f"Quelle: {state.src['label'] if state.src else state.error}")
    print("Beenden: im Browser auf „Beenden“ klicken oder hier Ctrl+C.")
    if open_browser:
        if sys.platform == "darwin":
            subprocess.run(["open", url], check=False)
        else:
            webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        print("Oberfläche beendet.")


PAGE = r"""<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8">
<title>OMNT Report</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root { --b:#1e3a8a; --bl:#dbeafe; --g:#6b7280; --line:#e5e7eb; --bg:#f8fafc; --ok:#15803d; --err:#b91c1c; }
* { box-sizing: border-box; }
html, body { height: 100%; margin: 0; }
body { font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; color: #111827; background: var(--bg);
       display: flex; flex-direction: column; }
header { display: flex; align-items: center; gap: 12px; padding: 10px 18px; background: #fff; border-bottom: 1px solid var(--line); }
header h1 { font-size: 18px; margin: 0; } header .ver { color: var(--g); font-size: 12px; }
header .src { margin-left: auto; color: var(--g); font-size: 12px; max-width: 50%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
button, .btn { font: inherit; border: 1px solid var(--line); background: #fff; border-radius: 8px; padding: 6px 12px; cursor: pointer; color: #111827; text-decoration: none; }
button:hover, .btn:hover { border-color: #9ca3af; }
button.primary { background: var(--b); border-color: var(--b); color: #fff; font-weight: 600; }
button.primary:disabled { opacity: .5; cursor: default; }
button.link { border: none; background: none; color: var(--b); padding: 2px 4px; }
main { flex: 1; display: grid; grid-template-columns: 400px 1fr; min-height: 0; }
aside { overflow-y: auto; padding: 14px 16px 24px; border-right: 1px solid var(--line); background: #fff; }
section.card { margin-bottom: 18px; }
section.card h2 { font-size: 13px; text-transform: uppercase; letter-spacing: .04em; color: var(--g); margin: 0 0 8px; }
.seg { display: inline-flex; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; margin-bottom: 8px; }
.seg button { border: none; border-radius: 0; padding: 6px 14px; }
.seg button.on { background: var(--bl); color: var(--b); font-weight: 600; }
.row { display: flex; gap: 8px; align-items: center; margin: 6px 0; flex-wrap: wrap; }
input[type=date], input[type=text], select, textarea { font: inherit; padding: 6px 8px; border: 1px solid var(--line); border-radius: 8px; background: #fff; }
textarea { width: 100%; resize: vertical; min-height: 54px; }
.runs { border: 1px solid var(--line); border-radius: 8px; max-height: 340px; overflow-y: auto; }
.run { display: grid; grid-template-columns: 22px 1fr; gap: 6px; padding: 7px 10px; border-bottom: 1px solid var(--line); cursor: pointer; }
.run:last-child { border-bottom: none; } .run:hover { background: #f9fafb; } .run.sel { background: #eff6ff; }
.run .name { font-weight: 600; word-break: break-all; } .run .meta { color: var(--g); font-size: 12px; }
.chip { display: inline-block; font-size: 11px; padding: 0 6px; border-radius: 10px; background: #f3f4f6; color: #374151; margin-right: 3px; }
.muted { color: var(--g); font-size: 12px; } .err { color: var(--err); } .ok { color: var(--ok); }
.status { margin-top: 8px; min-height: 20px; }
.sugg button { margin: 2px 4px 0 0; }
.right { display: flex; flex-direction: column; min-height: 0; }
.toolbar { display: flex; align-items: center; gap: 8px; padding: 8px 14px; background: #fff; border-bottom: 1px solid var(--line); min-height: 46px; }
.toolbar .title { font-weight: 600; margin-right: auto; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
iframe { flex: 1; width: 100%; border: none; background: #fff; }
.empty { flex: 1; display: flex; align-items: center; justify-content: center; color: var(--g); text-align: center; padding: 40px; }
.hist a { display: block; padding: 4px 0; color: var(--b); text-decoration: none; word-break: break-all; }
.hist a:hover { text-decoration: underline; } .hist .t { color: var(--g); font-size: 11px; }
.spin { display: inline-block; width: 12px; height: 12px; border: 2px solid var(--bl); border-top-color: var(--b); border-radius: 50%; animation: s 1s linear infinite; vertical-align: -2px; margin-right: 6px; }
@keyframes s { to { transform: rotate(360deg); } }
.srcbox { display: none; padding: 10px 18px; background: #fff; border-bottom: 1px solid var(--line); }
.srcbox.open { display: block; }
.setup { background: #fef3c7; border: 1px solid #fcd34d; border-radius: 8px; padding: 10px; font-size: 13px; }
</style></head><body>
<header>
  <h1>OMNT Report</h1><span class="ver">Version __VERSION__</span>
  <span class="src" id="src" title=""></span>
  <select id="lang" title="Sprache / Language"><option value="de">DE</option><option value="en">EN</option></select>
  <button id="srcbtn">Quelle</button>
  <button id="quit">Beenden</button>
</header>
<div class="srcbox" id="srcbox">
  <div class="row">
    <label><input type="radio" name="mode" value="db" checked> InfluxDB (aus config.toml)</label>
    <label><input type="radio" name="mode" value="logs"> Ordner mit OMNT-Logdateien:</label>
    <input type="text" id="logpath" placeholder="/Users/…/omnt_log" style="flex:1; min-width:260px">
    <button id="srcapply">Übernehmen</button>
  </div>
</div>
<main>
  <aside>
    <div id="setup"></div>
    <section class="card">
      <h2>1 · Zeitraum</h2>
      <div class="seg"><button id="m-range" class="on">Zeitraum</button><button id="m-day">Messtag</button></div>
      <div class="row" id="rangebox">
        <select id="days"><option value="7">letzte 7 Tage</option><option value="30" selected>letzte 30 Tage</option>
          <option value="90">letzte 90 Tage</option><option value="365">letztes Jahr</option><option value="0">alle</option></select>
        <button id="load">Messreihen laden</button>
      </div>
      <div class="row" id="daybox" style="display:none">
        <input type="date" id="day"><button id="load2">Messreihen laden</button>
      </div>
      <div class="muted" style="margin-top:8px">Zeitfenster (optional) – grenzt Liste und Auswertung ein:</div>
      <div class="row" id="winday" style="display:none">von <input type="time" id="tf-time" step="1">
        bis <input type="time" id="tt-time" step="1"><button class="link" id="winclear1">leeren</button></div>
      <div class="row" id="winrange">von <input type="datetime-local" id="tf-dt" step="1">
        bis <input type="datetime-local" id="tt-dt" step="1"><button class="link" id="winclear2">leeren</button></div>
    </section>
    <section class="card">
      <h2>2 · Messreihen <span id="cnt" class="muted"></span></h2>
      <div class="row"><input type="text" id="filter" placeholder="Filtern …" style="flex:1">
        <button class="link" id="all">alle</button><button class="link" id="none">keine</button></div>
      <div class="runs" id="runs"><div class="run"><div></div><div class="muted">Noch nichts geladen.</div></div></div>
      <div style="margin-top:10px" class="muted">Oder exakte Namen eingeben (Komma oder neue Zeile):</div>
      <textarea id="names" placeholder="drive-01"></textarea>
      <div class="row" id="onlydaybox" style="display:none">
        <label><input type="checkbox" id="onlyday" checked> nur Daten dieses Messtags</label>
      </div>
      <div class="muted" id="dayhint" style="display:none">Ohne Auswahl wird der ganze Messtag ausgewertet.</div>
    </section>
    <section class="card">
      <h2>3 · Optionen</h2>
      <div class="row">Gerät <select id="device"><option value="">alle</option></select></div>
      <div class="row"><label><input type="checkbox" id="moving"> nur während der Fahrt (≥ 3,6 km/h)</label></div>
      <div class="row"><label><input type="checkbox" id="map" checked> Karte</label></div>
      <div class="row" title="Festes Raster auf der Karte (UTM 32N): Messwerte je Zelle zusammenfassen und Messreihen am selben Ort vergleichen (0 = aus)">
        Rasterzellen <input type="number" id="seglen" min="0" step="50" value="500" style="width:80px"> m</div>
      <div class="row">Referenz <select id="segref" style="flex:1"><option value="">automatisch (längste Strecke)</option></select></div>
      <div class="row"><button class="primary" id="go">Auswerten</button></div>
      <div class="status" id="status"></div>
    </section>
    <section class="card">
      <h2>Frühere Berichte</h2>
      <div class="hist" id="hist"><span class="muted">–</span></div>
    </section>
  </aside>
  <div class="right">
    <div class="toolbar"><span class="title" id="rtitle">Kein Bericht geöffnet</span>
      <a class="btn" id="open" target="_blank" style="display:none">Im neuen Tab öffnen</a>
      <span id="exports"></span></div>
    <div class="empty" id="empty">Messreihen auswählen oder einen Messtag wählen und auf „Auswerten“ klicken.<br>
      Der Bericht erscheint hier und wird zusätzlich im Ordner reports gespeichert.</div>
    <iframe id="frame" style="display:none"></iframe>
  </div>
</main>
<script>
const TOKEN = "__TOKEN__";
const LANG = "__LANG__";
try {   // gespeicherte Sprache übernehmen (nur wenn die Adresse keine vorgibt)
  const want = localStorage.getItem("omnt_lang") ||
               ((navigator.language || "").toLowerCase().startsWith("de") ? "de" : "en");
  if (want && want !== LANG && !location.search.includes("lang=")) location.replace("/?lang=" + want);
} catch (e) {}
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
let MODE = "range", RUNS = [], SEL = new Set(), BUSY = false, LOADSEQ = 0;

async function api(path, body = {}) {
  const r = await fetch(path, {method: "POST", headers: {"Content-Type": "application/json", "X-Token": TOKEN},
                               body: JSON.stringify(Object.assign({lang: LANG}, body))});
  if (!r.ok) throw new Error("HTTP " + r.status);
  return r.json();
}
function status(html, cls = "") { $("status").innerHTML = html ? `<span class="${cls}">${html}</span>` : ""; }

async function info() {
  const i = await api("/api/info");
  $("src").textContent = i.source || "keine Datenquelle"; $("src").title = i.source;
  $("day").value = $("day").value || i.today;
  if (i.seg_m !== undefined && !$("seglen").dataset.set) { $("seglen").value = i.seg_m; $("seglen").dataset.set = 1; }
  if (i.mode === "logs") { document.querySelector("input[value=logs]").checked = true; $("logpath").value = i.logs; }
  $("setup").innerHTML = i.error ? `<div class="setup"><b>Datenquelle fehlt.</b><br>${esc(i.error)}<br><br>
     Alternativ oben unter „Quelle“ einen Ordner mit Logdateien angeben.</div><br>` : "";
  return i;
}

function setMode(m) {
  MODE = m;
  $("m-range").classList.toggle("on", m === "range"); $("m-day").classList.toggle("on", m === "day");
  $("rangebox").style.display = m === "range" ? "" : "none"; $("daybox").style.display = m === "day" ? "" : "none";
  $("onlydaybox").style.display = m === "day" ? "" : "none"; $("dayhint").style.display = m === "day" ? "" : "none";
  $("winday").style.display = m === "day" ? "" : "none"; $("winrange").style.display = m === "range" ? "" : "none";
}
function windowParams() {
  // Messtag: Uhrzeiten an diesem Tag; Zeitraum: Datum + Uhrzeit
  if (MODE === "day") {
    const d = $("day").value, a = $("tf-time").value, b = $("tt-time").value;
    return {t_from: a ? `${d}T${a}` : "", t_to: b ? `${d}T${b}` : ""};
  }
  return {t_from: $("tf-dt").value, t_to: $("tt-dt").value};
}

async function loadRuns() {
  if (BUSY) return;
  const seq = ++LOADSEQ;
  const body = Object.assign(MODE === "day" ? {day: $("day").value} : {days: +$("days").value || null}, windowParams());
  $("runs").innerHTML = `<div class="run"><div></div><div class="muted"><span class="spin"></span>lade Messreihen …</div></div>`;
  try {
    const r = await api("/api/runs", body);
    if (seq !== LOADSEQ) return;            // veraltete Antwort – neuere Anfrage läuft
    if (r.error) throw new Error(r.error);
    RUNS = r.runs; SEL = new Set([...SEL].filter(k => RUNS.some(x => x.run === k)));
    const devs = [...new Set(RUNS.map(x => x.device))].sort();
    const cur = $("device").value;
    $("device").innerHTML = `<option value="">alle</option>` + devs.map(d => `<option ${d === cur ? "selected" : ""}>${esc(d)}</option>`).join("");
    renderRuns();
  } catch (e) {
    if (seq !== LOADSEQ) return;
    $("runs").innerHTML = `<div class="run"><div></div><div class="err">${esc(e.message)}</div></div>`;
  }
}

function renderRuns() {
  const f = $("filter").value.trim().toLowerCase();
  const list = RUNS.filter(x => !f || x.run.toLowerCase().includes(f) || x.device.toLowerCase().includes(f));
  if (!list.length) {
    $("runs").innerHTML = `<div class="run"><div></div><div class="muted">${RUNS.length ? "Kein Treffer für den Filter." : "Keine Messreihen in diesem Zeitraum."}</div></div>`;
  } else {
    $("runs").innerHTML = list.map(x => `
      <div class="run ${SEL.has(x.run) ? "sel" : ""}" data-run="${esc(x.run)}">
        <input type="checkbox" ${SEL.has(x.run) ? "checked" : ""} tabindex="-1">
        <div><div class="name">${esc(x.run || "(ohne Namen)")}</div>
          <div class="meta">${esc(x.device)} · ${esc(x.start)} – ${esc(x.end)} · ${esc(x.duration)}</div>
          <div>${x.kinds.map(k => `<span class="chip">${esc(k)}</span>`).join("")}</div></div>
      </div>`).join("");
  }
  $("cnt").textContent = SEL.size ? `(${SEL.size} ausgewählt)` : "";
}

$("runs").addEventListener("click", e => {
  const row = e.target.closest(".run[data-run]"); if (!row) return;
  const k = row.dataset.run; SEL.has(k) ? SEL.delete(k) : SEL.add(k); renderRuns();
});
$("filter").addEventListener("input", renderRuns);
$("all").onclick = () => { const f = $("filter").value.trim().toLowerCase();
  RUNS.filter(x => !f || x.run.toLowerCase().includes(f)).forEach(x => SEL.add(x.run)); renderRuns(); };
$("none").onclick = () => { SEL.clear(); renderRuns(); };
$("m-range").onclick = () => { setMode("range"); loadRuns(); };
$("m-day").onclick = () => { setMode("day"); loadRuns(); };
$("load").onclick = loadRuns; $("load2").onclick = loadRuns;
$("days").onchange = loadRuns; $("day").onchange = loadRuns;
for (const id of ["tf-time", "tt-time", "tf-dt", "tt-dt"]) $(id).onchange = loadRuns;
$("winclear1").onclick = () => { $("tf-time").value = $("tt-time").value = ""; loadRuns(); };
$("winclear2").onclick = () => { $("tf-dt").value = $("tt-dt").value = ""; loadRuns(); };

const TIPS = {"PDF": "Bericht als PDF mit Karte (A4 quer)", "Excel": "Übersicht, Kennzahlen, Klassen, CDF, Ereignisse",
  "CSV": "Kennzahlen als CSV", "CDF-CSV": "Stützpunkte der Verteilungskurven für eigene Diagramme",
  "Raster-CSV": "Median, Quartile und n je Rasterzelle und Messreihe, darunter der Vergleich mit der Referenz",
  "Diagramme (ZIP)": "alle CDF- und Rasterdiagramme einzeln als SVG und PDF (für LaTeX)"};
function refOptions() {
  const typed = $("names").value.split(/[,\n]/).map(s => s.trim()).filter(Boolean);
  const cur = $("segref").value;
  const names = [...new Set([...SEL, ...typed])];
  $("segref").innerHTML = `<option value="">automatisch (längste Strecke)</option>` +
    names.map(n => `<option value="${esc(n)}"${n === cur ? " selected" : ""}>${esc(n)}</option>`).join("");
}
$("segref").addEventListener("mousedown", refOptions); $("segref").addEventListener("focus", refOptions);
let FILES = {};
function show(title, url, files) {
  $("exports").innerHTML = (files || []).map(f => `<a class="btn" href="${esc(f.url)}" ${f.label === "PDF" ? 'target="_blank"' : ""}
    title="${esc(TIPS[f.label] || "")}">${esc(f.label)}</a>`).join(" ");
  $("rtitle").textContent = title; $("empty").style.display = "none";
  $("frame").style.display = ""; $("frame").src = url + "?t=" + Date.now();
  $("open").href = url; $("open").style.display = "";
}

$("go").onclick = async () => {
  if (BUSY) return;
  const typed = $("names").value.split(/[,\n]/).map(s => s.trim()).filter(Boolean);
  const runs = [...new Set([...SEL, ...typed])];
  let day = null;
  if (MODE === "day" && (!runs.length || $("onlyday").checked)) day = $("day").value;
  const win = windowParams();
  if (MODE === "day" && !day && (win.t_from || win.t_to)) day = $("day").value;   // Uhrzeiten gehören zum Messtag
  if (!day && !runs.length && !win.t_from && !win.t_to) {
    status("Bitte Messreihen auswählen, Namen eingeben, einen Messtag oder ein Zeitfenster wählen.", "err"); return; }
  BUSY = true; $("go").disabled = true;
  status(`<span class="spin"></span>werte aus … (große Messreihen dauern etwas)`);
  try {
    const r = await api("/api/report", Object.assign({day, runs, device: $("device").value, moving_only: $("moving").checked,
                                                       map: $("map").checked, seg_m: $("seglen").value || 0,
                                                       seg_ref: $("segref").value}, win));
    if (r.error) { const err = new Error(r.error); err.sugg = r.suggestions || {}; throw err; }
    show(r.title, r.html_url, r.files);
    let msg = `<span class="ok">Fertig: ${r.summary.length} Messreihe(n).</span>`;
    for (const [m, span] of Object.entries(r.outside || {}))
      msg += `<br><span class="err">${esc(m)}: keine Daten im Zeitfenster (läuft ${esc(span)}).</span>`;
    if (r.missing.length) {
      msg += `<br><span class="err">Nicht gefunden: ${r.missing.map(esc).join(", ")}</span>`;
      for (const [m, c] of Object.entries(r.suggestions)) if (c.length)
        msg += `<div class="sugg muted">Meintest du: ${c.map(x => `<button class="link" data-s="${esc(x)}" data-m="${esc(m)}">${esc(x)}</button>`).join("")}</div>`;
    }
    status(msg); loadHist();
  } catch (e) {
    let msg = `<span class="err">${esc(e.message.replace(/ Meintest du.*$/, ""))}</span>`;
    for (const [m, c] of Object.entries(e.sugg || {})) if (c.length)
      msg += `<div class="sugg muted">Statt ${esc(m)} meintest du: ${c.map(x => `<button class="link" data-s="${esc(x)}" data-m="${esc(m)}">${esc(x)}</button>`).join("")}</div>`;
    status(msg);
  } finally { BUSY = false; $("go").disabled = false; }
};
$("status").addEventListener("click", e => {
  const b = e.target.closest("button[data-s]"); if (!b) return;
  $("names").value = $("names").value.split(/[,\n]/).map(s => s.trim()).filter(s => s && s !== b.dataset.m)
                       .concat([b.dataset.s]).join("\n");
  status("Name übernommen – jetzt erneut auswerten.", "ok");
});

async function loadHist() {
  try {
    const r = await api("/api/reports");
    $("hist").innerHTML = r.reports.length ? r.reports.map(x =>
      { FILES[x.url] = x.files; return `<a href="#" data-u="${esc(x.url)}" data-n="${esc(x.name)}">${esc(x.name)} <span class="t">${esc(x.time)}</span></a>`; }).join("")
      : `<span class="muted">noch keine</span>`;
  } catch (e) {}
}
$("hist").addEventListener("click", e => {
  const a = e.target.closest("a[data-u]"); if (!a) return; e.preventDefault(); show(a.dataset.n, a.dataset.u, FILES[a.dataset.u]);
});

$("srcbtn").onclick = () => $("srcbox").classList.toggle("open");
$("lang").value = LANG;
$("lang").onchange = () => {
  try { localStorage.setItem("omnt_lang", $("lang").value); } catch (e) {}
  location.href = "/?lang=" + $("lang").value;
};
$("srcapply").onclick = async () => {
  const mode = document.querySelector("input[name=mode]:checked").value;
  const i = await api("/api/source", {mode, path: $("logpath").value.trim()});
  await info(); if (!i.error) { $("srcbox").classList.remove("open"); RUNS = []; SEL.clear(); loadRuns(); }
};
$("quit").onclick = async () => {
  try { await api("/api/quit"); } catch (e) {}
  document.body.innerHTML = `<div class="empty" style="height:100%">OMNT Report ist beendet. Du kannst dieses Fenster schließen.</div>`;
};

setMode("range");
info().then(i => { if (!i.error) loadRuns(); });
loadHist();
</script>
</body></html>
"""
