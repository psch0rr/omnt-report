"""
OMNT Report – Sprache der Ausgaben (Deutsch / Englisch).

Der Code erzeugt alle Texte auf Deutsch. Für Englisch werden die fertigen Ausgaben (HTML-Bericht, PDF-Text,
Excel/CSV, Konsole, Oberfläche, Fehlermeldungen) über ein Wörterbuch übersetzt: längste Phrasen zuerst,
nur an Wortgrenzen, Leerraum innerhalb einer Phrase beliebig. So bleibt die Rechenlogik unberührt.

Neue deutsche Texte im Code brauchen einen Eintrag in PHRASES (sonst bleiben sie in der englischen Ausgabe
deutsch). Prüfen: tools/check_i18n.py bzw. Bericht mit --lang en erzeugen und nach deutschen Wörtern suchen.
"""
from __future__ import annotations

import io
import re
import threading

import os

LANGS = ("de", "en")


def _system_lang() -> str:
    """Standardsprache: OMNT_REPORT_LANG, sonst Systemsprache (deutsch → de, alles andere → en)."""
    v = os.environ.get("OMNT_REPORT_LANG", "").lower()[:2]
    if v in LANGS:
        return v
    for k in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if os.environ.get(k):
            return "de" if os.environ[k].lower().startswith("de") else "en"
    try:                                   # macOS: Sprache aus den Systemeinstellungen
        import subprocess
        out = subprocess.run(["defaults", "read", "-g", "AppleLanguages"], capture_output=True, text=True, timeout=2).stdout
        m = re.search(r"\b([a-z]{2})[-_\"]", out)
        if m:
            return "de" if m.group(1) == "de" else "en"
    except Exception:
        pass
    return "en"


DEFAULT = _system_lang()
_local = threading.local()


def get_lang() -> str:
    return getattr(_local, "lang", None) or DEFAULT


def set_lang(lang: str | None) -> str:
    lang = (lang or DEFAULT).lower()[:2]
    _local.lang = lang if lang in LANGS else DEFAULT
    return _local.lang


