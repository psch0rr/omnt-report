# OMNT Report – Auswertung und Methodik

Ergänzung zur [README](README.md) (Start, Optionen). Hier steht ausführlich, **was** der Bericht enthält, **welche Dateien** er schreibt und **wie** gerechnet wird – damit die Zahlen nachvollziehbar und zitierbar sind.

## Inhalt des Berichts

**Schwerpunkt ist 5G.** Der Bericht ist überall gleich gegliedert: zuerst **5G NR** (5G-Zeitanteil, SS-RSRP/SS-SINR/SS-RSRQ, Klassen, CDFs), dann **Durchsatz und Latenz** (auch getrennt nach „5G verbunden“ / „nur LTE“ zum Messzeitpunkt), zuletzt **4G LTE** in einem eigenen Abschnitt. Das gilt für jede Messreihe, den Vergleich der Messreihen, die Rasterzellen und das PDF.

**Sprache:** Bericht, PDF, Excel, CSV, Diagramme, Oberfläche und Konsole gibt es auf Deutsch und Englisch (`--lang de|en`, Umschalter DE/EN in der Oberfläche; die Sprache der Oberfläche ist auch die Sprache der Berichte, die dort erzeugt werden). Englische Fassung dieses Dokuments: [ANALYSIS.md](ANALYSIS.md). Englische Berichte bekommen die Endung `_en`. Gerechnet wird in beiden Sprachen identisch; übersetzt werden nur die fertigen Texte (`i18n.py`).

Ausgewertet wird ein **Messtag**, eine oder mehrere **Messreihen** (`measurement_name`) und/oder ein **Zeitfenster**. Je Messreihe und Gerät enthält der Bericht:

- Kennzahlen mit **Median, Mittelwert, P5/P25/P75/P95, Min/Max, Standardabweichung** und **Ausreißern** (Tukey: außerhalb Q1 − 1,5·IQR bzw. Q3 + 1,5·IQR)
- **95-%-Konfidenzintervalle** für Median und Mittelwert, mit Berücksichtigung der Autokorrelation
- **Verteilungskurven (CDF)** je Messreihe und als Vergleich mehrerer Messreihen
- **Klassenanteile** für SS-RSRP/SS-SINR/SS-RSRQ (5G) und RSRP/SINR/RSRQ (LTE)
- **Rasterzellen:** ortsbezogener Vergleich mehrerer Fahrten auf einem festen Raster (UTM 32N, Standard 500 m × 500 m)
- **Netz und Roaming:** Netzbetreiber, Roaming-Anteil, Netzwechsel mit Ort, Land der Zelle, Technik (LTE / 5G NSA / 5G SA), Bänder, Zellwechsel je km
- **Verbindung:** Abbrüche der Datenverbindung mit Dauer und Ort, Lücken im Log
- **Dienstqualität:** Ping-RTT und geschätzter Verlust, iPerf3 je Test und Richtung (Durchsatz, Jitter, Verlust)
- **Karte** der Strecke, eingefärbt nach SS-RSRP (5G), wo ein 5G-Wert vorliegt, sonst nach RSRP (LTE), mit Netzwechseln und Abbrüchen

## Exporte

Jede Auswertung schreibt in `reports/` (Dateiname nach Tag bzw. Messreihe, z. B. `omnt-report_drive-01…`):

| Datei | Inhalt | Wofür |
| --- | --- | --- |
| `….html` | interaktiver Bericht mit OpenStreetMap-Karte, Tooltips | ansehen, per Mail teilen (eine Datei) |
| `….pdf` | Bericht A4 quer: Übersicht, CDF-Vergleich, Rasterzellen (je Messgröße und Messreihe eine Karte mit Zellnummern und Legende, Vergleich, Profile, Tabellen), je Messreihe Fakten, **Karte als Bild**, Kennzahlen, Klassen, CDFs, Ereignisse, Hinweise | archivieren, drucken, weitergeben |
| `….xlsx` | Excel mit den Blättern **Übersicht**, **Kennzahlen**, **Klassen**, **CDF**, **Ereignisse**, **Raster**, **Rastervergleich** – Zahlen als Zahlen, Zeiten als Datum, Kopfzeile fixiert, Filter aktiv | eigene Auswertungen, Pivot, Diagramme in Excel/Numbers |
| `….csv` | Kennzahlen (wie Blatt „Kennzahlen“) | Python, R, Skripte |
| `…_cdf.csv` | CDF-Stützpunkte (wie Blatt „CDF“) | eigene Diagramme, pgfplots |
| `…_raster.csv` | Median, Quartile, n je Rasterzelle und Messreihe (wie Blatt „Raster“), darunter der Vergleich | Auswertung nach Ort, GIS (Zellkennung, UTM-Ecke, Mittelpunkt) |
| `…_diagramme/` | jedes CDF-Diagramm und jedes Rasterprofil (`raster_<messgröße>`) einzeln als **`.pdf`** (Vektor) und **`.svg`** | Paper, Präsentationen |
| `…_diagramme.zip` | derselbe Ordner gezippt | Download aus der Oberfläche |

