# OMNT Report – Analysis and Methodology

Companion to the [README](README.md) (start, options). This document explains in detail **what** the report contains, **which files** it writes and **how** everything is computed – so that the numbers are traceable and citable. German version: [AUSWERTUNG.md](AUSWERTUNG.md).

## Report contents

**The focus is 5G.** The report has the same structure everywhere: first **5G NR** (5G time share, SS-RSRP/SS-SINR/SS-RSRQ, classes, CDFs), then **throughput and latency** (also split by "5G connected" / "LTE only" at the time of measurement), and finally **4G LTE** in a separate section. This applies to every series, the comparison of series, the raster cells and the PDF.

**Language:** report, PDF, Excel, CSV, charts, UI and console are available in German and English (`--lang de|en`, DE/EN switch in the UI; the language of the UI is also the language of the reports created from it). English reports get the suffix `_en`. The computation is identical in both languages; only the finished texts are translated (`i18n.py`).

The analysis covers a **measurement day**, one or more **series** (`measurement_name`) and/or a **time window**. Per series and device the report contains:

- statistics with **median, mean, P5/P25/P75/P95, min/max, standard deviation** and **outliers** (Tukey: outside Q1 − 1.5·IQR or Q3 + 1.5·IQR)
- **95 % confidence intervals** for median and mean, taking autocorrelation into account
- **distribution curves (CDF)** per series and as a comparison of several series
- **class shares** for SS-RSRP/SS-SINR/SS-RSRQ (5G) and RSRP/SINR/RSRQ (LTE)
- **raster cells:** location-based comparison of several drives on a fixed grid (UTM 32N, 500 m × 500 m by default)
- **network and roaming:** operator, roaming share, network changes with location, country of the cell, technology (LTE / 5G NSA / 5G SA), bands, cell changes per km
- **connection:** data connection drops with duration and location, gaps in the log
- **service quality:** ping RTT and estimated loss, iPerf3 per test and direction (throughput, jitter, loss)
- **map** of the route, coloured by SS-RSRP (5G) where a 5G value exists, otherwise by RSRP (LTE), with network changes and drops

## Exports

Every analysis writes to `reports/` (file name after day or series, e.g. `omnt-report_drive-01…`; English: `…_en`):

| File | Content | Use |
| --- | --- | --- |
| `….html` | interactive report with OpenStreetMap map and tooltips | view, share by e-mail (single file) |
| `….pdf` | report A4 landscape: overview, CDF comparison, raster cells (one map per metric and series with cell numbers and legend, comparison, profiles, tables), per series facts, **map as image**, statistics, classes, CDFs, events, notes | archive, print, pass on |
| `….xlsx` | Excel workbook with the sheets **Overview**, **Statistics**, **Classes**, **CDF**, **Events**, **Raster**, **Raster comparison** – numbers as numbers, times as dates, header row frozen, filters active | own analyses, pivot tables, charts in Excel/Numbers |
| `….csv` | statistics (like sheet "Statistics") | Python, R, scripts |
| `…_cdf.csv` | CDF points (like sheet "CDF") | own charts, pgfplots |
| `…_raster.csv` | median, quartiles and n per raster cell and series (like sheet "Raster"), followed by the comparison | analysis by location, GIS (cell ID, UTM corner, centre) |
| `…_diagramme/` | every CDF chart and every raster profile (`raster_<metric>`) as separate **`.pdf`** (vector) and **`.svg`** | papers, presentations |
| `…_diagramme.zip` | the same folder zipped | download from the UI |

After "Analyse" the UI shows buttons for **PDF**, **Excel**, **CSV**, **CDF CSV**, **Raster CSV** and **Charts (ZIP)** – also for earlier reports.

**Charts in LaTeX:**

```latex
\begin{figure}[t]\centering
  \includegraphics[width=\linewidth]{omnt-report_…_diagramme/vergleich_lte-rsrp.pdf}
  \caption{CDF of LTE RSRP per series.}
\end{figure}
```

Chart files are named `vergleich_<metric>` (comparison of several series) or `<series>_<device>_<chart>`; the chart PDFs are 400 pt wide and scale without loss. They use Helvetica, **not embedded** (standard font, displayed everywhere). If a publisher requires embedded fonts (e.g. IEEE PDF eXpress), either redraw the charts with pgfplots from the `_cdf.csv` (this also matches the font of the paper) or run the PDF through Ghostscript once: `gs -o out.pdf -sDEVICE=pdfwrite -dEmbedAllFonts=true -dPDFSETTINGS=/prepress in.pdf`. The title is part of the chart; in LaTeX it can be cut off with `\includegraphics[trim=0 0 0 14pt, clip, …]`.

