"""
OMNT Report – Exporte ohne Zusatzpakete:

* PDF-Bericht (A4 quer) mit Karte aus OpenStreetMap-Kacheln (zwischengespeichert)
* Diagramme als einzelne SVG- und PDF-Dateien (für LaTeX: \\includegraphics{…pdf}) plus ZIP
* Excel-Datei (.xlsx) mit den Blättern Übersicht, Kennzahlen, Klassen, CDF und Ereignisse

Der PDF-Writer nutzt die Standardschrift Helvetica (nicht eingebettet, Zeichensatz cp1252).
"""
from __future__ import annotations

import math
import os
import re
import struct
import time
import urllib.request
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import i18n
import omnt_report as core

# ============================================================================ Schrift

HELV = [278,278,355,556,556,889,667,191,333,333,389,584,278,333,278,278,556,556,556,556,556,556,556,556,556,556,278,278,584,584,584,556,1015,667,667,722,722,667,611,778,722,278,500,667,556,833,722,778,667,778,722,667,611,722,667,944,667,667,611,278,278,278,469,556,333,556,556,500,556,556,278,556,556,222,222,500,222,833,556,556,556,556,333,500,278,556,500,722,500,500,500,334,260,334,584,761,556,0,222,556,333,1000,556,556,333,1000,667,333,1000,0,611,0,0,222,222,333,333,350,556,1000,333,1000,500,333,944,0,500,667,278,333,556,556,556,556,260,556,333,737,370,556,584,333,737,333,400,584,333,333,333,556,537,278,333,333,365,556,834,834,834,611,667,667,667,667,667,667,1000,722,667,667,667,667,278,278,278,278,722,722,778,778,778,778,778,584,778,722,722,722,722,667,667,611,556,556,556,556,556,556,889,500,556,556,556,556,278,278,278,278,556,556,556,556,556,556,556,584,611,556,556,556,556,500,556,500]  # cp1252 32..255
HELVB = [278,333,474,556,556,889,722,238,333,333,389,584,278,333,278,278,556,556,556,556,556,556,556,556,556,556,333,333,584,584,584,611,975,722,722,722,722,667,611,778,722,278,556,722,611,833,722,778,667,778,722,667,611,722,667,944,667,667,611,333,278,333,584,556,333,556,611,556,611,556,333,611,611,278,278,556,278,889,611,611,611,611,389,556,333,611,556,778,556,556,500,389,280,389,584,761,556,0,278,556,500,1000,556,556,333,1000,667,333,1000,0,611,0,0,278,278,500,500,350,556,1000,333,1000,556,333,944,0,500,667,278,333,556,556,556,556,280,556,333,737,370,556,584,333,737,333,400,584,333,333,333,611,556,278,333,333,365,556,834,834,834,611,722,722,722,722,722,722,1000,722,667,667,667,667,278,278,278,278,722,722,778,778,778,778,778,584,778,722,722,722,722,667,667,611,556,556,556,556,556,556,889,556,556,556,556,556,278,278,278,278,611,611,611,611,611,611,611,584,611,611,611,611,611,556,611,556]  # cp1252 32..255

_REPL = {"Δ": "Delta ", "≤": "<=", "≥": ">=", "≠": "!=", "↓": "Download", "↑": "Upload", "σ": "s", "ρ": "rho", "→": "->", "≈": "~",
         "−": "-", "∓": "-/+", "₍": "", "₎": "", "‑": "-", " ": " ", " ": " "}


def pdf_text(s: str) -> str:
    """Text auf cp1252 bringen (Helvetica-Zeichensatz); unbekannte Zeichen ersetzen."""
    s = i18n.tr(str(s))
    for a, b in _REPL.items():
        s = s.replace(a, b)
    return s.encode("cp1252", errors="replace").decode("cp1252")


def text_width(s: str, size: float, bold: bool = False) -> float:
    tab = HELVB if bold else HELV
    w = 0
    for b in pdf_text(s).encode("cp1252", errors="replace"):
        w += tab[b - 32] if 32 <= b <= 255 and tab[b - 32] else 556
    return w * size / 1000.0


def wrap(s: str, width: float, size: float, bold: bool = False) -> list[str]:
    words, lines, cur = pdf_text(s).split(" "), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if text_width(t, size, bold) <= width or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    out = []
    for ln in lines:          # sehr lange Wörter hart umbrechen
        while text_width(ln, size, bold) > width and len(ln) > 1:
            k = len(ln)
            while k > 1 and text_width(ln[:k], size, bold) > width:
                k -= 1
            out.append(ln[:k])
            ln = ln[k:]
        out.append(ln)
    return out


def hex_rgb(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _pdf_str(s: str) -> bytes:
    b = pdf_text(s).encode("cp1252", errors="replace")
    return b"(" + b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") + b")"


# ============================================================================ PDF

class Page:
    """Zeichenfläche einer PDF-Seite. Koordinaten in pt, Ursprung oben links."""

    def __init__(self, doc: "PDF", w: float, h: float):
        self.doc, self.w, self.h = doc, w, h
        self.ops: list[bytes] = []
        self.images: dict[str, int] = {}

    def _y(self, y: float) -> float:
        return self.h - y

    def raw(self, s: str):
        self.ops.append(s.encode("latin-1") + b"\n")

    def color(self, rgb, stroke=False):
        r, g, b = hex_rgb(rgb) if isinstance(rgb, str) else rgb
        self.raw(f"{r:.3f} {g:.3f} {b:.3f} {'RG' if stroke else 'rg'}")

    def line(self, x1, y1, x2, y2, color="#000000", width=0.5, dash: str = ""):
        self.raw("q")
        self.color(color, True)
        self.raw(f"{width:.2f} w [{dash}] 0 d {x1:.2f} {self._y(y1):.2f} m {x2:.2f} {self._y(y2):.2f} l S Q")

    def polyline(self, pts, color="#000000", width=1.0, dash: str = ""):
        if len(pts) < 2:
            return
        self.raw("q")
        self.color(color, True)
        path = " ".join((f"{x:.2f} {self._y(y):.2f} " + ("m" if i == 0 else "l")) for i, (x, y) in enumerate(pts))
        self.raw(f"{width:.2f} w 1 j [{dash}] 0 d {path} S Q")

    def rect(self, x, y, w, h, fill=None, stroke=None, width=0.5):
        self.raw("q")
        if fill:
            self.color(fill)
        if stroke:
            self.color(stroke, True)
            self.raw(f"{width:.2f} w")
        op = "B" if fill and stroke else ("f" if fill else "S")
        self.raw(f"{x:.2f} {self._y(y + h):.2f} {w:.2f} {h:.2f} re {op} Q")

    def circle(self, cx, cy, r, fill=None, stroke=None, width=0.8):
        k = 0.5523 * r
        y = self._y(cy)
        p = (f"{cx + r:.2f} {y:.2f} m {cx + r:.2f} {y + k:.2f} {cx + k:.2f} {y + r:.2f} {cx:.2f} {y + r:.2f} c "
             f"{cx - k:.2f} {y + r:.2f} {cx - r:.2f} {y + k:.2f} {cx - r:.2f} {y:.2f} c "
             f"{cx - r:.2f} {y - k:.2f} {cx - k:.2f} {y - r:.2f} {cx:.2f} {y - r:.2f} c "
             f"{cx + k:.2f} {y - r:.2f} {cx + r:.2f} {y - k:.2f} {cx + r:.2f} {y:.2f} c")
        self.raw("q")
        if fill:
            self.color(fill)
        if stroke:
            self.color(stroke, True)
            self.raw(f"{width:.2f} w")
        self.raw(p + (" B" if fill and stroke else " f" if fill else " S") + " Q")

    def text(self, x, y, s, size=9, bold=False, color="#111827", align="left"):
        """y = Grundlinie."""
        s = pdf_text(s)
        if align != "left":
            w = text_width(s, size, bold)
            x -= w if align == "right" else w / 2
        self.raw("q BT")
        self.color(color)
        self.ops.append(f"/{'F2' if bold else 'F1'} {size:.2f} Tf {x:.2f} {self._y(y):.2f} Td ".encode() + _pdf_str(s) + b" Tj ET Q\n")

    def text_rot(self, x, y, s, size=9, color="#374151"):
        """um 90° gegen den Uhrzeigersinn gedreht, zentriert um (x, y)."""
        s = pdf_text(s)
        w = text_width(s, size)
        self.raw("q BT")
        self.color(color)
        self.ops.append(f"/F1 {size:.2f} Tf 0 1 -1 0 {x:.2f} {self._y(y) - w / 2:.2f} Tm ".encode() + _pdf_str(s) + b" Tj ET Q\n")

    def clip_begin(self, x, y, w, h):
        self.raw(f"q {x:.2f} {self._y(y + h):.2f} {w:.2f} {h:.2f} re W n")

    def clip_end(self):
        self.raw("Q")

    def image(self, img_id: int, x, y, w, h):
        name = f"Im{img_id}"
        self.images[name] = img_id
        self.raw(f"q {w:.3f} 0 0 {h:.3f} {x:.3f} {self._y(y + h):.3f} cm /{name} Do Q")