In der Oberfläche stehen nach „Auswerten“ oben rechts die Knöpfe **PDF**, **Excel**, **CSV**, **CDF-CSV** und **Diagramme (ZIP)** – auch für frühere Berichte.

**Diagramme in LaTeX:**

```latex
\begin{figure}[t]\centering
  \includegraphics[width=\linewidth]{omnt-report_…_diagramme/vergleich_lte-rsrp.pdf}
  \caption{CDF des LTE-RSRP je Messreihe.}
\end{figure}
```

Die Diagramme heißen `vergleich_<messgröße>` (bei mehreren Messreihen) bzw. `<messreihe>_<gerät>_<diagramm>`; die Diagramm-PDFs sind 400 pt breit und skalieren verlustfrei. Sie verwenden Helvetica, **nicht eingebettet** (Standardschrift, wird überall angezeigt). Verlangt ein Verlag eingebettete Schriften (z. B. IEEE PDF eXpress), entweder die Diagramme mit pgfplots aus der `_cdf.csv` neu zeichnen (passt dann auch zur Schrift des Papers) oder die PDF einmal durch Ghostscript schicken: `gs -o out.pdf -sDEVICE=pdfwrite -dEmbedAllFonts=true -dPDFSETTINGS=/prepress in.pdf`. Der Titel steht im Diagramm; in LaTeX lässt er sich mit `\includegraphics[trim=0 0 0 14pt, clip, …]` abschneiden.

**Karte im PDF:** Die Kartenkacheln kommen von OpenStreetMap und werden in `~/.cache/omnt-report/tiles` 30 Tage zwischengespeichert (schont die OSM-Server, die nur maßvolle Nutzung erlauben). Ohne Internet und ohne passende Kacheln im Cache zeigt das PDF die Strecke ohne Hintergrund und vermerkt das unter „Hinweise“. `--no-map` (bzw. „Karte“ abwählen) lässt die Kacheln ganz weg. Anderer Kachelserver: Umgebungsvariable `OMNT_REPORT_TILE_URL`, z. B. `https://tiles.example.org/{z}/{x}/{y}.png`.

**Excel:** Die Zellen enthalten echte Zahlen (Punkt bzw. Komma je nach Sprache von Excel, kein Import-Dialog nötig). Das Blatt „CDF“ hat 201 Zeilen je Messgröße und Messreihe; für ein CDF-Diagramm in Excel nach `Fahrt` und `Metrik` filtern und `Wert` (x) gegen `P` (y) als Punkt-Diagramm mit Linien zeichnen.

## Statistische Methodik

Dieses Kapitel beschreibt genau, wie OMNT Report rechnet, damit die Zahlen nachvollziehbar und zitierbar sind. Alle Formeln sind in `omnt_report.py` umgesetzt (Funktionen `describe`, `percentile`, `classify`, `analyze_group`).

### 1. Datengrundlage

- **Messpunkt:** ein Zeitstempel eines OMNT-Measurements. OMNT schreibt die meisten Measurements etwa einmal pro Sekunde; der Bericht zeigt das tatsächliche Intervall als „Messintervall Signal (Median)“.
- **Gruppierung:** Alle Auswertungen laufen je **Messreihe** (`measurement_name`) **und Gerät** (`device`). Wertest du einen Messtag aus, wird jede Messreihe dieses Tages getrennt ausgewertet.
- **Zeitraum:** Ein Messtag ist 00:00 bis 24:00 Uhr deutscher Zeit (Europe/Berlin). Eine Messreihe ohne Tag wird über ihren gesamten Zeitraum ausgewertet; mit Tag nur der Teil an diesem Tag. Ein Zeitfenster (von/bis) schränkt zusätzlich ein (Schnittmenge, „von“ inklusive, „bis“ exklusive). Alle Kennzahlen, Anteile und Ereignisse beziehen sich dann nur auf diesen Ausschnitt.
- **Quelle der Signalwerte:** RSRP, RSRQ und SINR stammen aus **`CellInformation`, und zwar von der registrierten Primärzelle** (`IsRegistered=true`, `CellConnectionStatus` = 1); 5G-Werte (SS-RSRP, SS-RSRQ, SS-SINR) von einer NR-Primärzelle (5G SA) oder NR-Zweitzelle (5G NSA), sofern Android dafür Werte liefert. **5G-Werte aus SignalStrength als Ergänzung:** Liefert `CellInformation` zu einem Zeitpunkt keinen 5G-Wert (bei NSA der Normalfall), wird der nächste **nicht eingefrorene** `SignalStrength`-Wert mit gültigem SS-RSRP genommen, wenn er höchstens 1,5 s entfernt ist und zu diesem Zeitpunkt laut `CellInformation` 5G verbunden war (meldet `CellInformation` nie eine NR-Zelle, genügt der `SignalStrength`-Wert). Der Bericht nennt unter „5G-Messwerte“, wie viele Werte aus welcher Quelle stammen. Hintergrund: Je nach Gerät und Messung lagen die 5G-Werte mal nur in `CellInformation`, mal nur in `SignalStrength`. Die Werte aus `SignalStrength` erscheinen zusätzlich für sich als „… (SignalStrength)“, nur aus nicht eingefrorenen Messpunkten (siehe Abschnitt 2). Grund: In Tests auf dem Pixel 8 (Android 16) hat `SignalStrength` neue Werte nur selten geliefert – bei gesperrtem Bildschirm praktisch nie, auch bei aktivem Bildschirm waren 75 % der Werte eingefroren –, während `CellInformation` sich in allen Fällen laufend aktualisiert hat. Enthält ein Log keine `CellInformation`, werden die nicht eingefrorenen `SignalStrength`-Werte als Hauptquelle verwendet; der Bericht nennt die Quelle unter „Quelle Signalwerte“. CQI gibt es nur in `SignalStrength`.
- **Gewichtung:** Kennzahlen und Klassenanteile zählen **je Messpunkt**, also praktisch je Sekunde. Abschnitte, in denen das Auto langsam fährt oder steht, gehen dadurch stärker ein als schnell durchfahrene. `--moving-only` bzw. „nur während der Fahrt“ entfernt Messpunkte mit weniger als 3,6 km/h (1 m/s).

