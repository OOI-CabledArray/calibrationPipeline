# Provenance

Every value can be traced to the files it came from.

## Trace a value

1. Find the period in `data_package/segments.csv` and copy its `record_id`.
2. Find that ID in `data_package/calibrations.csv`. The row gives the cruise, cast, spread, status and reasons.
3. Open the `calibration_record.json` of that run and variable in `data_package/calibration_files/`.

The record lists every input file with its source and SHA-256, every setting, the code version, every alternative that was computed, all flags, and the SHA-256 of the output tables. It uses the W3C [PROV](https://www.w3.org/TR/prov-overview/) terms.

## What was checked

- Every input and output file matches the SHA-256 in its record.
- All 93 records come from one committed version of the code.
- Every published value was recomputed from its table and agrees.
- Every calibrated sample was [looked up in the public stores](#checked-against-the-served-data).

`manifest.json` lists the SHA-256 of every file in the package. The package is not built if any of its own checks fail.

## Checked against the served data

Every sample used for a calibration was looked up in the public stores, so the corrections fit the data you download.

--8<-- "cube_match.md"

## Raw data

The repository holds the code, the results and this manual, not the raw sensor files. The salinity, oxygen and nitrate runs read windows of the public OOI Zarr stores, the same stores the corrections apply to. Each window covers the time of a file first requested from OOINet. `outputs/raw_index.json` describes those OOINet files: stream, deployment, time window, sample count and SHA-256, and the minimum, maximum and mean of each variable.

To look at the raw data, pull the windows. Pull everything, or only a run, site, instrument or year:

```
python scripts/get_raw.py --list --all
python scripts/get_raw.py --run 2021-RS01SBPS
python scripts/get_raw.py --site RS03AXPS --instrument NUTNRA --year 2024
python scripts/get_raw.py --all
```

The viewer page **Raw data from OOI** does the same for the selected run, and plots each window. The data goes to `data/raw/zarr/`, one NetCDF per window.

Each pulled window is compared with the OOINet file of the same time:

| Result | Meaning |
|---|---|
| same | Same sample count, and the same minimum, maximum and mean of every variable |
| close | Same sample count, values within one part per million: OOI reprocessing changed the last digits. For DOFSTA, read from another stream (below): within 0.1 % on the values and 1 % on the sample count |
| differs | OOI has changed the data since then by more than that; the differences are listed |

The DOFSTA oxygen stream has no Zarr store. Its windows are read from the profiler CTD stream of the same site, where OOI merges the DOFSTA oxygen as `corrected_dissolved_oxygen`. That stream holds oxygen at every CTD sample, so it has slightly more samples than the DOFSTA file.

The pulled data is the data as OOI serves it today. The windows the runs read were pulled on 18 and 19 December 2026; their SHA-256 is in each run's record. OOI rebuilds its stores, so a window pulled later can hold other values or fewer samples.

The runs compute two values from the store: depth, from pressure and the site latitude as OOI does, and conductivity, from salinity by the inverse of PSS-78.

## Run it again

The public repository does not include the raw data. `get_raw.py` pulls the windows the runs read, without an account. The runs also read the status and annotation files saved with each OOINet request in `data/raw/ooinet/`; request those with the `fetch_*.py` scripts (an OOINet account is needed).

After a pull, check for windows marked `differs`: results can change with them.

```
git lfs install
git clone https://github.com/OOI-CabledArray/calibrationPipeline.git
cd calibrationPipeline
pip install -r requirements-dev.txt
python scripts/get_raw.py --instrument CTDPFA --instrument DOFSTA --instrument NUTNRA
python scripts/run_all.py
python scripts/fetch_annotations.py
python scripts/cube_check.py
python scripts/build_package.py
python scripts/release_package.py --out dist
```

- `fetch_annotations.py` needs an OOINet account, in the environment variables `OOI_API_USERNAME` and `OOI_API_TOKEN`. It also downloads the RCA-CRESST annotation ledger at the commit `config/package.toml` pins, and checks its SHA-256; `--only-ledger` does just that, without an account.
- `cube_check.py` reads a large amount of data from the public stores.
- `build_package.py` refuses results made with uncommitted code.

## Edit this manual

The text is in `manual/`, one Markdown file per page. Plots and tables are made by a script, so editing text never touches a number in them.

```
pip install -r requirements-docs.txt
mkdocs serve
```

This shows the manual at <http://localhost:8640/calibrationPipeline/> and updates it as you save. A line such as `;--8<-- "salinity_results.md"` inserts a generated table.

The figures and tables of this manual are redrawn on GitHub from the committed results every time `outputs/`, `data_package/`, `config/` or the manual changes on `main`, so they always match the repository. Two things are not redrawn there: the page on the 2021 ship oxygen fault, which needs raw cruise files, and the pictures of the viewer. For those, or to preview, run `python scripts/build_manual.py` locally (`pip install -r requirements-docs.txt`; `--screenshots` also needs Playwright and a running viewer). Numbers written in the text are not updated by either.

## Cite

Cite the OOI data as OOI's [data-use guidance](https://oceanobservatories.org/how-to-use-acknowledge-and-cite-data/) describes, and the calibration package by its name, version and the code commit in `manifest.json`.