**Maps in the PDF:** map tiles come from OpenStreetMap and are cached for 30 days in `~/.cache/omnt-report/tiles` (OSM only allows moderate use). Without internet and without suitable cached tiles the PDF shows the route without background and says so under "Notes". `--no-map` (or unticking "Map") leaves out the tiles completely. Other tile server: environment variable `OMNT_REPORT_TILE_URL`, e.g. `https://tiles.example.org/{z}/{x}/{y}.png`.

**Excel:** cells contain real numbers (decimal point or comma according to the language of Excel, no import dialogue needed). The sheet "CDF" has 201 rows per metric and series; for a CDF chart in Excel filter by series and metric and plot value (x) against `P` (y) as a scatter chart with lines.

## Statistical methodology

This chapter describes exactly how OMNT Report computes, so that the numbers are traceable and citable. All formulas are implemented in `omnt_report.py` (functions `describe`, `percentile`, `classify`, `analyze_group`) and `segments.py` (raster cells).

### 1. Data basis

- **Measurement point:** one time stamp of an OMNT measurement. OMNT writes most measurements about once per second; the report shows the actual interval as "Signal interval (median)".
- **Grouping:** all analyses run per **series** (`measurement_name`) **and device** (`device`). If you analyse a measurement day, every series of that day is analysed separately.
- **Time range:** a measurement day is 00:00 to 24:00 German time (Europe/Berlin). A series without a day is analysed over its whole duration; with a day only the part on that day. A time window (from/to) restricts further (intersection, "from" inclusive, "to" exclusive). All statistics, shares and events then refer to this section only.
- **Source of signal values:** RSRP, RSRQ and SINR come from **`CellInformation`, namely from the registered primary cell** (`IsRegistered=true`, `CellConnectionStatus` = 1); 5G values (SS-RSRP, SS-RSRQ, SS-SINR) from an NR primary cell (5G SA) or NR secondary cell (5G NSA), if Android delivers values for it. **5G values from SignalStrength as a supplement:** if `CellInformation` has no 5G value at a point in time (the normal case with NSA), the nearest **non-frozen** `SignalStrength` value with a valid SS-RSRP is used, if it is at most 1.5 s away and 5G was connected at that time according to `CellInformation` (if `CellInformation` never reports an NR cell, the `SignalStrength` value is sufficient). The report states under "5G values" how many values come from which source. Background: depending on device and measurement the 5G values were sometimes only in `CellInformation`, sometimes only in `SignalStrength`. The `SignalStrength` values are also shown on their own as "… (SignalStrength)", only from non-frozen points (see section 2). Reason: in tests on a Pixel 8 (Android 16) `SignalStrength` delivered new values only rarely – practically never with a locked screen, and even with an active screen 75 % of the values were frozen – while `CellInformation` was updated continuously in all cases. If a log contains no `CellInformation`, the non-frozen `SignalStrength` values are the main source; the report names the source under "Source of signal values". CQI exists only in `SignalStrength`.
- **Weighting:** statistics and class shares count **per measurement point**, i.e. practically per second. Sections where the car drives slowly or stands therefore weigh more than sections passed quickly. `--moving-only` or "only while moving" removes points below 3.6 km/h (1 m/s).

### 2. Data cleaning

Before any computation, values that are not measurements are removed:

| Rule | Reason |
| --- | --- |
| `2147483647`, `-2147483648` and `9223372036854775807` | Android's way of reporting "no value available" (Integer.MAX_VALUE/MIN_VALUE, Long.MAX_VALUE). Unfiltered they would make every mean useless. |
| RSRP and SS-RSRP outside −156 … −31 dBm | physically or according to the 3GPP reporting range impossible |
| RSRQ and SS-RSRQ outside −43 … 20 dB | as above |
| RSSNR and SS-SINR outside −23 … 40 dB | as above |
| CQI outside 0 … 15 | as above |
| GPS points with accuracy > 20 m | excluded only for distance and map; signal values remain |

The number of removed values is shown in the tooltip of the outlier column ("… invalid values removed").

