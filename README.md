# Shallow-profiler sensor calibration

Checks the OOI Cabled Array shallow profilers against ship data, 2015-2025. The [user manual](https://ooi-cabledarray.github.io/calibrationPipeline/) explains the viewer, the methods and the results (source in [manual/](manual/index.md)).

## Start

Needs Python 3.12 or newer, and [Git LFS](https://git-lfs.com) installed before cloning.

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m streamlit run app.py
```

Opens at http://localhost:8501. On macOS/Linux use `.venv/bin/python`.

## Use

1. Pick a **Run** (year and site) in the sidebar.
2. Pick a page.
3. Read the box at the top: it gives the correction, or says none is needed.
4. Check the status: **1** good, **2** minor issues, **3** use with caution, **4** not recommended.

**Deployments** lists every correction. **Run your files** takes your own data. **Provenance and export** has the downloads.

## Raw data

The repository has no raw sensor files. `python scripts/get_raw.py` pulls the data any run used from the public OOI Zarr stores and checks it against `outputs/raw_index.json`; the viewer page **Raw data from OOI** does the same. See [Raw data](manual/provenance.md#raw-data).

## Data package

`data_package/` holds the salinity, oxygen and nitrate calibrations, ready to apply to the array's Zarr stores; see [package/README.md](package/README.md). Each version's correction table, `segments.csv`, is published on the [releases page](https://github.com/OOI-CabledArray/calibrationPipeline/releases) as a single file; pin the version and check the SHA-256 given in the release notes. The other files stay in the repository, at the release's tag.

To rebuild it from committed code:

```
pip install -r requirements-dev.txt
python scripts/get_raw.py --instrument CTDPFA --instrument DOFSTA --instrument NUTNRA
python scripts/run_all.py
python scripts/fetch_annotations.py
python scripts/cube_check.py
python scripts/build_package.py
python scripts/release_package.py --out dist
```

## Read the graphs

On the profile graphs:

| Mark | Meaning |
|---|---|
| Black | ship CTD |
| Brown | raw sensor |
| Red | corrected sensor |
| Green squares | bottles |

**Red should sit on black, or on the squares. Residuals should sit on zero.**

| Page | Graph | How to read it |
|---|---|---|
| Shipboard CTD vs Autosal | CTD minus bottle | Near 0 = ship CTD is good. Black outline = outlier. |
| Profiler vs shipboard CTD | Salinity by depth, by temperature, residual | Trust the temperature panel: a gap only in the depth panel is moving water, not sensor error. Blue = slope correction. |
| Shipboard CTD vs Winkler | Oxygen by depth, ratio | Here brown is the raw ship sensor. Ratios should cluster on the dashed gain line. |
| DOFSTA vs shipboard CTD | Oxygen by depth, by temperature, residual | Same as salinity. |
| Shipboard CTD vs Winkler by cruise | Offset and fit per cruise | Offset near 0, or points on the dashed 1:1 line = good. |
| SUNA vs bottles | Nitrate by depth, by temperature, bottle minus sensor | Red line inside the green band = no correction needed. |
| pCO2 sensors vs bottles | pCO2 by depth, bottle minus sensor | All cruises tab: red = correct it, blue = no need. |
| Fluorometer vs extracted chlorophyll | Chlorophyll by depth, bottle against sensor | Use night points only. Red line = gain, dotted = 1:1. |

**Upcast by upcast / Profile by profile** tabs: a flat row of points means a steady correction.

## AI disclosure

Code and documentation were written with AI-assisted coding tools (Qwen4-35B-A3B ; Claude Opus 5.5 in Claude Code, and the maintainers reviewed and tested all changes.)