### 2. Datenbereinigung

Vor jeder Rechnung werden Werte entfernt, die keine Messung sind:

| Regel | Begründung |
| --- | --- |
| `2147483647`, `-2147483648` und `9223372036854775807` | So meldet Android „kein Wert verfügbar“ (Integer.MAX_VALUE/MIN_VALUE, Long.MAX_VALUE). Ungefiltert würden sie jeden Mittelwert unbrauchbar machen. |
| RSRP und SS-RSRP außerhalb −156 … −31 dBm | physikalisch bzw. nach 3GPP-Meldebereich nicht möglich |
| RSRQ und SS-RSRQ außerhalb −43 … 20 dB | wie oben |
| RSSNR und SS-SINR außerhalb −23 … 40 dB | wie oben |
| CQI außerhalb 0 … 15 | wie oben |
| GPS-Punkte mit Genauigkeit > 20 m | nur für Strecke und Karte ausgeschlossen, die Signalwerte bleiben |

Die Zahl entfernter Werte steht im Bericht im Tooltip der Ausreißer-Spalte („… ungültige Werte entfernt“).

**Eingefrorene SignalStrength-Werte:** Android meldet `SignalStrength` nur bei Änderungen und unter Umständen gar nicht (z. B. bei gesperrtem Bildschirm); OMNT schreibt dann den letzten bekannten Wert jede Sekunde weiter. Solche Werte sehen aus wie Messungen, sind aber keine. Regel: Bleiben **alle** Signalwerte (`RSRP, RSRQ, RSSNR, SSRSRP, SSRSRQ, SSSINR, CQI`) länger als **30 s** exakt gleich, werden alle Messpunkte dieses Laufs außer dem ersten verworfen (der erste ist der Zeitpunkt, an dem der Wert tatsächlich gemeldet wurde). Bei echten Fahrten ändern sich die ganzzahligen Werte praktisch immer innerhalb weniger Sekunden. Der Anteil steht im Bericht unter „SignalStrength eingefroren“; ab 20 % erscheint zusätzlich ein Hinweis. Die Grenze steht in `FROZEN_S` am Anfang von `omnt_report.py`.

Zum Vergleich zeigt der Bericht „Zellwerte > 30 s unverändert“ für `CellInformation` (gleiche Zelle und gleiche Werte länger als 30 s). Diese Werte werden **nicht** verworfen, weil ein still stehendes Handy durchaus länger gleiche Zellwerte haben kann; ein hoher Anteil während der Fahrt wäre aber ein Warnzeichen.

**Zuordnung von GPS zu Messwerten** (für Karte, Netzwechsel-Orte und „nur während der Fahrt“): Zu jedem Messpunkt wird der zeitlich nächste GPS-Punkt gesucht, höchstens 5 s entfernt (bei Ereignissen 15 s). Ohne GPS-Punkt in diesem Fenster bleibt der Messpunkt ohne Ort; bei „nur während der Fahrt“ fällt er dann heraus.

### 3. Kennzahlen

Für jede Messgröße werden die bereinigten Werte x₁ … xₙ sortiert (x₍₁₎ ≤ … ≤ x₍ₙ₎).

