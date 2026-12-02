# OMNT Report

Statistical analysis of mobile network measurements recorded with the [OpenMobileNetworkToolkit (OMNT)](https://github.com/omnt/OpenMobileNetworkToolkit). You pick a measurement day, one or more measurement series (`measurement_name`) and/or a time window; OMNT Report reads the data from InfluxDB 2.x (or directly from OMNT log files) and creates a report per series and device – as HTML, PDF, Excel, CSV and single charts for LaTeX.

The focus is **5G**: every report is structured as **5G NR** → **throughput and latency** → **4G LTE** (separate section). Reports, UI and console output are available in **English and German**.

## Why this tool exists

Drive tests with OMNT produce a lot of data per second, but only a few drives. Comparing them fairly is harder than it looks:

- **Signal values are not independent.** Consecutive seconds are strongly correlated, so naive confidence intervals are far too narrow. OMNT Report uses the effective sample size n_eff = n·(1 − ρ)/(1 + ρ).
- **Android does not always deliver fresh values.** `SignalStrength` often freezes (e.g. with a locked screen) while OMNT keeps writing the last value. OMNT Report detects frozen values and uses the registered cell from `CellInformation` as main source.
- **5G NSA is easy to miss.** Android usually reports the NR secondary cell without values. OMNT Report derives 5G SA / NSA from `CellInformation`, fills in 5G values from non-frozen `SignalStrength` where possible and shows the 5G time share even when no 5G levels are available.
- **Drives differ in speed, stops and route.** A drive that stands long at a good spot looks better. OMNT Report therefore also compares drives **by location** on a fixed grid.

The tool was developed with help from Claude.

## Features

- **Statistics** per metric: median, mean, P5/P25/P75/P95, min/max, standard deviation, Tukey outliers, 95 % confidence intervals for median and mean (autocorrelation taken into account)
- **5G NR:** 5G time share (SA / NSA), SS-RSRP / SS-SINR / SS-RSRQ, quality classes, CDF plots
- **4G LTE:** RSRP / SINR (RSSNR) / RSRQ, quality classes, CDF plots
- **Throughput and latency:** iPerf3 per test and direction, measured data traffic, ping RTT and estimated loss – also split by "5G connected" / "LTE only"
- **Network and connection:** operator, roaming, technology, bands, country of the cell, cell changes per km, network changes and data connection drops with location, log gaps
- **Comparison of series:** CDF curves of several series in one chart
- **Raster cells:** location-based comparison on a fixed grid, paired per cell with Wilcoxon signed-rank test, maps and profiles
- **Map** of the route (OpenStreetMap), coloured by SS-RSRP or RSRP
- **Exports:** HTML report, PDF report (A4 landscape, with maps), Excel workbook, CSV files, every chart as PDF and SVG
- **Browser UI** and **command line**, English and German
- **Python standard library only** – no `pip install`

### Why a fixed raster

Drives on the same route are compared per location, not over their whole duration. The map is divided into square cells of the UTM grid (ETRS89 / UTM zone 32N, EPSG:25832, 500 m × 500 m by default, cell borders at full multiples of the edge length). The grid does not depend on the measurements: the same place lies in the same cell in every report, outward and return trips land in the same cells, and grids of 250 / 500 / 1000 m nest. Per cell the median counts, so stops and speed do not distort the comparison.

How every number is computed is documented in detail in [ANALYSIS.md](ANALYSIS.md) (English) and [AUSWERTUNG.md](AUSWERTUNG.md) (German).

## Requirements

- Python **3.9 or newer** (standard library only)
- macOS or Linux (Windows untested)
- OMNT measurements in an **InfluxDB 2.x** bucket (line protocol as written by OMNT, tags `measurement_name` and `device`) – or a folder with OMNT log files
- Internet for the background maps (optional)

## Setup

### 1. Create an API token

In InfluxDB: *Load Data → API Tokens → Generate API Token → Custom API Token*, select your bucket with **Read** permission only. OMNT Report never writes to the database.

### 2. Configure

```bash
git clone <repository-url> omnt-report
cd omnt-report
cp config.example.toml config.toml
```

Enter URL, organisation, bucket and token in `config.toml`. The file is excluded from Git – never commit tokens.

Without a database, skip this step and use `--logs FOLDER` with OMNT log files (`*.txt`, `*.lp`).

### 3. Run

```bash
python3 omnt_report.py --gui
```

The UI opens in your browser (local only, `127.0.0.1`); keep the terminal open.

1. **Time range:** last 7/30/90 days, last year, all – or a single day; optionally a time window.
2. **Series:** tick the measurement series or type exact names.
3. **Options:** device, moving only, map, raster cell size and reference series – then **Analyse**.

The report appears on the right, buttons on top download PDF, Excel, CSV and charts. **DE / EN** in the header switches the language of the UI and of the reports created from it. "Source" switches between InfluxDB and a log folder, "Quit" stops the UI.

## Command line

```bash
python3 omnt_report.py 17.11.2026                          # all series of a day
python3 omnt_report.py drive-01                            # one series, whole duration
python3 omnt_report.py drive-01 drive-02                   # several series in one report
python3 omnt_report.py 17.11.2026 drive-01                 # a series, only the part on that day
python3 omnt_report.py 18.11.2026 --from 17:00 --to 17:30  # a day, 17:00–17:30 only
python3 omnt_report.py --list --days 365                   # list series of the last year
python3 omnt_report.py drive-01 drive-02 --segment 250     # raster cells of 250 m
python3 omnt_report.py 17.11.2026 --logs ~/omnt_logs       # log files instead of InfluxDB
python3 omnt_report.py 17.11.2026 --lang en                # English report
```

Series names must match exactly; on a typo the tool suggests similar names. Days and time windows are in Europe/Berlin time. Reports are written to `reports/`.

| Option | Effect |
| --- | --- |
| `DAY_OR_NAME …` | measurement day (`17.11.2026`, `2026-11-17`, `heute`, `gestern`) and/or exact series names |
| `--run NAME` | series name (repeatable), e.g. if the name looks like a date |
| `--from TIME` / `--to TIME` | time window; with a day the time is enough (`17:00`), otherwise date and time |
| `--list` / `--days N` | list available series (default: last 30 days) |
| `--device NAME` | only one device |
| `--moving-only` | only points while moving (≥ 3.6 km/h) |
| `--segment M` | edge length of the raster cells in m (default 500, `0` = off) |
| `--segment-ref NAME` | reference series for raster comparison and cell order (default: longest route) |
| `--segment-min-n N` | minimum values per cell and series (default 5) |
| `--logs FOLDER` | read OMNT log files instead of InfluxDB |
| `--config FILE` | other configuration file |
| `--out FOLDER` | output folder (default `reports/`) |
| `--no-map` | no background maps (works offline) |
| `--lang de\|en` | output language (default: `OMNT_REPORT_LANG`, otherwise system language); English files get the suffix `_en` |
| `--gui` / `--port N` | start the browser UI (default port 8765) |
| `--no-open` | do not open report or UI automatically |

## Code overview

| File | Content |
| --- | --- |
| `omnt_report.py` | core: data sources (InfluxDB/Flux, log files), cleaning, statistics, HTML/CSV, command line |
| `segments.py` | raster cells: UTM conversion, per-cell statistics, Wilcoxon comparison, maps and profiles |
| `export.py` | PDF writer, map tiles, charts (PDF/SVG/ZIP), Excel writer – without extra packages |
| `gui.py` | browser UI (local HTTP server on 127.0.0.1 with token) |
| `i18n.py` | English/German output (phrase dictionary applied to reports, UI and console) |
| `config.example.toml` | configuration template |
| `ANALYSIS.md` / `AUSWERTUNG.md` | analysis and methodology in detail (English / German) |

Code comments are in German.

## Notes

- **Read-only:** OMNT Report only reads from InfluxDB. A token with read permission on the bucket is sufficient.
- **Map tiles:** the maps use OpenStreetMap tiles, cached for 30 days in `~/.cache/omnt-report/tiles`. Please respect the [OSM tile usage policy](https://operations.osmfoundation.org/policies/tiles/); for heavy use set your own tile server with `OMNT_REPORT_TILE_URL`, e.g. `https://tiles.example.org/{z}/{x}/{y}.png`.
- **UTM zone:** the raster uses UTM zone 32N (6°–12° east). Outside, the grid still works but cells are no longer exactly square; the zone is set in `UTM_ZONE` in `segments.py`.
- **Duplicate log files:** OMNT sometimes writes two log files with the same content (`….txt` and `….txt_1`). Use only one of them in a log folder.
- **iPerf3 UDP:** if the sending rate exceeds the link capacity, the reported loss is overload, not link quality; the report warns about this.

## License

BSD-3-Clause-Clear (The Clear BSD License) – the same license as OpenMobileNetworkToolkit. Copyright © 2026 Philipp Schorr.

## Disclaimer

This is an independent project and not affiliated with the OpenMobileNetworkToolkit project. "OMNT" refers to the app whose measurements this tool analyses.