# Deutsch → Englisch. Reihenfolge egal (längste zuerst wird automatisch angewendet).
PHRASES = {
    # ---------------------------------------------------------------- lange Erklärtexte (Bericht)
    "Kennzahlen je Messpunkt. Ausreißer nach Tukey: außerhalb Q1 − 1,5·IQR bzw. Q3 + 1,5·IQR":
        "Statistics per measurement point. Outliers after Tukey: outside Q1 − 1.5·IQR or Q3 + 1.5·IQR",
    "(Maus über die Zahl zeigt Grenzen und Beispiele).": "(hover over the number for limits and examples).",
    "95-%-Konfidenzintervall des Medians verteilungsfrei über Ordnungsstatistiken; weil aufeinanderfolgende "
    "Messpunkte voneinander abhängen, wird statt n die effektive Stichprobengröße":
        "95 % confidence interval of the median, distribution-free from order statistics; because consecutive "
        "measurement points depend on each other, the effective sample size",
    "verwendet (ρ = Autokorrelation 1. Ordnung, Maus über das KI).":
        "is used instead of n (ρ = lag-1 autocorrelation, hover over the CI).",
    "Werte 2147483647 („nicht verfügbar“) und physikalisch unmögliche Werte sind entfernt.":
        "Values 2147483647 (“not available”) and physically impossible values are removed.",
    "Klassen:": "Classes:",
    "Kennzahlen je Messpunkt. Ausreißer nach Tukey (außerhalb Q1 − 1,5·IQR bzw. Q3 + 1,5·IQR).":
        "Statistics per measurement point. Outliers after Tukey (outside Q1 − 1.5·IQR or Q3 + 1.5·IQR).",
    "95-%-KI des Medians verteilungsfrei über Ordnungsstatistiken mit effektiver Stichprobengröße":
        "95 % CI of the median distribution-free from order statistics with effective sample size",
    "(ρ = Autokorrelation 1. Ordnung).": "(ρ = lag-1 autocorrelation).",
    "Werte 2147483647 („nicht verfügbar“) und unmögliche Werte sind entfernt.":
        "Values 2147483647 (“not available”) and impossible values are removed.",
    "Details: AUSWERTUNG.md, Kapitel „Statistische Methodik“.":
        "Details: AUSWERTUNG.md, chapter “Statistische Methodik” (statistical methodology).",
    "Empirische Verteilungsfunktionen (CDF) je Messgröße, eine Kurve pro Messreihe und Gerät. Achse P0,5 … P99,5.":
        "Empirical distribution functions (CDF) per metric, one curve per series and device. Axis P0.5 … P99.5.",
    "CDF je Messgröße, Achse P0,5 … P99,5": "CDF per metric, axis P0.5 … P99.5",
    "Farbe: SS-RSRP (5G), wo ein 5G-Wert vorliegt, sonst RSRP (LTE); grün ≥ −80, hellgrün ≥ −90, orange ≥ −100, rot < −100 dBm.":
        "Colour: SS-RSRP (5G) where a 5G value exists, otherwise RSRP (LTE); green ≥ −80, light green ≥ −90, orange ≥ −100, red < −100 dBm.",
    "„Link-Bandbreite“ ist die Schätzung von Android (downSpeed_kbps/upSpeed_kbps), keine Messung. „Datenverkehr“ ist "
    "aus den Bytezählern berechnet und zeigt, was tatsächlich übertragen wurde. Die Kapazität misst nur iPerf3.":
        "“Link bandwidth” is the Android estimate (downSpeed_kbps/upSpeed_kbps), not a measurement. “Data traffic” is "
        "computed from the byte counters and shows what was actually transferred. Only iPerf3 measures capacity.",
    "Ping-Verlust ist geschätzt aus Lücken in icmp_seq – OMNT schreibt verlorene Pings nicht mit.":
        "Ping loss is estimated from gaps in icmp_seq – OMNT does not log lost pings.",
    "der SignalStrength-Werte waren eingefroren (länger als": "of the SignalStrength values were frozen (identical for more than",
    "s exakt gleich) und sind verworfen. Android hat OMNT keine neuen Werte geliefert, z. B. bei gesperrtem Bildschirm. "
    "Hauptquelle der Signalwerte ist deshalb die registrierte Zelle aus CellInformation.":
        "s) and were discarded. Android did not deliver new values to OMNT, e.g. with a locked screen. "
        "The main source of signal values is therefore the registered cell from CellInformation.",
    "der Zeit war eine 5G-Zweitzelle (NSA) verbunden, Android hat für sie aber keine Messwerte geliefert "
    "(SS-RSRP „nicht verfügbar“). 5G-Signalwerte fehlen deshalb, obwohl 5G NSA genutzt wurde.":
        "of the time a 5G secondary cell (NSA) was connected, but Android delivered no values for it "
        "(SS-RSRP “not available”). 5G signal values are therefore missing although 5G NSA was used.",
    "Zu": "For",
    "der GPS-Punkte ungenauer als 20 m (für Strecke und Karte ignoriert).":
        "of the GPS points less accurate than 20 m (ignored for distance and map).",
    "liegt über der Kapazität. Verlust ist hier Überlast, nicht Verbindungsqualität; aussagekräftig ist der Durchsatz.":
        "exceeds the capacity. Loss here means overload, not link quality; throughput is the meaningful figure.",
    "Median-Verlust": "median loss",
    "die Senderate": "the sending rate",
    # Rasterzellen-Text (HTML)
    "Die Karte ist in ein": "The map is divided into a",
    "festes Raster": "fixed grid",
    "quadratischer Zellen geteilt: UTM-Gitter ETRS89 / UTM 32N": "of square cells: UTM grid ETRS89 / UTM 32N",
    "Kantenlänge": "edge length",
    "Zellgrenzen auf vollen Vielfachen von": "cell borders at full multiples of",
    "Die Einteilung hängt nicht von den Messungen ab – dieselbe Stelle liegt in jedem Bericht in derselben Zelle "
    "(Kennung = Rechts-/Hochwert der Südwestecke).":
        "The grid does not depend on the measurements – the same place lies in the same cell in every report "
        "(ID = easting/northing of the south-west corner).",
    "Jeder Messwert mit GPS-Position fällt in genau eine Zelle.": "Every value with a GPS position falls into exactly one cell.",
    "Je Zelle zählt der Median aller Werte darin (beim 5G-Anteil der Anteil der Messpunkte mit 5G) – so werden "
    "Messreihen am selben Ort verglichen, unabhängig von Geschwindigkeit, Standzeiten und Fahrtrichtung.":
        "Per cell the median of all values in it counts (for the 5G share: the share of measurement points with 5G) – "
        "so series are compared at the same place, independent of speed, stops and direction of travel.",
    "Nummeriert sind die Zellen in der Reihenfolge, in der die Referenz sie durchfährt (danach die übrigen); "
    "„km Ref.“ ist die ungefähre Position auf der Referenzfahrt.":
        "Cells are numbered in the order in which the reference passes them (then the others); "
        "“km ref.” is the approximate position on the reference drive.",
    "Vergleich: Δ = Wert der Messreihe − Wert der Vergleichsbasis je Zelle, nur Zellen mit mindestens":
        "Comparison: Δ = value of the series − value of the baseline per cell, only cells with at least",
    "Werten in beiden;": "values in both;",
    "„besser/schlechter“ zählt Zellen (bei Ping ist kleiner besser);": "“better/worse” counts cells (for ping, lower is better);",
    "p = Wilcoxon-Vorzeichen-Rang-Test (ab 6 Zellen), p < 0,05 = Unterschied vermutlich nicht zufällig.":
        "p = Wilcoxon signed-rank test (from 6 cells), p < 0.05 = difference probably not random.",
    "Profile: Zellen mit weniger als": "Profiles: cells with fewer than",
    "Werten fehlen (Lücke); Tabellen: grau = weniger als": "values are missing (gap); tables: grey = fewer than",
    "Farbe = Wert der Zelle (Signal: Klassen wie im Bericht, 5G-Anteil ≥ 90/50/10 %, sonst Quartile aller Zellen);":
        "Colour = value of the cell (signal: classes as in the report, 5G share ≥ 90/50/10 %, otherwise quartiles of all cells);",
    "grau = weniger als": "grey = fewer than",
    "ohne Rand = keine Werte dieser Messreihe.": "no border = no values of this series.",
    "Maus über eine Zelle zeigt alle Messreihen.": "Hover over a cell to see all series.",
    "Festes Raster auf der Karte: UTM-Gitter ETRS89 / UTM 32N (EPSG:25832), Kantenlänge":
        "Fixed grid on the map: UTM grid ETRS89 / UTM 32N (EPSG:25832), edge length",
    "m, Zellgrenzen auf vollen Vielfachen.": "m, cell borders at full multiples.",
    "Die Einteilung hängt nicht von den Messungen ab – dieselbe Stelle liegt in jedem Bericht in derselben Zelle "
    "(Kennung = Rechts-/Hochwert der Südwestecke). Je Zelle zählt der Median (beim 5G-Anteil der Anteil der Messpunkte mit 5G).":
        "The grid does not depend on the measurements – the same place lies in the same cell in every report "
        "(ID = easting/northing of the south-west corner). Per cell the median counts (for the 5G share: share of points with 5G).",
    "Nummeriert in der Reihenfolge der Durchfahrt der Referenz.": "Numbered in the order the reference passes the cells.",
    "Vergleich gepaart je Zelle (Delta = Messreihe − Vergleichsbasis), nur Zellen mit mindestens":
        "Paired comparison per cell (delta = series − baseline), only cells with at least",
    "Werten in beiden; p = Wilcoxon-Vorzeichen-Rang-Test.": "values in both; p = Wilcoxon signed-rank test.",
    "Keine 5G-Signalwerte (SS-RSRP) – Android hat für die 5G-Zelle keine Messwerte geliefert. Ausgewertet ist nur, wo 5G verbunden war.":
        "No 5G signal values (SS-RSRP) – Android delivered no values for the 5G cell. Only where 5G was connected is evaluated.",
    "Keine 5G-Informationen mit Position.": "No 5G information with position.",
    "Ein Teil der Messwerte liegt außerhalb von UTM-Zone 32 (6°–12° O). Das Raster gilt dort weiter, die Zellen sind aber nicht mehr genau quadratisch.":
        "Some values lie outside UTM zone 32 (6°–12° E). The grid still applies there, but cells are no longer exactly square.",
    "hat keine Messwerte mit Position in der Auswahl – stattdessen die längste Strecke.":
        "has no values with position in the selection – using the longest route instead.",
    "Die Referenz hat dafür keine Werte; verglichen wird gegen": "The reference has no values for this; compared against",
    "Tabellen zeigen die ersten 8 Messreihen; alle Werte in Excel und in der Raster-CSV.":
        "Tables show the first 8 series; all values in Excel and in the raster CSV.",
    "Rasterzelle Nr. (Reihenfolge der Durchfahrt der Referenz)": "Raster cell no. (order of passage of the reference)",
    "gestrichelt = keine Werte dieser Messreihe": "dashed = no values of this series",
    "Karte ohne Hintergrund (Kartenkacheln nicht erreichbar).": "Map without background (map tiles not reachable).",
    "Karte ohne Hintergrund (keine Kartenkacheln geladen – offline?).": "Map without background (no map tiles loaded – offline?).",
    "ohne Hintergrundkarte (offline)": "without background map (offline)",
    "Vergleich (gegen die Referenz bzw. die Vergleichsbasis)": "Comparison (against the reference or the baseline)",
    "Wert der Zelle": "value of the cell",
    "Zellen mit Werten, davon": "cells with values, of which",
    "Zellen mit n ≥": "cells with n ≥", "Zellen mit n >=": "cells with n >=",
    "Abschnitten mit n": "segments with n",
    # ---------------------------------------------------------------- Fakten und Kennzahlen
    "Beginn": "Start", "Ende": "End", "Dauer": "Duration", "Strecke": "Distance",
    "– (keine GPS-Daten)": "– (no GPS data)", "keine GPS-Daten": "no GPS data",
    "Anteil Stillstand (< 3,6 km/h)": "Share standing (< 3.6 km/h)",
    "SignalStrength eingefroren": "SignalStrength frozen",
    "Messpunkten verworfen": "measurement points discarded",
    "Quelle Signalwerte": "Source of signal values",
    "registrierte Zelle (CellInformation)": "registered cell (CellInformation)",
    "SignalStrength (keine CellInformation im Log)": "SignalStrength (no CellInformation in log)",
    "Technik (Zeitanteil)": "Technology (time share)",
    "Land der Zelle (Zeitanteil)": "Country of cell (time share)",
    "Bänder (Zeitanteil)": "Bands (time share)",
    "Zellwechsel": "Cell changes", "je km": "per km",
    "5G verbunden (Zeitanteil)": "5G connected (time share)",
    "5G-Messwerte": "5G values",
    "5G verbunden an": "5G connected at",
    "Messpunkte": "measurement points", "Messpunkten": "measurement points",
    "Zellwerte > 30 s unverändert": "Cell values unchanged > 30 s",
    "(zur Information, nicht verworfen)": "(for information, not discarded)",
    "Messintervall Signal (Median)": "Signal interval (median)",
    "Lücken im Log (> 5 s)": "Gaps in log (> 5 s)",
    "zusammen": "total", "längste": "longest",
    "Netzbetreiber (Zeitanteil)": "Operator (time share)",
    "Roaming (Netz ≠ SIM)": "Roaming (network ≠ SIM)",
    "der Zeit": "of the time",
    "Netzwechsel": "Network changes",
    "Abbrüche Datenverbindung": "Data connection drops",
    "Datenverbindung weg": "Data connection lost",
    "Übertragene Daten (Mobilfunk)": "Transferred data (mobile)",
    "keine registrierte Zelle": "no registered cell",
    "5G NSA (LTE + NR)": "5G NSA (LTE + NR)",
    "RSRP LTE": "RSRP LTE", "RSRQ LTE": "RSRQ LTE",
    "SINR LTE (RSSNR)": "SINR LTE (RSSNR)",
    "SS-RSRP 5G NR": "SS-RSRP 5G NR",
    "CQI (SignalStrength)": "CQI (SignalStrength)",
    "Link-Bandbreite Download (Android-Schätzung)": "Link bandwidth download (Android estimate)",
    "Link-Bandbreite Upload (Android-Schätzung)": "Link bandwidth upload (Android estimate)",
    "Datenverkehr Download (gemessen)": "Data traffic download (measured)",
    "Datenverkehr Upload (gemessen)": "Data traffic upload (measured)",
    "GPS-Genauigkeit": "GPS accuracy", "Geschwindigkeit": "Speed",
    "Dauer Verbindungsabbruch": "Duration of connection drop",
    "5G verbunden (Anteil Messpunkte)": "5G connected (share of points)",
    "Download (Handy empfängt)": "Download (phone receives)",
    "Upload (Handy sendet)": "Upload (phone sends)",
    "nur LTE": "LTE only",
    "Nach Technik zum Messzeitpunkt": "By technology at the time of measurement",
    "5G verbunden": "5G connected",
    "Antworten": "replies", "verloren": "lost",
    # Tabellenköpfe
    "Metrik": "Metric", "Mittel": "Mean", "Min": "Min", "Max": "Max",
    "95-%-KI Median": "95 % CI median",
    "95-%-Konfidenzintervall des Medians, Autokorrelation berücksichtigt (n_eff)":
        "95 % confidence interval of the median, autocorrelation taken into account (n_eff)",
    "außerhalb Q1 − 1,5·IQR … Q3 + 1,5·IQR": "outside Q1 − 1.5·IQR … Q3 + 1.5·IQR",
    "Ausreißer unten/oben": "Outliers low/high", "Ausreißer": "Outliers",
    "Verteilung (P5–P95, Box P25–P75)": "Distribution (P5–P95, box P25–P75)",
    "Grenzen": "Limits", "niedrigste": "lowest", "höchste": "highest",
    "ungültige Werte entfernt": "invalid values removed",
    "zu wenig unabhängige Werte für ein KI": "too few independent values for a CI",
    "95-%-KI Mittelwert": "95 % CI mean", "Autokorrelation": "autocorrelation",
    "bezogen auf": "relative to",
    "keine Messwerte": "no values", "Keine Messwerte.": "No values.",
    "Keine Daten.": "No data.", "Keine Signalwerte.": "No signal values.",
    "Keine iPerf3-Messung.": "No iPerf3 measurement.",
    "Keine Netzwechsel oder Abbrüche.": "No network changes or drops.",
    "Größe": "Quantity", "Basis (Messpunkte mit Wert)": "Basis (points with value)",
    "Klasse 1": "Class 1", "Klasse 2": "Class 2", "Klasse 3": "Class 3", "Klasse 4": "Class 4",
    "sehr gut": "very good", "gut": "good", "mittel": "medium", "schlecht": "poor",
    "Durchsatz": "Throughput", "Jitter": "Jitter", "Verlust": "Loss",
    "Zeit": "Time", "Art": "Type", "Details": "Details", "Position": "Position",
    "Hinweise": "Notes", "Ereignisse": "Events",
    "weitere Ereignisse in der Excel-Datei.": "more events in the Excel file.",
    # Überschriften
    "OMNT-Auswertung": "OMNT analysis",
    "Vergleich der Messreihen": "Comparison of series",
    "Durchsatz, Verbindung, Bewegung": "Throughput, connection, movement",
    "Durchsatz, Verbindung, Latenz": "Throughput, connection, latency",
    "Durchsatz und Latenz": "Throughput and latency",
    "Verteilungen (CDF)": "Distributions (CDF)",
    "Übersicht": "Overview", "Kennzahlen": "Statistics", "Klassenanteile": "Class shares",
    "5G Signalpegel": "5G signal level", "5G Störabstand": "5G SINR", "5G Signalqualität": "5G signal quality",
    "LTE Signalpegel": "LTE signal level", "LTE Störabstand": "LTE SINR", "LTE Signalqualität": "LTE signal quality",
    "iPerf3 Durchsatz": "iPerf3 throughput", "Durchsatz [Mbit/s]": "Throughput [Mbit/s]",
    "(nur SignalStrength)": "(SignalStrength only)",
    "Rasterzellen": "Raster cells", "Rasterzelle": "raster cell",
    "je Rasterzelle": "per raster cell", "Median je Rasterzelle": "median per raster cell",
    "Anteil je Rasterzelle": "share per raster cell",
    "Messwerte mit Position": "Values with position", "Zellen mit Daten": "Cells with data",
    "Messwerte zugeordnet": "Values assigned",
    "Zelle (UTM 32N, Ecke SW)": "Cell (UTM 32N, SW corner)", "km Ref.": "km ref.",
    "Karte": "Map", "Messreihe": "Series", "Messreihen": "Series", "Messreihe(n)": "series",
    "Referenz": "Reference", "Ref.": "ref.", "gegen": "against", "Zellen": "cells", "Zelle": "Cell",
    "besser / schlechter": "better / worse", "besser/schlechter": "better/worse",
    "Δ Mittel": "Δ mean", "Δ Median": "Δ median", "Delta Median": "Delta median", "Delta Mittel": "Delta mean",
    "Anteil": "Share", "Median": "Median",
    "weniger als": "fewer than", "Werte": "values", "Werten": "values", "kein Wert": "no value",
    "Quelle": "Source", "Logdateien": "log files", "alle Messpunkte": "all measurement points",
    "nur Fahrt (Geschwindigkeit ≥ 3,6 km/h)": "moving only (speed ≥ 3.6 km/h)",
    "nur Fahrt (≥ 3,6 km/h)": "moving only (≥ 3.6 km/h)",
    "erstellt": "created", "Seite": "Page",
    "Gerät": "Device", "(ohne Namen)": "(no name)", "(ohne Fahrtnamen)": "(no series name)",
    "SS-RSRP Median": "SS-RSRP median", "LTE RSRP Median": "LTE RSRP median",
    "Kartenkacheln": "map tiles",
    "Strecke der Referenz [km]": "Reference distance [km]",
    "Zellen à": "cells of",
    # ---------------------------------------------------------------- Excel / CSV
    "Angabe": "Item", "Wert": "Value", "Einheit": "Unit", "Datum": "Date", "Fahrt": "Series",
    "Geraet": "Device", "Bereich": "Area", "Klassen": "Classes", "Klasse": "Class", "Anzahl": "Count",
    "Anteil_pct": "Share_pct", "Basis_mit_Wert": "Basis_with_value", "Messpunkte_gesamt": "Points_total",
    "Ausreisser_unten": "Outliers_low", "Ausreisser_oben": "Outliers_high", "Ausreisser_pct": "Outliers_pct",
    "Grenze_unten": "Limit_low", "Grenze_oben": "Limit_high",
    "KI95_Median_unten": "CI95_median_low", "KI95_Median_oben": "CI95_median_high",
    "KI95_Mittel_unten": "CI95_mean_low", "KI95_Mittel_oben": "CI95_mean_high",
    "Autokorrelation_rho1": "Autocorrelation_rho1", "Perzentil": "Percentile",
    "Breite": "Latitude", "Länge": "Longitude",
    "Raster": "Raster", "Rastervergleich": "Raster comparison",
    "Breite_Mitte": "Lat_center", "Laenge_Mitte": "Lon_center", "km_Referenz": "km_reference",
    "Messreihe ": "Series ", "Mittel ": "Mean ",
    "Vergleichsbasis": "Baseline", "Delta_Median": "Delta_median", "Delta_Mittel": "Delta_mean",
    "besser": "better", "schlechter": "worse", "Anteil_5G_pct": "Share_5G_pct",
    "5G NR": "5G NR", "4G LTE": "4G LTE", "Messwerte": "Values",
    # ---------------------------------------------------------------- Konsole / Fehler
    "Auswertung:": "Analysis:", "Zeitzone": "time zone", "Lese aus": "Reading from",
    "Lese Messreihen": "Reading series", "der letzten": "of the last", "Tage": "days",
    "Dateien": "files", "Zeilen": "lines",
    "ohne Bedeutung für die Auswertung (Akku, Build, IP-Adressen)": "not relevant for the analysis (battery, build, IP addresses)",
    "fehlerhaft übersprungen": "invalid, skipped",
    "Erzeuge PDF": "Creating PDF", "lade Kartenkacheln": "loading map tiles",
    "Bericht:": "Report:", "Excel:": "Excel:", "Diagramme:": "Charts:", "Raster-CSV:": "Raster CSV:",
    "auch als": "also as",
    "Keine Messwerte für": "No values for", "gefunden.": "found.", "auf Gerät": "on device",
    "Meintest du statt": "Did you mean instead of", "Meintest du": "Did you mean",
    "meintest du": "did you mean", "Statt": "Instead of",
    "hat Daten nur": "has data only", "außerhalb des gewählten Zeitraums.": "outside the selected time range.",
    "keine Daten im gewählten Zeitraum (Messreihe läuft": "no data in the selected time range (series runs",
    "Nicht gefunden:": "Not found:", "Alle Namen:": "All names:",
    "Fehler:": "Error:",
    "Keine config.toml gefunden. Kopiere config.example.toml nach config.toml und trage URL, Org, Bucket und Token ein – "
    "oder nutze --logs ORDNER für die Auswertung ohne Datenbank.":
        "No config.toml found. Copy config.example.toml to config.toml and enter URL, org, bucket and token – "
        "or use --logs FOLDER to analyse log files without a database.",
    "fehlt unter [influxdb]:": "missing under [influxdb]:",
    "InfluxDB antwortet mit HTTP": "InfluxDB answered with HTTP",
    "InfluxDB nicht erreichbar": "InfluxDB not reachable",
    "Keine OMNT-Logdateien (*.txt, *.txt_1, *.lp) in": "No OMNT log files (*.txt, *.txt_1, *.lp) in",
    "Ordner nicht gefunden:": "Folder not found:",
    "Bitte einen Messtag, eine Messreihe oder einen Zeitraum (von/bis) angeben.":
        "Please give a measurement day, a series or a time range (from/to).",
    "Bitte nur einen Messtag angeben.": "Please give only one measurement day.",
    "Der Zeitraum ist leer: „bis“ liegt vor „von“ bzw. außerhalb des Messtags.":
        "The time range is empty: “to” is before “from” or outside the measurement day.",
    "Zeit nicht erkannt:": "Time not recognised:",
    "Beispiele:": "Examples:",
    "Nur Uhrzeit": "Only a time",
    "angegeben – bitte mit Messtag kombinieren oder Datum mit angeben, z. B.":
        "given – please combine with a measurement day or include the date, e.g.",
    "Datum nicht erkannt:": "Date not recognised:",
    "Was soll ausgewertet werden?": "What should be analysed?",
    "ein Messtag, z. B. 17.11.2026, heute, gestern": "a measurement day, e.g. 17.11.2026, heute (today), gestern (yesterday)",
    "der exakte Name einer Messreihe (measurement_name), mehrere mit Komma getrennt":
        "the exact name of a series (measurement_name), several separated by commas",
    "? zeigt die Messreihen der letzten 30 Tage": "? lists the series of the last 30 days",
    "Eingabe": "Input",
    "(keine)": "(none)",
    "--list --days 365": "--list --days 365",
    "Nur Python-Standardbibliothek": "Python standard library only",
    "Ungültige Anfrage": "Invalid request",
    "Keine Datenquelle eingerichtet.": "No data source set up.",
    "Rastergröße bitte als Zahl in Metern angeben.": "Please give the raster size as a number in metres.",
    "Rastergröße ≥ 0 m angeben (0 = aus).": "Raster size must be ≥ 0 m (0 = off).",
    "--segment ≥ 0 und --segment-min-n ≥ 1 angeben.": "Use --segment ≥ 0 and --segment-min-n ≥ 1.",
    "Oberfläche": "UI", "Beenden: im Browser auf „Beenden“ klicken oder hier Ctrl+C.":
        "Quit: click “Quit” in the browser or press Ctrl+C here.",
    "Oberfläche beendet.": "UI stopped.",
    "vs.": "vs.", "über": "over",
    # argparse
    "Statistische Auswertung von OMNT-Messungen – nach Messtag oder nach Messreihe (measurement_name).":
        "Statistical analysis of OMNT measurements – by measurement day or by series (measurement_name).",
    "Messtag (2026-11-17, 17.11.2026, heute, gestern) und/oder exakte Namen von Messreihen":
        "measurement day (2026-11-17, 17.11.2026, heute, gestern) and/or exact series names",
    "grafische Oberfläche im Browser starten": "start the browser UI",
    "Messreihe (measurement_name); mehrfach möglich": "series (measurement_name); repeatable",
    "vorhandene Messreihen auflisten (am angegebenen Tag, sonst der letzten 30 Tage)":
        "list available series (on the given day, otherwise of the last 30 days)",
    "Zeitraum für --list ohne Tag (Standard 30)": "time span for --list without a day (default 30)",
    "Ordner mit OMNT-Logdateien statt InfluxDB": "folder with OMNT log files instead of InfluxDB",
    "config.toml (Standard: neben dem Skript)": "config.toml (default: next to the script)",
    "nur Daten ab dieser Zeit: 16:30 (mit Messtag) oder 18.11.2026 16:30 / 2026-11-18 16:30":
        "only data from this time: 16:30 (with a day) or 18.11.2026 16:30 / 2026-11-18 16:30",
    "nur Daten bis zu dieser Zeit (Format wie --from)": "only data up to this time (format as --from)",
    "nur dieses Gerät": "only this device",
    "nur Messpunkte bei Fahrt (≥ 3,6 km/h)": "only points while moving (≥ 3.6 km/h)",
    "Ausgabeordner (Standard: ./reports)": "output folder (default: ./reports)",
    "ohne Karte (Bericht funktioniert dann offline)": "no map (report then works offline)",
    "Bericht bzw. Oberfläche nicht automatisch öffnen": "do not open report or UI automatically",
    "Kantenlänge der festen Rasterzellen (UTM 32N) in m für den ortsbezogenen Vergleich (Standard 500, 0 = aus)":
        "edge length of the fixed raster cells (UTM 32N) in m for location-based comparison (default 500, 0 = off)",
    "Referenz-Messreihe: Vergleichsbasis und Reihenfolge der Zellen (Standard: längste Strecke)":
        "reference series: comparison baseline and cell order (default: longest route)",
    "Mindestanzahl Werte je Zelle für Profil und Vergleich (Standard 5)":
        "minimum values per cell for profile and comparison (default 5)",
    "Port der Oberfläche (Standard 8765)": "port of the UI (default 8765)",
    "Sprache der Ausgaben: de oder en": "output language: de or en",
    "Messreihen der letzten": "Series of the last", "Messreihen am": "Series on", "am": "on",
    # ---------------------------------------------------------------- Oberfläche (gui.py)
    "Beenden": "Quit", "InfluxDB (aus config.toml)": "InfluxDB (from config.toml)",
    "Ordner mit OMNT-Logdateien:": "Folder with OMNT log files:", "Übernehmen": "Apply",
    "Zeitraum": "Time range", "Messtag": "Day", "letzte 7 Tage": "last 7 days", "letzte 30 Tage": "last 30 days",
    "letzte 90 Tage": "last 90 days", "letztes Jahr": "last year", "alle": "all",
    "Messreihen laden": "Load series",
    "Zeitfenster (optional) – grenzt Liste und Auswertung ein:": "Time window (optional) – limits list and analysis:",
    "von": "from", "bis": "to", "leeren": "clear",
    "Filtern …": "Filter …", "keine": "none", "Noch nichts geladen.": "Nothing loaded yet.",
    "Oder exakte Namen eingeben (Komma oder neue Zeile):": "Or enter exact names (comma or new line):",
    "nur Daten dieses Messtags": "only data of this day",
    "Ohne Auswahl wird der ganze Messtag ausgewertet.": "Without a selection the whole day is analysed.",
    "Optionen": "Options",
    "nur während der Fahrt (≥ 3,6 km/h)": "only while moving (≥ 3.6 km/h)",
    "Festes Raster auf der Karte (UTM 32N): Messwerte je Zelle zusammenfassen und Messreihen am selben Ort vergleichen (0 = aus)":
        "Fixed grid on the map (UTM 32N): summarise values per cell and compare series at the same place (0 = off)",
    "automatisch (längste Strecke)": "automatic (longest route)",
    "Auswerten": "Analyse", "Frühere Berichte": "Previous reports", "Kein Bericht geöffnet": "No report open",
    "Im neuen Tab öffnen": "Open in new tab",
    "Messreihen auswählen oder einen Messtag wählen und auf „Auswerten“ klicken.":
        "Select series or a day and click “Analyse”.",
    "Der Bericht erscheint hier und wird zusätzlich im Ordner reports gespeichert.":
        "The report appears here and is also saved in the reports folder.",
    "keine Datenquelle": "no data source", "Datenquelle fehlt.": "Data source missing.",
    "Alternativ oben unter „Quelle“ einen Ordner mit Logdateien angeben.":
        "Alternatively choose a folder with log files under “Source” above.",
    "lade Messreihen …": "loading series …", "Kein Treffer für den Filter.": "No match for the filter.",
    "Keine Messreihen in diesem Zeitraum.": "No series in this time range.",
    "ausgewählt": "selected",
    "Bericht als PDF mit Karte (A4 quer)": "Report as PDF with maps (A4 landscape)",
    "Übersicht, Kennzahlen, Klassen, CDF, Ereignisse": "Overview, statistics, classes, CDF, events",
    "Kennzahlen als CSV": "Statistics as CSV",
    "Stützpunkte der Verteilungskurven für eigene Diagramme": "Points of the distribution curves for your own charts",
    "Median, Quartile und n je Rasterzelle und Messreihe, darunter der Vergleich mit der Referenz":
        "Median, quartiles and n per raster cell and series, followed by the comparison with the reference",
    "Diagramme (ZIP)": "Charts (ZIP)",
    "alle CDF- und Rasterdiagramme einzeln als SVG und PDF (für LaTeX)":
        "all CDF and raster charts as separate SVG and PDF (for LaTeX)",
    "Bitte Messreihen auswählen, Namen eingeben, einen Messtag oder ein Zeitfenster wählen.":
        "Please select series, enter names, or choose a day or a time window.",
    "werte aus … (große Messreihen dauern etwas)": "analysing … (large series take a while)",
    "Fertig:": "Done:", "keine Daten im Zeitfenster (läuft": "no data in the time window (runs",
    "Name übernommen – jetzt erneut auswerten.": "Name taken over – now analyse again.",
    "noch keine": "none yet",
    "OMNT Report ist beendet. Du kannst dieses Fenster schließen.": "OMNT Report has stopped. You can close this window.",
    "Raster-CSV": "Raster CSV", "CDF-CSV": "CDF CSV", "Diagramme": "Charts",
    "Sprache": "Language",
    "Kein Treffer": "No match",
    "ja": "yes",
    "Netzwerk bzw. VPN prüfen oder --logs ORDNER nutzen.": "Check network or VPN, or use --logs FOLDER.",
    "aus Logdateien": "from log files", "aus InfluxDB": "from InfluxDB",
    "TAG_ODER_NAME": "DAY_OR_NAME", "ZEIT": "TIME", "ORDNER": "FOLDER",
    "Vergleich:": "Comparison:", "OpenStreetMap-Mitwirkende": "OpenStreetMap contributors",
    "Netzwechsel / Abbruch": "Network change / drop", "Abbruch": "drop",
    "Quartile aller Zellen": "quartiles of all cells", "sonst Quartile aller Zellen": "otherwise quartiles of all cells",
    "5G-Messwerte an": "5G values at", "mit n": "with n", "davon": "of which",
    "Wilcoxon-Vorzeichen-Rang-Test": "Wilcoxon signed-rank test", "ab 6 Zellen": "from 6 cells",
    "Unterschied vermutlich nicht zufällig": "difference probably not random",
    "nicht verfügbar": "not available", "Messwert": "value",
}