| Kennzahl | Definition | Bedeutung |
| --- | --- | --- |
| n | Anzahl gültiger Messpunkte | Datenmenge; sagt wegen der Abhängigkeit der Werte wenig über die Genauigkeit (siehe Abschnitt 5) |
| Median | 50-%-Perzentil | „typischer“ Wert: die Hälfte der Zeit war es besser, die Hälfte schlechter. Robust gegen Ausreißer – **Hauptkennzahl** |
| Mittelwert | arithmetisches Mittel Σxᵢ/n | wird von Extremwerten gezogen; weicht er deutlich vom Median ab, ist die Verteilung schief |
| P5, P25, P75, P95 | Perzentile (siehe unten) | P5 bei RSRP/SINR/Durchsatz = „die schlechtesten 5 % der Zeit lagen darunter“; bei Ping-RTT ist P95 der kritische Wert (5 % der Pings langsamer) |
| Min, Max | kleinster bzw. größter Wert | einzelne Extremwerte, nur mit Vorsicht interpretieren |
| σ (Standardabweichung) | √(Σ(xᵢ − x̄)² / (n − 1)) | Streuung; Stichproben-Standardabweichung |
| IQR | P75 − P25 | Streuung der mittleren 50 %, robust |

**Perzentile** werden linear interpoliert (Methode „linear“, wie `numpy.percentile` und Excel `QUANTIL.INKL`): Für p in Prozent ist die Position k = (n − 1) · p/100 (0-basiert); der Wert ist x₍⌊k⌋₎ + (x₍⌊k⌋+1₎ − x₍⌊k⌋₎) · (k − ⌊k⌋).

**Wichtig bei Signalwerten:** Android liefert RSRP, RSRQ und SINR als ganze Zahlen. Perzentile und Median liegen deshalb oft genau auf ganzen Zahlen, und die CDF-Kurven sind treppenförmig.

### 4. Ausreißer

Ausreißer werden nach **Tukey** bestimmt: Ein Wert ist Ausreißer, wenn er unter Q1 − 1,5·IQR oder über Q3 + 1,5·IQR liegt (Q1 = P25, Q3 = P75). Der Bericht zeigt Anzahl unten (↓) und oben (↑), den Anteil in Prozent, und im Tooltip die Grenzen sowie die fünf extremsten Werte.

**Interpretation:** Ein Ausreißer ist **statistisch auffällig, nicht falsch**. Bei Mobilfunkmessungen sind das oft echte Ereignisse: Tunnel, Zellrand, Funkloch, eine Lastspitze beim Ping. Ungültige Werte sind schon in Abschnitt 2 entfernt. Viele Ausreißer (z. B. 20–30 %) deuten meist auf eine **zwei- oder mehrgipflige Verteilung** hin – etwa wenn die Fahrt teils nahe am Mast, teils weit entfernt verlief. Dann lohnt der Blick in die CDF und auf die Karte.

### 5. Konfidenzintervalle

Ein 95-%-Konfidenzintervall (KI) gibt an, wie genau der Median bzw. Mittelwert durch die Messung bestimmt ist.

**Das Problem:** Aufeinanderfolgende Messpunkte sind nicht unabhängig. Fährt das Auto durch ein Gebiet mit schlechtem Empfang, sind viele Sekunden hintereinander schlecht. Ein Standard-KI, das jeden Messpunkt als unabhängige Beobachtung zählt, wäre dadurch **viel zu schmal** und würde eine Genauigkeit vortäuschen, die es nicht gibt.

**Die Lösung – effektive Stichprobengröße:**

1. Aus der zeitlich geordneten Reihe wird die Autokorrelation erster Ordnung berechnet:
   ρ = Σᵢ (xᵢ − x̄)(xᵢ₊₁ − x̄) / Σᵢ (xᵢ − x̄)², begrenzt auf 0 … 0,99.
2. Die effektive Stichprobengröße nach der AR(1)-Näherung ist
   **n_eff = n · (1 − ρ) / (1 + ρ)**.
   Sie gibt an, wie vielen *unabhängigen* Messungen die Reihe ungefähr entspricht. Beispiel aus einer realen Fahrt: n = 684 RSRP-Werte, ρ = 0,95 → n_eff ≈ 17.
3. **KI des Medians** (verteilungsfrei, über Ordnungsstatistiken): Die Grenzen sind die sortierten Werte an den Rängen
   (n − 1)/2 ∓ 1,96 · n / (2 · √n_eff) (abgerundet bzw. aufgerundet, 0-basiert).
   Bei unabhängigen Daten (n_eff = n) ist das die bekannte Formel n/2 ∓ 1,96·√n/2.
4. **KI des Mittelwerts:** x̄ ∓ 1,96 · σ / √n_eff (steht im Tooltip).
5. Bei n_eff < 6 wird kein KI angegeben („–“): Es gibt zu wenig unabhängige Information.

Für Ausfallzeiten (Dauer der Verbindungsabbrüche) wird keine Abhängigkeit angenommen (n_eff = n), weil die einzelnen Abbrüche getrennte Ereignisse sind.