**Frozen SignalStrength values:** Android reports `SignalStrength` only on changes and sometimes not at all (e.g. with a locked screen); OMNT then keeps writing the last known value every second. Such values look like measurements but are not. Rule: if **all** signal values (`RSRP, RSRQ, RSSNR, SSRSRP, SSRSRQ, SSSINR, CQI`) stay exactly the same for more than **30 s**, all points of this run except the first are discarded (the first is the time at which the value was actually reported). On real drives the integer values practically always change within a few seconds. The share is shown in the report as "SignalStrength frozen"; from 20 % a note is added. The limit is `FROZEN_S` at the top of `omnt_report.py`.

For comparison the report shows "Cell values unchanged > 30 s" for `CellInformation` (same cell and same values for more than 30 s). These values are **not** discarded, because a phone standing still can well have the same cell values for longer; a high share while driving would be a warning sign.

**Assigning GPS to values** (for map, locations of network changes and "only while moving"): for every point the GPS point nearest in time is searched, at most 5 s away (15 s for events). Without a GPS point in this window the point has no location; with "only while moving" it is then dropped.

### 3. Statistics

For each metric the cleaned values x₁ … xₙ are sorted (x₍₁₎ ≤ … ≤ x₍ₙ₎).

| Statistic | Definition | Meaning |
| --- | --- | --- |
| n | number of valid points | amount of data; because the values depend on each other it says little about precision (see section 5) |
| Median | 50 % percentile | "typical" value: half of the time it was better, half worse. Robust against outliers – **main figure** |
| Mean | arithmetic mean Σxᵢ/n | pulled by extreme values; if it differs clearly from the median, the distribution is skewed |
| P5, P25, P75, P95 | percentiles (see below) | P5 for RSRP/SINR/throughput = "the worst 5 % of the time were below"; for ping RTT P95 is the critical value (5 % of pings slower) |
| Min, Max | smallest and largest value | single extreme values, interpret with care |
| σ (standard deviation) | √(Σ(xᵢ − x̄)² / (n − 1)) | spread; sample standard deviation |
| IQR | P75 − P25 | spread of the middle 50 %, robust |

**Percentiles** are linearly interpolated (method "linear", like `numpy.percentile` and Excel `PERCENTILE.INC`): for p in percent the position is k = (n − 1) · p/100 (0-based); the value is x₍⌊k⌋₎ + (x₍⌊k⌋+1₎ − x₍⌊k⌋₎) · (k − ⌊k⌋).

**Note on signal values:** Android delivers RSRP, RSRQ and SINR as integers. Percentiles and median therefore often lie exactly on integers, and the CDF curves are step-shaped.

### 4. Outliers

Outliers are determined after **Tukey**: a value is an outlier if it is below Q1 − 1.5·IQR or above Q3 + 1.5·IQR (Q1 = P25, Q3 = P75). The report shows the number below (↓) and above (↑), the share in percent, and in the tooltip the limits and the five most extreme values.

**Interpretation:** an outlier is **statistically conspicuous, not wrong**. In mobile measurements these are often real events: tunnel, cell edge, coverage gap, a load peak in the ping. Invalid values have already been removed in section 2. Many outliers (e.g. 20–30 %) usually indicate a **bi- or multimodal distribution** – for example when the drive was partly close to a site and partly far away. Then a look at the CDF and the map is worthwhile.

### 5. Confidence intervals

A 95 % confidence interval (CI) indicates how precisely the median or mean is determined by the measurement.

**The problem:** consecutive points are not independent. If the car drives through an area with poor coverage, many seconds in a row are poor. A standard CI that counts every point as an independent observation would be **far too narrow** and pretend a precision that does not exist.

**The solution – effective sample size:**

1. The lag-1 autocorrelation is computed from the time-ordered series:
   ρ = Σᵢ (xᵢ − x̄)(xᵢ₊₁ − x̄) / Σᵢ (xᵢ − x̄)², limited to 0 … 0.99.
2. The effective sample size according to the AR(1) approximation is
   **n_eff = n · (1 − ρ) / (1 + ρ)**.
   It states how many *independent* measurements the series roughly corresponds to. Example from a real drive: n = 684 RSRP values, ρ = 0.95 → n_eff ≈ 17.
3. **CI of the median** (distribution-free, from order statistics): the limits are the sorted values at the ranks
   (n − 1)/2 ∓ 1.96 · n / (2 · √n_eff) (rounded down or up, 0-based).
   For independent data (n_eff = n) this is the well-known formula n/2 ∓ 1.96·√n/2.
4. **CI of the mean:** x̄ ∓ 1.96 · σ / √n_eff (shown in the tooltip).
5. For n_eff < 6 no CI is given ("–"): there is too little independent information.

For outage durations (duration of connection drops) no dependence is assumed (n_eff = n), because the individual drops are separate events.