_WORD = r"[0-9A-Za-zÄÖÜäöüß]"
_rx = None
_map: dict = {}


def _build():
    global _rx, _map
    import html as _html
    variants = dict(PHRASES)
    for de, en in PHRASES.items():          # im HTML stehen <, >, & als Entitäten
        for q in (False, True):
            e_de = _html.escape(de, quote=q)
            if e_de != de:
                variants.setdefault(e_de, _html.escape(en, quote=q))
    items = sorted(variants.items(), key=lambda kv: -len(kv[0]))
    pats = []
    for de, en in items:
        if de == en:
            continue
        key = re.sub(r"\s+", " ", de.strip())
        _map[key] = en
        body = r"\s+".join(re.escape(w) for w in key.split(" "))
        pre = rf"(?<!{_WORD})" if re.match(_WORD, key[0]) else ""
        post = rf"(?!{_WORD})" if re.match(_WORD, key[-1]) else ""
        pats.append(pre + body + post)
    _rx = re.compile("|".join(pats))


def tr(s, lang: str | None = None):
    """Text in die aktuelle Sprache übersetzen (Deutsch = unverändert)."""
    if not isinstance(s, str) or (lang or get_lang()) == "de" or not s:
        return s
    if _rx is None:
        _build()
    out = _rx.sub(lambda m: _map[re.sub(r"\s+", " ", m.group(0))], s)
    return re.sub(r"(\d) from (\d)", r"\1 of \2", out)      # „392 von 691“ → „392 of 691“