**Überprüfung:** In einer Simulation mit 300 Wiederholungen enthielt das KI den wahren Median bei unabhängigen Daten in 95 % der Fälle, bei stark abhängigen Daten (AR(1), ρ = 0,9) in 97 % – also wie gewünscht bzw. leicht vorsichtig.

**Wie man das KI liest:**
- Das KI beschreibt die Unsicherheit des Medians **dieser Messreihe**: Wie stark könnte der Median schwanken, wenn man unter denselben Bedingungen nochmal gemessen hätte? Es sagt nichts darüber, wie es an einem anderen Tag oder auf einer anderen Strecke aussieht.
- **Breite KIs sind bei Fahrten normal.** Signalwerte ändern sich langsam (ρ oft über 0,9), eine 15-Minuten-Fahrt enthält daher nur wenige Dutzend unabhängige Beobachtungen. Ein schmales KI bekommt man durch längere bzw. wiederholte Fahrten, nicht durch eine höhere Messrate.
- Das KI kann **unsymmetrisch** um den Median liegen, wenn die Verteilung schief oder mehrgipflig ist (z. B. RSRP −97 … −73 dBm bei Median −97).
- **Vergleich zweier Messreihen:** Überlappen sich die KIs nicht, ist der Unterschied der Mediane sehr wahrscheinlich echt. Überlappen sie sich, ist das **kein** Beweis für Gleichheit. Für eine belastbare Aussage braucht es einen statistischen Test – ortsbezogen gepaart über die Rasterzellen (Kapitel 12).
- **Grenzen der Methode:** Die AR(1)-Näherung erfasst nur die Abhängigkeit benachbarter Werte. Ändern sich die Bedingungen entlang der Strecke systematisch (Stadt → Land → Grenze), ist auch n_eff noch zu optimistisch. Die KIs sind deshalb als Untergrenze der tatsächlichen Unsicherheit zu verstehen.

Im Tooltip des KI stehen n_eff, n und ρ; in der CSV die Spalten `KI95_*`, `n_eff` und `Autokorrelation_rho1`.

### 6. Verteilungskurven (CDF)

Die **empirische Verteilungsfunktion** (CDF) zeigt für jeden Wert x den Anteil der Messpunkte, die kleiner oder gleich x sind: F(x) = P(X ≤ x). Sie wird über die Perzentile 0, 0,5, 1, …, 100 gezeichnet (201 Stützpunkte).

**So liest man sie:**
- Der x-Wert, bei dem die Kurve die gestrichelte Linie 0,5 schneidet, ist der **Median**.
- Bei 0,05 liest man P5 ab, bei 0,95 P95.
- **Kurve weiter rechts = höhere Werte.** Für RSRP, SINR, RSRQ und Durchsatz heißt das: besser. Für Ping-RTT: schlechter.
- **Steile Kurve** = Werte liegen eng beieinander (stabile Bedingungen). **Flache Kurve** = große Streuung.
- **Stufen oder Plateaus** zeigen Werte, die häufig vorkommen, z. B. lange Standzeit an einem Ort.
- Liegt eine Kurve **überall rechts** einer anderen, war diese Messreihe durchgehend besser (stochastische Dominanz). Kreuzen sich die Kurven, war mal die eine, mal die andere besser.

Die x-Achse reicht von P0,5 bis P99,5 aller gezeigten Kurven, damit einzelne Extremwerte das Diagramm nicht stauchen. Im Bericht gibt es CDFs je Messreihe (Signalpegel, Störabstand, Signalqualität, Ping, iPerf3) und bei mehreren Messreihen zusätzlich den Abschnitt **„Vergleich der Messreihen“** mit einer Kurve pro Messreihe. Die Legende nennt jeweils Median, 95-%-KI und n.

**Eigene Diagramme:** Die Datei `…_cdf.csv` enthält alle Stützpunkte (Spalten `Fahrt; Geraet; Metrik; Einheit; Perzentil; P; Wert`). Beispiel mit Python/matplotlib:

```python
import pandas as pd, matplotlib.pyplot as plt
d = pd.read_csv("reports/omnt-report_2026-11-17_cdf.csv", sep=";")
for (fahrt, metrik), g in d[d.Metrik == "RSRP LTE"].groupby(["Fahrt", "Metrik"]):
    plt.plot(g.Wert, g.P, drawstyle="steps-post", label=fahrt)
plt.xlabel("RSRP [dBm]"); plt.ylabel("P(X ≤ x)"); plt.legend(); plt.grid(alpha=.3); plt.show()
```

### 7. Klassenanteile

Anteil der Messpunkte je Klasse (je Messpunkt gezählt, nicht zeitgewichtet). **Bezugsgröße** sind nur die Messpunkte, an denen es für diese Größe einen gültigen Wert gibt; der Bericht nennt sie neben jeder Klasse („bezogen auf n von N Messpunkten (x %)“). Beispiel: „SS-RSRP 100 % sehr gut, bezogen auf 563 von 6005 Messpunkten (9 %)“ heißt, dass es nur in 9 % der Zeit überhaupt einen 5G-Wert gab – und dieser war sehr gut. Gibt es gar keinen Wert, steht dort „keine Messwerte“. Die Grenzen sind in der Praxis übliche Faustregeln, keine 3GPP-Definition:

| Größe | sehr gut | gut | mittel | schlecht |
| --- | --- | --- | --- | --- |
| RSRP / SS-RSRP | ≥ −80 dBm | −80 … −90 | −90 … −100 | < −100 |
| SINR / SS-SINR | > 20 dB | 13 … 20 | 0 … 13 | < 0 |
| RSRQ | ≥ −10 dB (gut) | – | −10 … −15 | < −15 |

Die Grenzen stehen in `CLASSES` am Anfang von `omnt_report.py` und lassen sich dort anpassen.

### 8. Zeitgewichtete Anteile

Netzbetreiber, Roaming, Technik, Land der Zelle und Bänder werden **zeitgewichtet** gezählt: Jeder Messpunkt i zählt mit der Zeit bis zum nächsten Punkt, wᵢ = min(tᵢ₊₁ − tᵢ, 30 s); der letzte Punkt zählt mit dem Median-Intervall. Anteil = Σ wᵢ (Kategorie) / Σ wᵢ. So verfälschen Messlücken oder unregelmäßige Intervalle die Anteile nicht; die Obergrenze von 30 s verhindert, dass eine lange Lücke einem einzigen Zustand zugeschlagen wird.

| Anteil | Regel |
| --- | --- |
| Netzbetreiber | `NetworkOperatorName` aus `NetworkInformation` |
| Roaming | `NetworkOperatorName` ≠ `SimOperatorName` (Groß-/Kleinschreibung egal) |
| Technik | je `CellInformation`-Zeitpunkt: Primärzelle NR → **5G SA**; Primärzelle LTE und zusätzlich eine NR-Zelle als Zweitzelle (`CellConnectionStatus` = 2, „SECONDARY“) → **5G NSA**; sonst **LTE**. Android meldet die NR-Zweitzelle bei NSA meist **ohne Messwerte** (SS-RSRP = „nicht verfügbar“). Dann zeigt der Bericht 5G NSA als Zeitanteil, aber keine 5G-Signalwerte, und weist unter „Hinweise“ darauf hin. |
| Land der Zelle | `MCC` der Primärzelle (`CellInformation`, `IsRegistered=true`, `CellConnectionStatus` = 1): 262 = DE, 208 = FR |
| Bänder | `Bands` der Primärzelle |

### 9. Ereignisse und abgeleitete Größen

| Größe | Berechnung |
| --- | --- |
| Netzwechsel | Wechsel von `NetworkOperatorName` zwischen zwei Messpunkten; Ort = nächster GPS-Punkt (± 15 s) |
| Abbruch der Datenverbindung | Zeitraum, in dem `DataState` ≠ 2 (2 = DATA_CONNECTED). Anzahl, Gesamtdauer, Kennzahlen der Dauer, Ort des Beginns |
| Zellwechsel | Wechsel des Tripels (Zelltyp, CI, PCI) der Primärzelle zwischen zwei Zeitpunkten; „je km“ = Anzahl / gefahrene Strecke (ab 0,5 km) |
| Lücken im Log | Abstand zweier `CellInformation`-Zeitpunkte (ohne CellInformation: `SignalStrength`) > max(5 s, 5 × Median-Intervall). Anzahl, Summe, längste Lücke |
| Strecke | Summe der Haversine-Abstände aufeinanderfolgender GPS-Punkte (Erdradius 6371 km). Nur Punkte mit Genauigkeit ≤ 20 m, Abstand ≤ 30 s, und nur Sprünge ≤ 70 m/s (≈ 250 km/h) |
| Stillstand | Anteil der GPS-Punkte mit `speed` < 1 m/s |
| Link-Bandbreite | `downSpeed_kbps`/`upSpeed_kbps` – **Schätzung von Android** (NetworkCapabilities), keine Messung des Verkehrs; negative Werte (−1 = unbekannt) werden entfernt |
| Datenverkehr | (Bytezähler₂ − Bytezähler₁) · 8 / Δt aus `MobileRxBytes`/`MobileTxBytes`, für Δt ≤ 30 s; Zählerrücksetzungen (negative Differenz) und Sprünge über 5000 Mbit/s (physikalisch unmöglich, z. B. nach Neustart der Schnittstelle) werden übersprungen. Zeigt, was tatsächlich übertragen wurde |
| Ping-Verlust | geschätzt: Zwischen zwei Antworten mit `icmp_seq` a und b gelten b − a − 1 Pings als verloren (für 1 < b − a < 10000; kleinere/negative Sprünge = neue Ping-Serie). Verlust = verloren / (empfangen + verloren). OMNT schreibt verlorene Pings nicht mit, daher nur eine Schätzung |
| iPerf3 | getrennt je Test (`run_uid`) und Richtung: `sender=true` = Upload (Handy sendet), `sender=false` = Download (Handy empfängt). Kennzahlen je Intervall-Messpunkt für Durchsatz, Jitter und Verlust |