**Validation:** in a simulation with 300 repetitions the CI contained the true median in 95 % of the cases for independent data and in 97 % for strongly dependent data (AR(1), ρ = 0.9) – i.e. as intended or slightly conservative.

**How to read the CI:**
- The CI describes the uncertainty of the median **of this series**: how much could the median vary if one had measured again under the same conditions? It says nothing about another day or another route.
- **Wide CIs are normal for drives.** Signal values change slowly (ρ often above 0.9), so a 15-minute drive contains only a few dozen independent observations. A narrow CI comes from longer or repeated drives, not from a higher measurement rate.
- The CI can be **asymmetric** around the median if the distribution is skewed or multimodal (e.g. RSRP −97 … −73 dBm with a median of −97).
- **Comparing two series:** if the CIs do not overlap, the difference of the medians is very likely real. If they overlap, this is **no** proof of equality. A reliable statement needs a statistical test – location-based and paired over the raster cells (section 12).
- **Limits of the method:** the AR(1) approximation only captures the dependence of neighbouring values. If conditions change systematically along the route (city → countryside → border), n_eff is still too optimistic. The CIs should therefore be understood as a lower bound of the actual uncertainty.

The tooltip of the CI shows n_eff, n and ρ; the CSV has the columns `CI95_*`, `n_eff` and `Autocorrelation_rho1`.

### 6. Distribution curves (CDF)

The **empirical distribution function** (CDF) shows for every value x the share of points that are smaller than or equal to x: F(x) = P(X ≤ x). It is drawn over the percentiles 0, 0.5, 1, …, 100 (201 points).

**How to read it:**
- The x value at which the curve crosses the dashed line 0.5 is the **median**.
- At 0.05 you read P5, at 0.95 P95.
- **Curve further right = higher values.** For RSRP, SINR, RSRQ and throughput this means better; for ping RTT worse.
- **Steep curve** = values close together (stable conditions). **Flat curve** = large spread.
- **Steps or plateaus** show values that occur frequently, e.g. a long stop at one place.
- If one curve lies **everywhere to the right** of another, that series was better throughout (stochastic dominance). If the curves cross, sometimes one, sometimes the other was better.

The x axis spans P0.5 to P99.5 of all curves shown, so that single extreme values do not compress the chart. The report contains CDFs per series (signal level, SINR, signal quality, ping, iPerf3) and, for several series, the section **"Comparison of series"** with one curve per series. The legend states median, 95 % CI and n.

**Own charts:** the file `…_cdf.csv` contains all points (English columns `Series; Device; Metric; Unit; Percentile; P; Value`, German `Fahrt; Geraet; Metrik; Einheit; Perzentil; P; Wert`). Example with Python/matplotlib (English report):

```python
import pandas as pd, matplotlib.pyplot as plt
d = pd.read_csv("reports/omnt-report_2026-11-17_en_cdf.csv", sep=";")
for (series, metric), g in d[d.Metric == "RSRP LTE"].groupby(["Series", "Metric"]):
    plt.plot(g.Value, g.P, drawstyle="steps-post", label=series)
plt.xlabel("RSRP [dBm]"); plt.ylabel("P(X ≤ x)"); plt.legend(); plt.grid(alpha=.3); plt.show()
```

### 7. Class shares

Share of points per class (counted per point, not time-weighted). The **basis** are only the points with a valid value for this metric; the report states it next to every class ("relative to n of N measurement points (x %)"). Example: "SS-RSRP 100 % very good, relative to 563 of 6005 measurement points (9 %)" means that there was a 5G value in only 9 % of the time – and it was very good. If there is no value at all, it says "no values". The limits are rules of thumb common in practice, not a 3GPP definition:

| Metric | very good | good | medium | poor |
| --- | --- | --- | --- | --- |
| RSRP / SS-RSRP | ≥ −80 dBm | −80 … −90 | −90 … −100 | < −100 |
| SINR / SS-SINR | > 20 dB | 13 … 20 | 0 … 13 | < 0 |
| RSRQ / SS-RSRQ | ≥ −10 dB (good) | – | −10 … −15 | < −15 |

The limits are defined in `CLASSES` at the top of `omnt_report.py` and can be adjusted there.

### 8. Time-weighted shares

Operator, roaming, technology, country of the cell and bands are counted **time-weighted**: each point i counts with the time to the next point, wᵢ = min(tᵢ₊₁ − tᵢ, 30 s); the last point counts with the median interval. Share = Σ wᵢ (category) / Σ wᵢ. This way gaps or irregular intervals do not distort the shares; the upper limit of 30 s prevents a long gap from being attributed to a single state.