def tr_cell(s):
    """Wie tr, aber Namen (ohne Leerzeichen, mit Ziffer/-/_) bleiben unverändert – z. B. Messreihen, Geräte."""
    if not isinstance(s, str):
        return s
    if _rx is None:
        _build()
    if " " not in s and re.search(r"[0-9_\-]", s) and s not in _map:
        return s
    return tr(s)


def tr_obj(o, skip=("run", "device", "url", "html_url", "csv_url", "cdf_url", "name", "logs", "out", "path",
                     "suggestions", "outside", "missing", "runs")):
    """JSON-Antwort der Oberfläche übersetzen (Schlüssel bleiben, Werte außer Namen/URLs werden übersetzt)."""
    if get_lang() == "de":
        return o
    if isinstance(o, dict):
        return {(k if k in skip else tr(k)): (v if k in skip else tr_obj(v, skip)) for k, v in o.items()}
    if isinstance(o, list):
        return [tr_obj(x, skip) for x in o]
    return tr(o) if isinstance(o, str) else o


class TrStream(io.TextIOBase):
    """stdout/stderr-Hülle, die Konsolentexte übersetzt."""

    def __init__(self, inner):
        self.inner = inner

    def write(self, s):
        return self.inner.write(tr(s))

    def flush(self):
        self.inner.flush()

    @property
    def encoding(self):
        return getattr(self.inner, "encoding", "utf-8")