**Hinweis zu iPerf3 mit UDP:** Liegt die Senderate (`bandwidth`, z. B. 500M) über der Kapazität der Strecke, verwirft das Netz den Überschuss. Der „Verlust“ misst dann die Überlast, nicht die Qualität der Verbindung. Der Bericht warnt, wenn der Median-Verlust über 20 % liegt. Aussagekräftig ist dann der **Durchsatz**; für den Paketverlust braucht es einen Lauf mit geringer Rate (z. B. UDP 10M).

### 10. Was die Auswertung nicht leistet

- **Gesamtkennzahlen nicht nach Strecke gewichtet:** Kennzahlen je Messreihe (Kapitel 3–8) zählen je Messpunkt (≈ je Sekunde), nicht je Kilometer. Ortsbezogen vergleichen die Rasterzellen (Kapitel 12).
- **Fahrten auf unterschiedlichen Strecken** sind nur dort vergleichbar, wo sie dieselben Rasterzellen durchfahren.
- **Statistische Tests** nur gepaart über Rasterzellen (Wilcoxon, Kapitel 12), nicht für die Gesamtverteilungen.
- **Keine Korrelationen**, z. B. Durchsatz gegen SINR.

### 11. Ausgabedateien

| Datei | Inhalt |
| --- | --- |
| `omnt-report_<Auswahl>.html` | Bericht mit Kennzahlen, Klassen, CDFs, Ereignissen, Karte |
| `omnt-report_<Auswahl>.csv` | eine Zeile je Messgröße und Messreihe: `Datum; Fahrt; Geraet; Bereich; Metrik; Einheit; n; Median; Mittel; P5; P25; P75; P95; Min; Max; Std; IQR; Ausreisser_unten; Ausreisser_oben; Ausreisser_pct; Grenze_unten; Grenze_oben; KI95_Median_unten; KI95_Median_oben; KI95_Mittel_unten; KI95_Mittel_oben; n_eff; Autokorrelation_rho1` |
| `omnt-report_<Auswahl>_cdf.csv` | CDF-Stützpunkte je Messgröße und Messreihe: `Fahrt; Geraet; Metrik; Einheit; Perzentil; P; Wert` |
| `omnt-report_<Auswahl>_raster.csv` | je Zelle, Messreihe und Messgröße: `Nr; Zelle; UTM32_E; UTM32_N; Breite_Mitte; Laenge_Mitte; km_Referenz; Messreihe; Geraet; Referenz; Metrik; Einheit; n; Median; P25; P75; Mittel; Min; Max; Anteil_5G_pct`; nach einer Leerzeile der Vergleich: `Messreihe; Geraet; Vergleichsbasis; Metrik; Einheit; Zellen; Delta_Median; Delta_Mittel; Delta_P25; Delta_P75; besser; schlechter; p_Wilcoxon` |
| `omnt-report_<Auswahl>.xlsx`, `.pdf`, `_diagramme/` | siehe [Exporte](#exporte) |

Dezimaltrennzeichen ist der Punkt, Feldtrenner das Semikolon. In Excel ggf. über *Daten → Aus Text/CSV* mit „Punkt als Dezimaltrennzeichen“ importieren.

Die Karte braucht Internet (OpenStreetMap). Offline zeigt der Bericht die Strecke ohne Hintergrundkarte.

### 12. Rasterzellen (ortsbezogener Vergleich auf festem Raster)

Wenige Fahrten mit unterschiedlicher Geschwindigkeit, Standzeiten und Abdeckung lassen sich über ihre Gesamtverteilungen kaum fair vergleichen: Eine Fahrt, die lange an einer guten Stelle steht, sieht besser aus. Deshalb werden die Messwerte **je Ort** zusammengefasst – auf einem **festen Raster**, das nicht von den Messungen abhängt.

**Raster.** Quadratische Zellen im UTM-Gitter **ETRS89 / UTM Zone 32N (EPSG:25832)**, dem amtlichen Koordinatensystem in Deutschland. Kantenlänge `--segment` (Standard **500 m**), Zellgrenzen auf vollen Vielfachen der Kantenlänge (Rechts-/Hochwert). Damit liegt dieselbe Stelle in jedem Bericht in derselben Zelle, unabhängig davon, welche Fahrten ausgewählt sind. Kennung einer Zelle ist die Südwestecke, z. B. `32N E354000 N5455000`; sie lässt sich in GIS-Programmen (QGIS) direkt wiederfinden. Raster verschiedener Kantenlänge passen ineinander, wenn die eine ein Vielfaches der anderen ist (250 / 500 / 1000 m). Zone 32 deckt 6°–12° Ost ab; außerhalb gilt das Raster weiter, die Zellen sind dann aber nicht mehr genau quadratisch (Hinweis im Bericht). Umrechnung WGS84 → UTM nach den Standardformeln (Krüger-Reihen, Genauigkeit im mm-Bereich).

**Zuordnung.** Jeder Messwert mit GPS-Position (nächster GPS-Punkt höchstens 5 s entfernt, Genauigkeit ≤ 20 m) fällt in genau eine Zelle. Zugeordnet werden die Signalwerte (5G und LTE wie in Kapitel 2), der 5G-Status, der gemessene Datenverkehr, iPerf3-Durchsatz je Richtung und Ping-RTT; mit `--moving-only` nur Punkte während der Fahrt. Hin- und Rückfahrt, mehrere Runden und Fahrten in Gegenrichtung landen in denselben Zellen.

**Kennzahlen je Zelle.** Je Zelle und Messreihe: n, Median, P25, P75, Mittel, Min, Max. Gegliedert wie der Bericht: **5G NR** (5G-Anteil, SS-RSRP, SS-SINR, SS-RSRQ), **Durchsatz und Latenz**, **4G LTE**. Der **5G-Anteil** ist der Anteil der Signal-Messpunkte in der Zelle, an denen 5G (SA oder NSA) verbunden war – er zeigt die 5G-Verfügbarkeit auch dort, wo Android keine 5G-Messwerte liefert. Der **Median** ist die maßgebliche Größe: robust gegen Standzeiten (viele Punkte an einer Stelle zählen nur in ihrer Zelle) und gegen Ausreißer. Zellen mit weniger als `--segment-min-n` Werten (Standard 5) werden im Profil und im Vergleich ausgelassen und in den Tabellen grau bzw. mit * markiert.

**Reihenfolge und Referenz.** Ein Raster hat keine natürliche Reihenfolge. Für Profil und Tabellen werden die Zellen in der Reihenfolge nummeriert, in der die **Referenz-Messreihe** sie zum ersten Mal durchfährt (danach die übrigen Zellen in Fahrtreihenfolge der anderen Messreihen); „km Ref.“ ist die ungefähre Position auf der Referenzfahrt. Referenz ist `--segment-ref` bzw. die Messreihe mit der längsten Strecke. Die Referenz bestimmt nur Nummerierung und Vergleichsbasis, **nicht** die Einteilung.

**Vergleich.** Für jede Messreihe und Messgröße wird je Zelle die Differenz Δ = Median (Messreihe) − Median (Vergleichsbasis) gebildet. Vergleichsbasis ist die Referenz; hat sie für eine Messgröße keine Werte (z. B. keine 5G-Messwerte), die Messreihe mit den meisten Zellen mit Werten – die Spalte „gegen“ nennt sie. Gebildet wird Δ nur über Zellen, in denen beide mindestens `min_n` Werte haben (gepaarter Vergleich am selben Ort). Angegeben werden Median, Mittel und Quartile von Δ sowie die Zahl der Zellen, in denen die Messreihe besser bzw. schlechter ist (bei Ping ist kleiner besser). Der **Wilcoxon-Vorzeichen-Rang-Test** prüft, ob die Differenzen symmetrisch um 0 liegen (zweiseitig, Normalnäherung mit Bindungs- und Stetigkeitskorrektur, Nullen verworfen, ab 6 Differenzen ≠ 0). p < 0,05 heißt: Der Unterschied ist über die Zellen hinweg vermutlich nicht zufällig.

**Annahmen und Grenzen.**
- Der Test behandelt die Zellen als unabhängig. Benachbarte Zellen hängen aber zusammen (gleiche Funkzelle, gleiche Umgebung); bei kleinen Zellen ist p deshalb zu optimistisch. Größere Zellen mindern das, ergeben aber weniger Paare.
- Eine Straße schneidet eine Zelle oft nur an einer Ecke: Solche Zellen haben wenige Werte und fallen unter `min_n`. Bei 500 m und 50 km/h liegen auf einer Zelle je nach Durchfahrt etwa 10–50 Werte.
- Unterschiede zwischen Messreihen enthalten alles, was sich zwischen den Fahrten unterscheidet: Tageszeit, Netzlast, Gerät, Fahrtrichtung, Zellwahl. Der Vergleich zeigt *ob* und *wo*, nicht *warum*.
- Die **Kantenlänge** ist ein Kompromiss: klein = feine Ortsauflösung, aber wenige Werte je Zelle und Messreihe und stärkere Abhängigkeit zwischen Nachbarn; groß = stabile Mediane, aber Unterschiede innerhalb der Zelle mitteln sich weg. Zum Abstimmen den Bericht mit mehreren Größen erzeugen (z. B. 250, 500, 1000 m) und schauen, ab wann die Profile stabil bleiben.