| Share | Rule |
| --- | --- |
| Operator | `NetworkOperatorName` from `NetworkInformation` |
| Roaming | `NetworkOperatorName` ≠ `SimOperatorName` (case-insensitive) |
| Technology | per `CellInformation` time stamp: primary cell NR → **5G SA**; primary cell LTE plus an NR cell as secondary cell (`CellConnectionStatus` = 2, "SECONDARY") → **5G NSA**; otherwise **LTE**. With NSA Android usually reports the NR secondary cell **without values** (SS-RSRP = "not available"). The report then shows 5G NSA as a time share but no 5G signal values, and adds a note. |
| Country of the cell | `MCC` of the primary cell (`CellInformation`, `IsRegistered=true`, `CellConnectionStatus` = 1), e.g. 262 = DE, 208 = FR |
| Bands | `Bands` of the primary cell |

### 9. Events and derived quantities

| Quantity | Computation |
| --- | --- |
| Network change | change of `NetworkOperatorName` between two points; location = nearest GPS point (± 15 s) |
| Data connection drop | period in which `DataState` ≠ 2 (2 = DATA_CONNECTED). Number, total duration, statistics of the duration, location of the start |
| Cell change | change of the triple (cell type, CI, PCI) of the primary cell between two time stamps; "per km" = number / distance driven (from 0.5 km) |
| Gaps in log | distance between two `CellInformation` time stamps (without CellInformation: `SignalStrength`) > max(5 s, 5 × median interval). Number, sum, longest gap |
| Distance | sum of the haversine distances of consecutive GPS points (earth radius 6371 km). Only points with accuracy ≤ 20 m, gap ≤ 30 s, and only jumps ≤ 70 m/s (≈ 250 km/h) |
| Standing | share of GPS points with `speed` < 1 m/s |
| Link bandwidth | `downSpeed_kbps`/`upSpeed_kbps` – **Android estimate** (NetworkCapabilities), not a measurement of traffic; negative values (−1 = unknown) are removed |
| Data traffic | (byte counter₂ − byte counter₁) · 8 / Δt from `MobileRxBytes`/`MobileTxBytes`, for Δt ≤ 30 s; counter resets (negative difference) and jumps above 5000 Mbit/s (physically impossible, e.g. after an interface restart) are skipped. Shows what was actually transferred |
| Ping loss | estimated: between two replies with `icmp_seq` a and b, b − a − 1 pings count as lost (for 1 < b − a < 10000; smaller/negative jumps = new ping series). Loss = lost / (received + lost). OMNT does not log lost pings, so this is only an estimate |
| iPerf3 | separately per test (`run_uid`) and direction: `sender=true` = upload (phone sends), `sender=false` = download (phone receives). Statistics per interval point for throughput, jitter and loss |

**Note on iPerf3 with UDP:** if the sending rate (`bandwidth`, e.g. 500M) exceeds the capacity of the link, the network drops the excess. The "loss" then measures overload, not link quality. The report warns if the median loss is above 20 %. The meaningful figure is then the **throughput**; packet loss needs a run with a low rate (e.g. UDP 10M).

### 10. What the analysis does not do

- **Overall statistics are not weighted by distance:** statistics per series (sections 3–8) count per point (≈ per second), not per kilometre. The raster cells compare by location (section 12).
- **Drives on different routes** are only comparable where they pass the same raster cells.
- **Statistical tests** only paired over raster cells (Wilcoxon, section 12), not for the overall distributions.
- **No correlations**, e.g. throughput versus SINR.

### 11. Output files