class PDF:
    def __init__(self, title: str = ""):
        self.title = title
        self.pages: list[Page] = []
        self.img_objs: list[bytes] = []          # fertige Bild-Objekte (ohne Nummer)

    def add_page(self, w=842.0, h=595.0) -> Page:
        p = Page(self, w, h)
        self.pages.append(p)
        return p

    def add_image(self, dict_entries: str, data: bytes) -> int:
        self.img_objs.append(b"<< /Type /XObject /Subtype /Image " + dict_entries.encode("latin-1")
                             + f" /Length {len(data)} >>\nstream\n".encode() + data + b"\nendstream")
        return len(self.img_objs) - 1

    def save(self, path: Path):
        objs: list[bytes] = []

        def add(b: bytes) -> int:
            objs.append(b)
            return len(objs)

        catalog = add(b"")
        pages_id = add(b"")
        f1 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        f2 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        gs1 = add(b"<< /Type /ExtGState /ca 0.6 /CA 1 >>")       # halbtransparente Füllung (Rasterzellen auf Karte)
        img_ids = [add(b) for b in self.img_objs]
        kids = []
        for p in self.pages:
            data = zlib.compress(b"".join(p.ops), 6)
            cid = add(f"<< /Length {len(data)} /Filter /FlateDecode >>\nstream\n".encode() + data + b"\nendstream")
            xo = " ".join(f"/{n} {img_ids[i]} 0 R" for n, i in p.images.items())
            res = (f"<< /Font << /F1 {f1} 0 R /F2 {f2} 0 R >> /ExtGState << /GS1 {gs1} 0 R >>"
                   + (f" /XObject << {xo} >>" if xo else "") + " >>")
            kids.append(add(f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {p.w:.2f} {p.h:.2f}] "
                            f"/Resources {res} /Contents {cid} 0 R >>".encode()))
        objs[pages_id - 1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode()
        objs[catalog - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode()
        info = add(b"<< /Title " + _pdf_str(self.title) + b" /Producer (OMNT Report " + core.VERSION.encode()
                   + b") /CreationDate (D:" + datetime.now().strftime("%Y%m%d%H%M%S").encode() + b") >>")
        out = bytearray(b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n")
        offs = []
        for i, b in enumerate(objs, 1):
            offs.append(len(out))
            out += f"{i} 0 obj\n".encode() + b + b"\nendobj\n"
        xref = len(out)
        out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
        out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
        out += f"trailer\n<< /Size {len(objs) + 1} /Root {catalog} 0 R /Info {info} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
        Path(path).write_bytes(bytes(out))


# ============================================================================ PNG-Kacheln → PDF-Bilder

def _png_chunks(data: bytes):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("kein PNG")
    i = 8
    while i < len(data):
        n = struct.unpack(">I", data[i:i + 4])[0]
        yield data[i + 4:i + 8], data[i + 8:i + 8 + n]
        i += 12 + n


def _unfilter(raw: bytes, w: int, h: int, bpp: int) -> bytearray:
    stride = w * bpp
    out = bytearray(h * stride)
    prev = bytearray(stride)
    pos = 0
    for row in range(h):
        ft = raw[pos]
        line = bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        if ft == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif ft == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif ft == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 255
        elif ft == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        out[row * stride:(row + 1) * stride] = line
        prev = line
    return out


def png_to_pdf_image(doc: PDF, data: bytes) -> int:
    """PNG (nicht interlaced) als PDF-Bild. RGB/Grau/Palette direkt (PNG-Prädiktor), Alpha wird auf Weiß gerechnet."""
    ihdr, plte, idat = None, b"", []
    for typ, body in _png_chunks(data):
        if typ == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", body)
        elif typ == b"PLTE":
            plte = body
        elif typ == b"IDAT":
            idat.append(body)
    w, h, bd, ct, _, _, il = ihdr
    stream = b"".join(idat)
    if il:
        raise ValueError("interlaced PNG nicht unterstützt")
    if ct in (0, 2, 3) and (ct != 2 or bd in (8, 16)):
        colors = 3 if ct == 2 else 1
        cs = "/DeviceRGB" if ct == 2 else "/DeviceGray" if ct == 0 else \
            f"[/Indexed /DeviceRGB {len(plte) // 3 - 1} <{plte.hex()}>]"
        return doc.add_image(f"/Width {w} /Height {h} /ColorSpace {cs} /BitsPerComponent {bd} /Filter /FlateDecode "
                             f"/DecodeParms << /Predictor 15 /Colors {colors} /BitsPerComponent {bd} /Columns {w} >>", stream)
    if bd != 8 or ct not in (4, 6):
        raise ValueError(f"PNG-Typ {ct}/{bd} nicht unterstützt")
    bpp = 4 if ct == 6 else 2
    px = _unfilter(zlib.decompress(stream), w, h, bpp)
    rgb = bytearray()
    for i in range(0, len(px), bpp):
        a = px[i + bpp - 1]
        if ct == 6:
            rgb += bytes(((c * a + 255 * (255 - a)) // 255) for c in px[i:i + 3])
        else:
            g = (px[i] * a + 255 * (255 - a)) // 255
            rgb += bytes((g, g, g))
    return doc.add_image(f"/Width {w} /Height {h} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode",
                         zlib.compress(bytes(rgb), 6))


# ============================================================================ Kartenkacheln

TILE_URL = os.environ.get("OMNT_REPORT_TILE_URL", "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
TILE_CACHE = Path(os.environ.get("OMNT_REPORT_TILE_CACHE", Path.home() / ".cache" / "omnt-report" / "tiles"))
TILE_MAX_AGE = 30 * 86400
_tile_failed = False


def get_tile(z: int, x: int, y: int) -> bytes | None:
    """Kachel aus dem Cache oder von OpenStreetMap (höflich: eigener User-Agent, Cache 30 Tage)."""
    global _tile_failed
    f = TILE_CACHE / str(z) / str(x) / f"{y}.png"
    if f.is_file() and time.time() - f.stat().st_mtime < TILE_MAX_AGE:
        return f.read_bytes()
    if _tile_failed:
        return f.read_bytes() if f.is_file() else None
    try:
        req = urllib.request.Request(TILE_URL.format(z=z, x=x, y=y),
                                     headers={"User-Agent": f"OMNT-Report/{core.VERSION} (Auswertung von Mobilfunkmessungen)"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = r.read()
        if not data.startswith(b"\x89PNG"):
            raise ValueError("keine PNG-Kachel")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
        return data
    except Exception:
        _tile_failed = True        # offline: keine weiteren Versuche in diesem Lauf
        return f.read_bytes() if f.is_file() else None


def merc(lat: float, lon: float, z: int) -> tuple[float, float]:
    """Web-Mercator: Pixelkoordinaten (256er-Kacheln) bei Zoomstufe z."""
    n = 256 * 2 ** z
    lat = max(-85.0511, min(85.0511, lat))
    x = (lon + 180) / 360 * n
    y = (1 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def rsrp_color(v):
    if v is None:
        return "#9ca3af"
    return "#15803d" if v >= -80 else "#65a30d" if v >= -90 else "#f59e0b" if v >= -100 else "#dc2626"


def draw_map(pg: Page, x0: float, y0: float, w: float, h: float, res: dict, with_tiles: bool) -> str:
    """Strecke nach RSRP eingefärbt, Netzwechsel/Abbrüche als Ringe. Gibt Hinweistext zurück."""
    pts = res.get("map") or []
    pg.rect(x0, y0, w, h, fill="#f3f4f6")
    if not pts:
        pg.text(x0 + w / 2, y0 + h / 2, "keine GPS-Daten", 9, color="#6b7280", align="center")
        return ""
    lats, lons = [p[0] for p in pts], [p[1] for p in pts]
    scale = 0.5                                   # pt je Kachelpixel → ~144 dpi
    z = 17
    while z > 1:
        ax, ay = merc(max(lats), min(lons), z)
        bx, by = merc(min(lats), max(lons), z)
        if (bx - ax) * scale <= w * 0.9 and (by - ay) * scale <= h * 0.9:
            break
        z -= 1
    ax, ay = merc(max(lats), min(lons), z)
    bx, by = merc(min(lats), max(lons), z)
    cx, cy = (ax + bx) / 2, (ay + by) / 2
    left, top = cx - w / 2 / scale, cy - h / 2 / scale
    P = lambda la, lo: (x0 + (merc(la, lo, z)[0] - left) * scale, y0 + (merc(la, lo, z)[1] - top) * scale)
    note = ""
    pg.clip_begin(x0, y0, w, h)
    if with_tiles:
        tx0, ty0 = int(left // 256), int(top // 256)
        tx1, ty1 = int((left + w / scale) // 256), int((top + h / scale) // 256)
        loaded = missing = 0
        for tx in range(tx0, tx1 + 1):
            for ty in range(ty0, ty1 + 1):
                if not (0 <= ty < 2 ** z):
                    continue
                data = get_tile(z, tx % 2 ** z, ty)
                if not data:
                    missing += 1
                    continue
                try:
                    img = png_to_pdf_image(pg.doc, data)
                except Exception:
                    missing += 1
                    continue
                pg.image(img, x0 + (tx * 256 - left) * scale, y0 + (ty * 256 - top) * scale, 256 * scale, 256 * scale)
                loaded += 1
        if not loaded:
            note = "Karte ohne Hintergrund (keine Kartenkacheln geladen – offline?)."
        if missing and loaded:
            note = f"{missing} Kartenkachel(n) fehlen."
    step = max(1, len(pts) // 3000)
    for la, lo, lte, nr, _t in pts[::step]:
        x, y = P(la, lo)
        pg.circle(x, y, 1.7, fill=rsrp_color(nr if nr is not None else lte))
    for e in res.get("events", []):
        if e.get("lat") is not None:
            x, y = P(e["lat"], e["lon"])
            pg.circle(x, y, 4.5, stroke="#111827", width=1.4)
    pg.clip_end()
    pg.rect(x0, y0, w, h, stroke="#d1d5db", width=0.6)
    if with_tiles and not note.startswith("Karte ohne"):
        att = "© OpenStreetMap-Mitwirkende"
        tw = text_width(att, 6)
        pg.rect(x0 + w - tw - 6, y0 + h - 10, tw + 6, 10, fill="#ffffff")
        pg.text(x0 + w - 3, y0 + h - 3, att, 6, color="#374151", align="right")
    # Legende
    lx, ly = x0, y0 + h + 10
    for lbl, col in (("≥ −80", "#15803d"), ("−80…−90", "#65a30d"), ("−90…−100", "#f59e0b"), ("< −100 dBm", "#dc2626"),
                     ("kein Wert", "#9ca3af")):
        pg.circle(lx + 3, ly - 3, 3, fill=col)
        pg.text(lx + 9, ly, lbl, 7, color="#374151")
        lx += 14 + text_width(lbl, 7)
    pg.circle(lx + 5, ly - 3, 4, stroke="#111827", width=1.2)
    pg.text(lx + 12, ly, "Netzwechsel / Abbruch", 7, color="#374151")
    return note


# ============================================================================ CDF-Diagramm (PDF)

def draw_cdf(pg: Page, x0: float, y0: float, w: float, series, title: str, unit: str, plot_h: float = 170) -> float:
    """CDF wie im HTML-Bericht; gibt die belegte Höhe zurück."""
    series = [(l, d) for l, d in series if d and d.get("cdf")]
    if not series:
        return 0
    lo = min(d["cdf"][1] for _, d in series)
    hi = max(d["cdf"][-2] for _, d in series)
    if hi <= lo:
        lo, hi = lo - 1, hi + 1
    ml, mt = 36, 16
    pw, ph = w - ml - 6, plot_h
    X = lambda v: x0 + ml + pw * (min(max(v, lo), hi) - lo) / (hi - lo)
    Y = lambda p: y0 + mt + ph * (1 - p)
    pg.text(x0 + ml, y0 + 10, title, 9, bold=True)
    for t in core.nice_ticks(lo, hi):
        if lo <= t <= hi:
            pg.line(X(t), y0 + mt, X(t), y0 + mt + ph, "#eef0f3", 0.5)
            pg.text(X(t), y0 + mt + ph + 9, core.fmt_num(t), 7, color="#6b7280", align="center")
    for p in (0, 0.25, 0.5, 0.75, 1):
        pg.line(x0 + ml, Y(p), x0 + ml + pw, Y(p), "#c7cdd6" if p == 0.5 else "#eef0f3", 0.5, "3 2" if p == 0.5 else "")
        pg.text(x0 + ml - 4, Y(p) + 2.5, f"{p:.2f}", 7, color="#6b7280", align="right")
    pg.rect(x0 + ml, y0 + mt, pw, ph, stroke="#d1d5db", width=0.5)
    pg.text(x0 + ml + pw / 2, y0 + mt + ph + 19, unit, 7.5, color="#374151", align="center")
    pg.text_rot(x0 + 8, y0 + mt + ph / 2, "P(X <= x)", 7.5)
    ly = y0 + mt + ph + 30
    for i, (lbl, d) in enumerate(series):
        col = core.PALETTE[i % len(core.PALETTE)]
        dash = core.DASHES[(i // len(core.PALETTE)) % len(core.DASHES)]
        pg.polyline([(X(v), Y(p / 100)) for v, p in zip(d["cdf"], core.CDF_STEPS)], col, 1.3, dash)
        ci = d.get("ci_median")
        txt = (f"{lbl} – Median {core.fmt_num(d['median'])}"
               + (f", 95-%-KI {core.fmt_num(ci[0])} … {core.fmt_num(ci[1])}" if ci else "") + f", n = {d['n']}")
        lines = wrap(txt, w - ml - 24, 7)
        pg.line(x0 + ml, ly - 2.5, x0 + ml + 16, ly - 2.5, col, 1.6, dash)
        for k, ln in enumerate(lines):
            pg.text(x0 + ml + 20, ly + 9 * k, ln, 7, color="#374151")
        ly += 9 * len(lines) + 2
    return ly - y0 + 4


def draw_profile(pg: Page, x0: float, y0: float, w: float, seg: dict, m: str, plot_h: float = 150) -> float:
    """Wert je Rasterzelle (in Reihenfolge der Durchfahrt der Referenz); gibt die belegte Höhe zurück."""
    import segments
    series = segments.profile_series(seg, m)
    if not series:
        return 0
    name, unit, _ = segments.META[m]
    vals = [p[1] for _, pts in series for p in pts if p]
    lo, hi = min(vals), max(vals)
    if hi - lo < 1e-9:
        lo, hi = lo - 1, hi + 1
    pad = (hi - lo) * 0.08
    lo, hi = (lo - pad, hi + pad) if m != "nr_share" else (0, 100)
    L0, L1 = 0.5, seg["n_seg"] + 0.5
    ml, mt = 36, 16
    pw, ph = w - ml - 6, plot_h
    X = lambda x: x0 + ml + pw * (x - L0) / (L1 - L0)
    Y = lambda v: y0 + mt + ph * (1 - (v - lo) / (hi - lo))
    pg.text(x0 + ml, y0 + 10, f"{name} – {'Anteil' if m == 'nr_share' else 'Median'} je Rasterzelle ({seg['seg_m']:g} m)", 9, bold=True)
    for t in core.nice_ticks(lo, hi, 5):
        if lo <= t <= hi:
            pg.line(x0 + ml, Y(t), x0 + ml + pw, Y(t), "#eef0f3", 0.5)
            pg.text(x0 + ml - 4, Y(t) + 2.5, core.fmt_num(t), 7, color="#6b7280", align="right")
    for t in core.nice_ticks(1, seg["n_seg"], 10):
        if 1 <= t <= seg["n_seg"] and t == int(t):
            pg.line(X(t), y0 + mt, X(t), y0 + mt + ph, "#eef0f3", 0.5)
            pg.text(X(t), y0 + mt + ph + 9, str(int(t)), 7, color="#6b7280", align="center")
    pg.rect(x0 + ml, y0 + mt, pw, ph, stroke="#d1d5db", width=0.5)
    pg.text(x0 + ml + pw / 2, y0 + mt + ph + 19, "Rasterzelle Nr. (Reihenfolge der Durchfahrt der Referenz)", 7.5,
            color="#374151", align="center")
    pg.text_rot(x0 + 8, y0 + mt + ph / 2, unit, 7.5)
    ly = y0 + mt + ph + 30
    for i, (lbl, pts) in enumerate(series):
        col = core.PALETTE[i % len(core.PALETTE)]
        cur = []
        for p in pts + [None]:
            if p is None:
                if len(cur) > 1:
                    pg.polyline([(X(a), Y(v)) for a, v in cur], col, 1.2)
                for a, v in cur:
                    pg.circle(X(a), Y(v), 1.6, fill=col)
                cur = []
            else:
                cur.append(p)
        pg.line(x0 + ml, ly - 2.5, x0 + ml + 16, ly - 2.5, col, 1.6)
        pg.text(x0 + ml + 20, ly, f"{lbl} – {sum(1 for p in pts if p)} von {seg['n_seg']} Zellen mit n >= {seg['min_n']}",
                7, color="#374151")
        ly += 11
    return ly - y0 + 4


def profile_height(seg: dict, m: str, plot_h: float = 150) -> float:
    import segments
    return 16 + plot_h + 30 + 11 * len(segments.profile_series(seg, m)) + 4


def cdf_height(w: float, series, plot_h: float = 170) -> float:
    n = 0
    for lbl, d in series:
        if d and d.get("cdf"):
            n += len(wrap(f"{lbl} – Median 000, 95-%-KI 000 … 000, n = 00000", w - 36 - 24, 7)) * 9 + 2
    return 16 + plot_h + 30 + n + 4


# ============================================================================ Einzeldiagramme (SVG + PDF + ZIP)

def slug(s: str) -> str:
    s = s.lower().translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}))
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:60] or "diagramm"


def all_charts(results: dict) -> list[tuple[str, str, str, list]]:
    """(Dateiname, Titel, Einheit, Reihen) für Vergleich und je Messreihe."""
    charts = []
    if len(results) > 1:
        for t, u, ser in core.compare_panels(results):
            charts.append((f"vergleich_{slug(t)}", f"Vergleich: {t}", u, ser))
    for (run, dev), res in results.items():
        for t, u, ser in core.cdf_panels(res):
            charts.append((f"{slug(run or 'ohne-namen')}_{slug(dev or 'geraet')}_{slug(t)}", f"{t} – {run or '(ohne Namen)'}", u, ser))
    return charts


def write_charts(folder: Path, zip_path: Path, results: dict, seg: dict | None = None) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    for old in list(folder.glob("abschnitte_*")) + list(folder.glob("raster_*")):   # Reste früherer Läufe
        old.unlink()
    files = []
    if seg:
        import segments
        for m in seg["metrics"]:
            svg = i18n.tr(segments.svg_profile(seg, m))
            if not svg:
                continue
            name = f"raster_{slug(segments.META[m][0])}"
            f = folder / f"{name}.svg"
            f.write_text('<?xml version="1.0" encoding="UTF-8"?>\n' + svg.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1),
                         encoding="utf-8")
            files.append(f)
            w = 700.0
            doc = PDF(segments.META[m][0])
            pg = doc.add_page(w, profile_height(seg, m) + 4)
            draw_profile(pg, 0, 2, w, seg, m)
            f = folder / f"{name}.pdf"
            doc.save(f)
            files.append(f)
    for name, title, unit, ser in all_charts(results):
        svg = i18n.tr(core.svg_cdf(ser, title, unit))
        if not svg:
            continue
        f = folder / f"{name}.svg"
        f.write_text('<?xml version="1.0" encoding="UTF-8"?>\n' + svg.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1),
                     encoding="utf-8")
        files.append(f)
        w = 400.0
        h = cdf_height(w, ser) + 4
        doc = PDF(title)
        pg = doc.add_page(w, h)
        draw_cdf(pg, 0, 2, w, ser, title, unit)
        f = folder / f"{name}.pdf"
        doc.save(f)
        files.append(f)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            zf.write(f, f"{folder.name}/{f.name}")
    return files


# ============================================================================ PDF-Bericht

class Flow:
    """Einfacher Seitenfluss: A4 quer, Ränder 32 pt, Kopf- und Fußzeile."""

    def __init__(self, doc: PDF, title: str):
        self.doc, self.title = doc, title
        self.W, self.H, self.M = 842.0, 595.0, 32.0
        self.pg = None
        self.y = 0.0
        self.new_page()

    def new_page(self):
        self.pg = self.doc.add_page(self.W, self.H)
        n = len(self.doc.pages)
        self.pg.text(self.M, 20, f"OMNT-Auswertung · {self.title}", 7, color="#9ca3af")
        self.pg.text(self.W - self.M, self.H - 14, f"Seite {n}", 7, color="#9ca3af", align="right")
        self.pg.text(self.M, self.H - 14, f"OMNT Report {core.VERSION} · erstellt {datetime.now(core.TZ):%d.%m.%Y %H:%M}",
                     7, color="#9ca3af")
        self.y = self.M + 4

    @property
    def width(self):
        return self.W - 2 * self.M

    def need(self, h: float):
        if self.y + h > self.H - self.M:
            self.new_page()

    def h1(self, s):
        for ln in wrap(s, self.width, 16, True):
            self.need(22)
            self.pg.text(self.M, self.y + 15, ln, 16, bold=True)
            self.y += 21

    def h2(self, s, sub=""):
        self.need(60)
        self.y += 8
        self.pg.text(self.M, self.y + 13, s, 13, bold=True, color="#1e3a8a")
        if sub:
            self.pg.text(self.M + text_width(s, 13, True) + 8, self.y + 13, sub, 10, color="#6b7280")
        self.pg.line(self.M, self.y + 18, self.W - self.M, self.y + 18, "#1e3a8a", 1.2)
        self.y += 26

    def h3(self, s):
        self.need(40)
        self.y += 6
        self.pg.text(self.M, self.y + 10, s, 10.5, bold=True)
        self.y += 16

    def para(self, s, size=8, color="#4b5563", width=None):
        for ln in wrap(s, width or self.width, size):
            self.need(size + 3)
            self.pg.text(self.M, self.y + size, ln, size, color=color)
            self.y += size + 3
        self.y += 2

    def table(self, cols: list[tuple[str, float, str]], rows: list[list[str]], size=7.5, zebra=True):
        """cols: (Überschrift, Breite, 'l'/'r')."""
        rh = size + 6

        def header():
            x = self.M
            self.pg.rect(self.M, self.y, sum(c[1] for c in cols), rh, fill="#f3f4f6")
            for name, wdt, al in cols:
                self.pg.text(x + (wdt - 3 if al == "r" else 3), self.y + rh - 4, name, size, bold=True,
                             align="right" if al == "r" else "left")
                x += wdt
            self.y += rh

        self.need(rh * 2)
        header()
        for i, r in enumerate(rows):
            cells = [wrap(str(v), wdt - 6, size) if al == "l" else [pdf_text(str(v))] for v, (_, wdt, al) in zip(r, cols)]
            n = max(len(c) for c in cells)
            h = rh + (n - 1) * (size + 2)
            if self.y + h > self.H - self.M:
                self.new_page()
                header()
            x = self.M
            if zebra and i % 2:
                self.pg.rect(self.M, self.y, sum(c[1] for c in cols), h, fill="#fafafa")
            for c, (_, wdt, al) in zip(cells, cols):
                for k, ln in enumerate(c):
                    self.pg.text(x + (wdt - 3 if al == "r" else 3), self.y + rh - 4 + k * (size + 2), ln, size,
                                 align="right" if al == "r" else "left", color="#111827")
                x += wdt
            self.pg.line(self.M, self.y + h, self.M + sum(c[1] for c in cols), self.y + h, "#e5e7eb", 0.4)
            self.y += h
        self.y += 6

    def charts(self, panels, per_row=2):
        cw = (self.width - (per_row - 1) * 16) / per_row
        for i in range(0, len(panels), per_row):
            row = panels[i:i + per_row]
            h = max(cdf_height(cw, ser) for _, _, ser in row)
            self.need(h)
            for k, (t, u, ser) in enumerate(row):
                draw_cdf(self.pg, self.M + k * (cw + 16), self.y, cw, ser, t, u)
            self.y += h + 4


def stats_rows(items) -> list[list[str]]:
    rows = []
    for name, unit, d in items:
        if not d:
            continue
        ci = d.get("ci_median")
        rows.append([name + (f" [{unit}]" if unit else ""), str(d["n"]), core.fmt_num(d["median"]),
                     f"{core.fmt_num(ci[0])} … {core.fmt_num(ci[1])}" if ci else "–", core.fmt_num(d["mean"]),
                     core.fmt_num(d["p5"]), core.fmt_num(d["p25"]), core.fmt_num(d["p75"]), core.fmt_num(d["p95"]),
                     core.fmt_num(d["min"]), core.fmt_num(d["max"]), core.fmt_num(d["std"]),
                     f"{d['out_low']}/{d['out_high']} ({d['out_pct']:.1f} %)", f"{d['n_eff']:.0f}"])
    return rows


STATS_COLS = [("Metrik", 196, "l"), ("n", 34, "r"), ("Median", 44, "r"), ("95-%-KI Median", 78, "r"), ("Mittel", 42, "r"),
              ("P5", 38, "r"), ("P25", 38, "r"), ("P75", 38, "r"), ("P95", 38, "r"), ("Min", 38, "r"), ("Max", 38, "r"),
              ("Std", 36, "r"), ("Ausreißer unten/oben", 92, "r"), ("n_eff", 36, "r")]


def class_rows(classes: dict, bases: dict | None = None) -> list[list[str]]:
    rows = []
    for name, parts in classes.items():
        n, total = (bases or {}).get(name, (None, None))
        if not parts and total:
            rows.append([name, f"0 von {total} (0 %)", "keine Messwerte", "", "", ""])
        if parts:
            basis = f"{n} von {total} ({100 * n / total:.0f} %)" if total else ""
            rows.append([name, basis] + [f"{lbl}: {pct:.0f} %" for lbl, _, pct in parts] + [""] * (4 - len(parts)))
    return rows


def write_pdf(path: Path, title: str, source: str, results: dict, moving_only: bool, with_map: bool,
              seg: dict | None = None) -> None:
    doc = PDF(f"OMNT-Auswertung {title}")
    fl = Flow(doc, title)
    fl.h1(f"OMNT-Auswertung {title}")
    fl.para(f"Quelle: {source} · {'nur Fahrt (≥ 3,6 km/h)' if moving_only else 'alle Messpunkte'} · "
            f"{len(results)} Messreihe(n)", 8.5)
    fl.para("Kennzahlen je Messpunkt. Ausreißer nach Tukey (außerhalb Q1 − 1,5·IQR bzw. Q3 + 1,5·IQR). "
            "95-%-KI des Medians verteilungsfrei über Ordnungsstatistiken mit effektiver Stichprobengröße "
            "n_eff = n·(1 − ρ)/(1 + ρ) (ρ = Autokorrelation 1. Ordnung). Werte 2147483647 („nicht verfügbar“) und "
            "unmögliche Werte sind entfernt. Details: AUSWERTUNG.md, Kapitel „Statistische Methodik“.", 7.5)
    # Übersicht
    over = []
    for (run, dev), res in results.items():
        f = res["facts"]
        rs, nr = res["metrics"].get("RSRP"), res["metrics"].get("SSRSRP")
        over.append([run or "(ohne Namen)", dev or "?", f.get("Beginn", "–"), f.get("Dauer", "–"), f.get("Strecke", "–"),
                     f"{res['nr']['share']:.0f} %" if res.get("nr") else "–",
                     f"{core.fmt_num(nr['median'])} (n {nr['n']})" if nr else "–",
                     f.get("Roaming (Netz ≠ SIM)", "–"), core.fmt_num(rs["median"]) if rs else "–"])
    fl.h3("Übersicht")
    fl.table([("Messreihe", 170, "l"), ("Gerät", 62, "l"), ("Beginn", 92, "l"), ("Dauer", 50, "l"), ("Strecke", 52, "l"),
              ("5G verbunden", 64, "r"), ("SS-RSRP Median", 90, "r"), ("Roaming", 92, "l"), ("LTE RSRP Median", 76, "r")], over)
    if len(results) > 1:
        cp = core.compare_panels(results)
        if cp:
            fl.h2("Vergleich der Messreihen", "CDF je Messgröße, Achse P0,5 … P99,5")
            for grp in ("5g", "other", "lte"):
                gp = core.compare_panels(results, grp)
                if gp:
                    fl.h3(core.GROUP_TITLE[grp])
                    fl.charts(gp)
    if seg:
        pdf_segments(fl, seg, with_map)
    for (run, dev), res in results.items():
        fl.new_page()
        fl.h2(run or "(ohne Namen)", dev or "?")
        # Fakten links, Karte rechts
        top = fl.y
        fw = 330
        facts = [[k, str(v)] for k, v in res["facts"].items()]
        fl_tmp_m = fl.M
        y = top
        for k, v in facts:
            lines = wrap(v, fw - 150, 7.5)
            fl.pg.text(fl_tmp_m, y + 9, k, 7.5, bold=True, color="#374151")
            for i, ln in enumerate(lines):
                fl.pg.text(fl_tmp_m + 150, y + 9 + i * 9.5, ln, 7.5)
            y += 9.5 * len(lines) + 3
        mx, mw, mh = fl.M + fw + 16, fl.width - fw - 16, 250
        note = draw_map(fl.pg, mx, top, mw, mh, res, with_map)
        fl.y = max(y, top + mh + 16) + 6
        if note:
            res = dict(res)
            res["notes"] = list(res["notes"]) + [note]
        m = res["metrics"]
        cls_cols = [("Größe", 100, "l"), ("Basis (Messpunkte mit Wert)", 120, "l"), ("Klasse 1", 135, "l"),
                    ("Klasse 2", 135, "l"), ("Klasse 3", 135, "l"), ("Klasse 4", 135, "l")]

        def signal_block(title, keys, five):
            fl.h2(title, f"{run or '(ohne Namen)'} · {dev or '?'}")
            if five and res.get("nr"):
                nr = res["nr"]
                fl.para(f"5G verbunden {nr['share']:.0f} % der Zeit (NSA {nr['nsa']:.0f} %, SA {nr['sa']:.0f} %) · "
                        f"5G-Messwerte an {nr['n_vals']} Messpunkten"
                        + (" (" + ", ".join(f"{k} {v}" for k, v in nr["src"].items()) + ")" if nr["src"] else ""), 8, "#111827")
            rows = stats_rows([(core.METRIC_INFO[k][0], core.METRIC_INFO[k][1], m.get(k)) for k in keys])
            if rows:
                fl.table(STATS_COLS, rows, 7)
            else:
                fl.para("Keine Messwerte.", 8)
            cr = class_rows({k: v for k, v in res["classes"].items() if ("5G" in k) == five}, res.get("class_base"))
            if cr:
                fl.table(cls_cols, cr, 7)
            panels = core.cdf_panels(res, "5g" if five else "lte")
            if panels:
                fl.charts(panels)

        signal_block("5G NR", core.NR_KEYS, True)
        fl.h2("Durchsatz, Verbindung, Latenz", f"{run or '(ohne Namen)'} · {dev or '?'}")
        items = [(core.METRIC_INFO[k][0], core.METRIC_INFO[k][1], m.get(k)) for k in core.OTHER_KEYS]
        items += [(f"Ping RTT {p['host']}", "ms", p["stats"]) for p in res["ping"]]
        for t in res["iperf"]:
            lbl = f"iPerf3 {t['direction'].split(' (')[0]} {t['setup']} {core.fmt_time(t['start'])}"
            items += [(f"{lbl} Durchsatz", "Mbit/s", t["mbps"]), (f"{lbl} Jitter", "ms", t["jitter"]),
                      (f"{lbl} Verlust", "%", t["loss"])]
        fl.table(STATS_COLS, stats_rows(items), 7)
        if res.get("by_tech"):
            fl.h3("Nach Technik zum Messzeitpunkt")
            fl.table(STATS_COLS, stats_rows([(f"{name} · {tc}", unit, d) for name, unit, dd in res["by_tech"]
                                             for tc, d in dd.items()]), 7)
        if res["ping"]:
            fl.para(" · ".join(f"Ping {p['host']}: {p['received']} Antworten, ≈ {p['lost']} verloren "
                               f"({core.fmt_num(p['loss_pct'])} %)" for p in res["ping"]), 7.5, "#111827")
        panels = core.cdf_panels(res, "other")
        if panels:
            fl.charts(panels)
        signal_block("4G LTE", core.LTE_KEYS, False)
        if res["events"]:
            fl.h3("Ereignisse")
            ev = [[core.fmt_time(e["t"]), e["art"], e["text"],
                   "" if e["lat"] is None else f"{e['lat']:.5f}, {e['lon']:.5f}"] for e in res["events"][:300]]
            fl.table([("Zeit", 60, "l"), ("Art", 140, "l"), ("Details", 300, "l"), ("Position", 150, "l")], ev, 7)
            if len(res["events"]) > 300:
                fl.para(f"… {len(res['events']) - 300} weitere Ereignisse in der Excel-Datei.", 7.5)
        notes = list(dict.fromkeys(res["notes"]))
        if notes:
            fl.h3("Hinweise")
            for n in notes:
                fl.para("• " + n, 7.5, "#92400e")
    doc.save(path)


def cell_color_fn(seg: dict, m: str):
    """Farbe je Zellwert wie in der HTML-Karte; gibt (Funktion, Legende [(Farbe, Text)]) zurück."""
    import segments as sg
    cols = ["#15803d", "#65a30d", "#f59e0b", "#dc2626"]
    cls = sg.COLOR_CLASSES.get(m)
    unit = sg.META[m][1]
    hb = sg.META[m][2]
    f = core.fmt_num
    if cls:
        if len(cls) == 2:
            idx = [0, 2]
            legend = [(cols[0], f">= {f(cls[0])} {unit}"), (cols[2], f"{f(cls[1])} … {f(cls[0])}"), (cols[3], f"< {f(cls[1])}")]
        else:
            idx = [0, 1, 2]
            legend = [(cols[0], f">= {f(cls[0])} {unit}"), (cols[1], f"{f(cls[1])} … {f(cls[0])}"),
                      (cols[2], f"{f(cls[2])} … {f(cls[1])}"), (cols[3], f"< {f(cls[2])}")]
        def col(v):
            for i, thr in enumerate(cls):
                if v >= thr:
                    return cols[idx[i]]
            return cols[3]
        return col, legend
    vals = sorted(st["median"] for k in seg["keys"] for st in seg["stats"][k][m] if st)
    q = lambda p: vals[min(len(vals) - 1, int(p * len(vals)))] if vals else 0
    t = [q(.75), q(.5), q(.25)]
    def col(v):
        r = (0 if v >= t[0] else 1 if v >= t[1] else 2 if v >= t[2] else 3) if hb else \
            (0 if v <= t[2] else 1 if v <= t[1] else 2 if v <= t[0] else 3)
        return cols[r]
    if hb:
        legend = [(cols[0], f">= {f(t[0])} {unit}"), (cols[1], f"{f(t[1])} … {f(t[0])}"), (cols[2], f"{f(t[2])} … {f(t[1])}"),
                  (cols[3], f"< {f(t[2])} (Quartile aller Zellen)")]
    else:
        legend = [(cols[0], f"<= {f(t[2])} {unit}"), (cols[1], f"{f(t[2])} … {f(t[1])}"), (cols[2], f"{f(t[1])} … {f(t[0])}"),
                  (cols[3], f"> {f(t[0])} (Quartile aller Zellen)")]
    return col, legend


def draw_cells(pg: Page, x0: float, y0: float, w: float, h: float, seg: dict, with_tiles: bool, m: str, k) -> str:
    """Rasterzellen eingefärbt nach Messgröße m der Messreihe k, auf OSM-Kacheln (falls verfügbar).
    Der Ausschnitt umfasst alle Zellen der Auswertung und füllt die Fläche (Kacheln werden dafür skaliert)."""
    cells = seg["cells"]
    lats = [p[0] for c in cells for p in c["poly"]]
    lons = [p[1] for c in cells for p in c["poly"]]
    z = 17
    while z > 3:                                   # merc() liefert Pixel (256 je Kachel)
        xa, ya = merc(max(lats), min(lons), z)
        xb, yb = merc(min(lats), max(lons), z)
        if (xb - xa) * 0.5 <= w - 12 and (yb - ya) * 0.5 <= h - 12:   # ≥ 0,5 pt je Pixel → scharfe Kacheln
            break
        z -= 1
    xa, ya = merc(max(lats), min(lons), z)
    xb, yb = merc(min(lats), max(lons), z)
    sc = min((w - 12) / max(xb - xa, 1e-6), (h - 12) / max(yb - ya, 1e-6), 1.0)   # pt je Pixel, Fläche füllen
    cx, cy = (xa + xb) / 2, (ya + yb) / 2
    def P(la, lo):
        mx, my = merc(la, lo, z)
        return x0 + w / 2 + (mx - cx) * sc, y0 + h / 2 + (my - cy) * sc
    pg.rect(x0, y0, w, h, fill="#f3f4f6")
    pg.clip_begin(x0, y0, w, h)
    note = ""
    if with_tiles:
        cache = pg.doc.__dict__.setdefault("_tile_imgs", {})
        n_ok = n_all = 0
        T = 256 * sc
        for tx in range(int((cx - w / (2 * sc)) // 256), int((cx + w / (2 * sc)) // 256) + 1):
            for ty in range(int((cy - h / (2 * sc)) // 256), int((cy + h / (2 * sc)) // 256) + 1):
                if not (0 <= ty < 2 ** z):
                    continue
                n_all += 1
                if (z, tx, ty) not in cache:
                    data = get_tile(z, tx, ty)
                    img = None
                    if data:
                        try:
                            img = png_to_pdf_image(pg.doc, data)
                        except Exception:
                            img = None
                    cache[(z, tx, ty)] = img
                img = cache[(z, tx, ty)]
                if img is None:
                    continue
                n_ok += 1
                pg.image(img, x0 + w / 2 + (tx * 256 - cx) * sc, y0 + h / 2 + (ty * 256 - cy) * sc, T, T)
        if n_all and not n_ok:
            note = "Karte ohne Hintergrund (Kartenkacheln nicht erreichbar)."
    col, _ = cell_color_fn(seg, m)
    for c, st in zip(cells, seg["stats"][k][m]):
        pts = [P(la, lo) for la, lo in c["poly"]]
        path = " ".join(f"{x:.2f} {pg._y(y):.2f} {'m' if i == 0 else 'l'}" for i, (x, y) in enumerate(pts)) + " h"
        if st:
            fill = col(st["median"]) if st["n"] >= seg["min_n"] else "#9ca3af"
            r, g, b = hex_rgb(fill)
            pg.raw(f"q /GS1 gs {r:.3f} {g:.3f} {b:.3f} rg 0.216 0.255 0.318 RG 0.4 w {path} B Q")
        else:
            pg.raw(f"q 0.612 0.639 0.686 RG 0.3 w [1.5 1] 0 d {path} S Q")
        size = abs(pts[1][0] - pts[0][0])
        if size >= 9:
            cxp = sum(x for x, _ in pts) / 4
            cyp = sum(y for _, y in pts) / 4
            fs = min(6.5, size * 0.42)
            pg.text(cxp, cyp + fs * 0.35, str(c["nr"]), fs, color="#111827" if st else "#6b7280", align="center")
    pg.clip_end()
    pg.rect(x0, y0, w, h, stroke="#d1d5db", width=0.5)
    if with_tiles and not note:
        pg.text(x0 + w - 4, y0 + h - 4, "© OpenStreetMap-Mitwirkende", 6, color="#374151", align="right")
    return note


def pdf_segments(fl: Flow, seg: dict, with_map: bool = True) -> None:
    import segments as sg
    fl.new_page()
    fl.h2(f"Rasterzellen ({seg['seg_m']:g} m × {seg['seg_m']:g} m)", f"Referenz {sg.label(seg['ref'])}")
    fl.para(f"Festes Raster auf der Karte: UTM-Gitter ETRS89 / UTM 32N (EPSG:25832), Kantenlänge {seg['seg_m']:g} m, "
            f"Zellgrenzen auf vollen Vielfachen. Die Einteilung hängt nicht von den Messungen ab – dieselbe Stelle liegt in "
            f"jedem Bericht in derselben Zelle (Kennung = Rechts-/Hochwert der Südwestecke). Je Zelle zählt der Median "
            f"(beim 5G-Anteil der Anteil der Messpunkte mit 5G). Nummeriert in der Reihenfolge der Durchfahrt der Referenz. "
            f"Vergleich gepaart je Zelle (Delta = Messreihe − Vergleichsbasis), nur Zellen mit mindestens {seg['min_n']} "
            f"Werten in beiden; p = Wilcoxon-Vorzeichen-Rang-Test.", 7.5)
    rows = [[sg.label(k) + (" (Referenz)" if k == seg["ref"] else ""), str(seg["assign"][k][0]), str(seg["assign"][k][1])]
            for k in seg["keys"]]
    fl.table([("Messreihe", 300, "l"), ("Messwerte mit Position", 110, "r"), ("Zellen mit Daten", 100, "r")], rows)
    keys = seg["keys"][:8]
    cw = min(150.0, (fl.width - 210) / max(1, len(keys)))
    for g, title in sg.GROUPS:
        ms = [m for m in seg["metrics"] if sg.GROUP[m] == g]
        if not ms:
            continue
        fl.h2(f"Rasterzellen – {title}", f"{seg['seg_m']:g} m · Referenz {sg.label(seg['ref'])}")
        if g == "5g" and "SSRSRP" not in ms:
            fl.para("Keine 5G-Signalwerte (SS-RSRP) – Android hat für die 5G-Zelle keine Messwerte geliefert. "
                    "Ausgewertet ist nur, wo 5G verbunden war.", 7.5, "#92400e")
        comps = [c for m in ms for c in seg["compare"] if c["metric"] == m]
        if comps:
            fl.h3("Vergleich (gegen die Referenz bzw. die Vergleichsbasis)")
            rows = [[sg.label(c["key"]), sg.META[c["metric"]][0], sg.label(c["base"]), str(c["n_seg"]),
                     f"{sg.fmt_delta(c['median'])} {sg.META[c['metric']][1]}", f"{sg.fmt_delta(c['p25'])} … {sg.fmt_delta(c['p75'])}",
                     sg.fmt_delta(c["mean"]), f"{c['better']} / {c['worse']}", sg.fmt_p(c["p"])] for c in comps]
            fl.table([("Messreihe", 160, "l"), ("Metrik", 120, "l"), ("gegen", 160, "l"), ("Zellen", 48, "r"), ("Δ Median", 64, "r"),
                      ("Δ P25 … P75", 84, "r"), ("Δ Mittel", 48, "r"), ("besser/schlechter", 70, "r"), ("p", 44, "r")], rows)
        # Karten: je Messgröße und Messreihe eine (halbe Seite)
        notes_map = set()
        for m in ms:
            _, legend = cell_color_fn(seg, m)
            for k in seg["keys"]:
                if not any(seg["stats"][k][m]):
                    continue
                n_ok = sum(1 for st in seg["stats"][k][m] if st and st["n"] >= seg["min_n"])
                n_any = sum(1 for st in seg["stats"][k][m] if st)
                mh = 222
                fl.need(mh + 40)
                fl.pg.text(fl.M, fl.y + 10, f"{sg.META[m][0]} – {sg.label(k)}" + (" (Referenz)" if k == seg["ref"] else ""),
                           9, bold=True)
                fl.pg.text(fl.W - fl.M, fl.y + 10, f"{n_any} Zellen mit Werten, davon {n_ok} mit n >= {seg['min_n']}", 7.5,
                           color="#6b7280", align="right")
                fl.y += 14
                note = draw_cells(fl.pg, fl.M, fl.y, fl.width, mh, seg, with_map, m, k)
                if note:
                    notes_map.add(note)
                fl.y += mh + 4
                x = fl.M
                for c, txt in legend + [("#9ca3af", f"weniger als {seg['min_n']} Werte"), (None, "gestrichelt = keine Werte dieser Messreihe")]:
                    if c:
                        fl.pg.rect(x, fl.y + 1.5, 8, 6, fill=c)
                        x += 11
                    fl.pg.text(x, fl.y + 7.5, txt, 7, color="#374151")
                    x += text_width(txt, 7) + 12
                fl.y += 16
        for n in notes_map:
            fl.para(n, 7, "#92400e")
        for m in ms:
            h = profile_height(seg, m)
            if h <= 50:
                continue
            fl.need(h)
            fl.y += draw_profile(fl.pg, fl.M, fl.y, fl.width, seg, m)
        for m in ms:
            name, unit, _ = sg.META[m]
            rows = []
            for i, c in enumerate(seg["cells"]):
                cells = []
                for k in keys:
                    st = seg["stats"][k][m][i]
                    cells.append("–" if not st else f"{core.fmt_num(st['median'])} ({st['n']})" + ("*" if st["n"] < seg["min_n"] else ""))
                if any(x != "–" for x in cells):
                    rows.append([str(c["nr"]), c["id"], sg.km_txt(c)] + cells)
            if rows:
                what = "Anteil" if m == "nr_share" else "Median"
                fl.h3(f"{name} [{unit}] je Rasterzelle – {what} (n), * = weniger als {seg['min_n']} Werte")
                fl.table([("Nr.", 26, "r"), ("Zelle (UTM 32N, Ecke SW)", 136, "l"), ("km Ref.", 40, "r")]
                         + [(sg.label(k)[:int(cw / 4.2)], cw, "r") for k in keys], rows, 7)
    if len(seg["keys"]) > 8:
        fl.para("Tabellen zeigen die ersten 8 Messreihen; alle Werte in Excel und in der Raster-CSV.", 7.5)
    for n in seg["notes"]:
        fl.para("• " + n, 7.5, "#92400e")


# ============================================================================ Excel (.xlsx)

def _col(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _cell(ref: str, v, style: int = 0) -> str:
    st = f' s="{style}"' if style else ""
    if v is None or v == "":
        return ""
    if isinstance(v, bool):
        return f'<c r="{ref}" t="b"{st}><v>{int(v)}</v></c>'
    if isinstance(v, (int, float)):
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            return ""
        return f'<c r="{ref}"{st}><v>{repr(float(v)) if isinstance(v, float) else v}</v></c>'
    if isinstance(v, datetime):
        excel = (v.replace(tzinfo=None) - datetime(1899, 12, 30)).total_seconds() / 86400
        return f'<c r="{ref}" s="2"><v>{excel:.8f}</v></c>'
    t = xml_escape(_ILLEGAL.sub("", str(v)))
    return f'<c r="{ref}" t="inlineStr"{st}><is><t xml:space="preserve">{t}</t></is></c>'


def _sheet_xml(header: list[str], rows: list[list], widths: list[float]) -> str:
    last = f"{_col(len(header) - 1)}{len(rows) + 1}"
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
           '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
           '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
           '</sheetView></sheetViews><cols>']
    out += [f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths)]
    out.append("</cols><sheetData>")
    out.append('<row r="1">' + "".join(_cell(f"{_col(i)}1", h, 1) for i, h in enumerate(header)) + "</row>")
    for r, row in enumerate(rows, 2):
        out.append(f'<row r="{r}">' + "".join(_cell(f"{_col(i)}{r}", v) for i, v in enumerate(row)) + "</row>")
    out.append(f'</sheetData><autoFilter ref="A1:{last}"/></worksheet>')
    return "".join(out)


def write_xlsx(path: Path, title: str, results: dict, seg: dict | None = None) -> None:
    sheets = []
    # Übersicht
    rows = []
    for (run, dev), res in results.items():
        for k, v in res["facts"].items():
            rows.append([run, dev, k, v])
    sheets.append(("Übersicht", ["Messreihe", "Gerät", "Angabe", "Wert"], rows, [34, 14, 34, 70]))
    # Kennzahlen
    kz = core.kennzahl_rows(results)
    sheets.append(("Kennzahlen", core.KENNZAHL_COLS, kz, [11, 32, 12, 30, 44, 9] + [11] * (len(core.KENNZAHL_COLS) - 6)))
    # Klassen
    rows = []
    for (run, dev), res in results.items():
        for name, parts in res["classes"].items():
            nb, total = res.get("class_base", {}).get(name, (None, None))
            for lbl, n, pct in parts:
                rows.append([run, dev, name, lbl, n, round(pct, 3), nb, total])
    sheets.append(("Klassen", ["Messreihe", "Gerät", "Größe", "Klasse", "Anzahl", "Anteil_pct", "Basis_mit_Wert",
                               "Messpunkte_gesamt"], rows, [32, 12, 18, 22, 10, 12, 14, 16]))
    # CDF
    sheets.append(("CDF", core.CDF_COLS, core.cdf_rows(results), [32, 12, 44, 9, 10, 8, 12]))
    # Ereignisse
    rows = []
    for (run, dev), res in results.items():
        for e in res["events"]:
            rows.append([run, dev, datetime.fromtimestamp(e["t"] / 1000, core.TZ), e["art"], e["text"], e["lat"], e["lon"]])
    sheets.append(("Ereignisse", ["Messreihe", "Gerät", "Zeit", "Art", "Details", "Breite", "Länge"], rows, [32, 12, 20, 22, 30, 12, 12]))
    if seg:
        import segments as sg
        sheets.append(("Raster", sg.SEG_COLS, sg.seg_rows(seg), [6, 26, 11, 11, 11, 11, 10, 32, 12, 9, 30, 9, 7] + [10] * 7))
        if seg["compare"]:
            sheets.append(("Rastervergleich", sg.CMP_COLS, sg.cmp_rows(seg), [32, 12, 40, 30, 9, 9] + [11] * 7))

    sheets = [(i18n.tr(n), [i18n.tr(x) for x in h], [[i18n.tr_cell(v) for v in row] for row in r], w)
              for n, h, r, w in sheets]
    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
              '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<numFmts count="1"><numFmt numFmtId="164" formatCode="yyyy-mm-dd hh:mm:ss"/></numFmts>'
              '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
              '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
              '<fill><patternFill patternType="solid"><fgColor rgb="FFDBEAFE"/><bgColor indexed="64"/></patternFill></fill></fills>'
              '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
              '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
              '<cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
              '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
              '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs>'
              '<cellStyles count="1"><cellStyle name="Standard" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
    wb = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
          '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>']
    wb += [f'<sheet name="{xml_escape(n)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, (n, *_ ) in enumerate(sheets)]
    wb.append("</sheets><definedNames>")
    wb += [f'<definedName name="_xlnm._FilterDatabase" localSheetId="{i}" hidden="1">\'{xml_escape(n)}\'!$A$1:${_col(len(h) - 1)}${len(r) + 1}</definedName>'
           for i, (n, h, r, _) in enumerate(sheets)]
    wb.append("</definedNames></workbook>")
    rels = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
    rels += [f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
             f'Target="worksheets/sheet{i + 1}.xml"/>' for i in range(len(sheets))]
    rels.append(f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
                f'Target="styles.xml"/></Relationships>')
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
          '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
          + "".join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" '
                    f'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(len(sheets)))
          + '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
          '</Types>')
    root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                 '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
                 '</Relationships>')
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    core_xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
                'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                f'<dc:title>{xml_escape(i18n.tr("OMNT-Auswertung " + title))}</dc:title><dc:creator>OMNT Report {core.VERSION}</dc:creator>'
                f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created></cp:coreProperties>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("docProps/core.xml", core_xml)
        z.writestr("xl/workbook.xml", "".join(wb))
        z.writestr("xl/_rels/workbook.xml.rels", "".join(rels))
        z.writestr("xl/styles.xml", styles)
        for i, (n, h, r, w) in enumerate(sheets):
            z.writestr(f"xl/worksheets/sheet{i + 1}.xml", _sheet_xml(h, r, w))