| File | Content |
| --- | --- |
| `omnt-report_<selection>.html` | report with statistics, classes, CDFs, events, map |
| `omnt-report_<selection>.csv` | one row per metric and series: `Date; Series; Device; Area; Metric; Unit; n; Median; Mean; P5; P25; P75; P95; Min; Max; Std; IQR; Outliers_low; Outliers_high; Outliers_pct; Limit_low; Limit_high; CI95_median_low; CI95_median_high; CI95_mean_low; CI95_mean_high; n_eff; Autocorrelation_rho1` |
| `omnt-report_<selection>_cdf.csv` | CDF points per metric and series: `Series; Device; Metric; Unit; Percentile; P; Value` |
| `omnt-report_<selection>_raster.csv` | per cell, series and metric: `Nr; Cell; UTM32_E; UTM32_N; Lat_center; Lon_center; km_reference; Series; Device; Reference; Metric; Unit; n; Median; P25; P75; Mean; Min; Max; Share_5G_pct`; after an empty line the comparison: `Series; Device; Baseline; Metric; Unit; cells; Delta_median; Delta_mean; Delta_P25; Delta_P75; better; worse; p_Wilcoxon` |
| `omnt-report_<selection>.xlsx`, `.pdf`, `_diagramme/` | see [Exports](#exports) |

Column names are given for English reports; German reports use German column names (see [AUSWERTUNG.md](AUSWERTUNG.md)). Decimal separator is the point, field separator the semicolon.

The map needs internet (OpenStreetMap). Offline the report shows the route without a background map.

### 12. Raster cells (location-based comparison on a fixed grid)

A few drives with different speed, stops and coverage can hardly be compared fairly via their overall distributions: a drive that stands for a long time at a good place looks better. Therefore the values are summarised **per location** – on a **fixed grid** that does not depend on the measurements.

**Grid.** Square cells in the UTM grid **ETRS89 / UTM zone 32N (EPSG:25832)**, the official coordinate system in Germany. Edge length `--segment` (default **500 m**), cell borders at full multiples of the edge length (easting/northing). So the same place lies in the same cell in every report, regardless of which drives are selected. The ID of a cell is its south-west corner, e.g. `32N E354000 N5455000`; it can be found directly in GIS software (QGIS). Grids of different edge lengths nest if one is a multiple of the other (250 / 500 / 1000 m). Zone 32 covers 6°–12° east; outside, the grid still applies, but the cells are no longer exactly square (note in the report). The zone is set in `UTM_ZONE` at the top of `segments.py`. Conversion WGS84 → UTM with the standard formulas (Krüger series, accuracy in the mm range).

**Assignment.** Every value with a GPS position (nearest GPS point at most 5 s away, accuracy ≤ 20 m) falls into exactly one cell. Assigned are the signal values (5G and LTE as in section 1), the 5G status, the measured data traffic, iPerf3 throughput per direction and ping RTT; with `--moving-only` only points while moving. Outward and return trips, several laps and drives in the opposite direction end up in the same cells.

**Statistics per cell.** Per cell and series: n, median, P25, P75, mean, min, max. Structured like the report: **5G NR** (5G share, SS-RSRP, SS-SINR, SS-RSRQ), **throughput and latency**, **4G LTE**. The **5G share** is the share of signal points in the cell at which 5G (SA or NSA) was connected – it shows 5G availability even where Android delivers no 5G values. The **median** is the decisive figure: robust against stops (many points at one place only count in their cell) and against outliers. Cells with fewer than `--segment-min-n` values (default 5) are left out of profile and comparison and marked grey or with * in the tables.

**Order and reference.** A grid has no natural order. For profiles and tables the cells are numbered in the order in which the **reference series** passes them for the first time (then the remaining cells in the driving order of the other series); "km ref." is the approximate position on the reference drive. The reference is `--segment-ref` or the series with the longest route. The reference only determines numbering and comparison baseline, **not** the grid.

**Comparison.** For every series and metric the difference Δ = median (series) − median (baseline) is computed per cell. The baseline is the reference; if it has no values for a metric (e.g. no 5G values), the series with the most cells with values – the column "against" names it. Δ is only formed over cells in which both have at least `min_n` values (paired comparison at the same place). Reported are median, mean and quartiles of Δ and the number of cells in which the series is better or worse (for ping lower is better). The **Wilcoxon signed-rank test** checks whether the differences are symmetric around 0 (two-sided, normal approximation with tie and continuity correction, zeros dropped, from 6 non-zero differences). p < 0.05 means: the difference across the cells is probably not random.

**Assumptions and limits.**
- The test treats the cells as independent. Neighbouring cells are related, though (same radio cell, same surroundings); for small cells p is therefore too optimistic. Larger cells reduce this but give fewer pairs.
- A road often only touches a cell at a corner: such cells have few values and fall below `min_n`. At 500 m and 50 km/h a cell holds roughly 10–50 values depending on the passage.
- Differences between series contain everything that differs between the drives: time of day, network load, device, direction, cell selection. The comparison shows *whether* and *where*, not *why*.
- The **edge length** is a trade-off: small = fine spatial resolution, but few values per cell and series and stronger dependence between neighbours; large = stable medians, but differences within the cell average out. To tune it, create the report with several sizes (e.g. 250, 500, 1000 m) and see from which size the profiles remain stable.
