# RCA shallow-profiler calibrations

Calibrations of salinity, oxygen and nitrate on the three Regional Cabled Array shallow profilers, 2015-2025, measured against ship CTD casts and bottles. Ready to apply to the Zarr stores the array serves at `s3://ooi-data`.

## Use

`segments.csv` alone is enough to apply the corrections, and is the one file of each [release](https://github.com/OOI-CabledArray/calibrationPipeline/releases). `rca_calibration.py`, in the repository's `data_package/` folder with the other files listed below, applies it for you.

Needs `xarray`, `zarr`, `s3fs`, `dask` and `pandas`.

```python
import xarray as xr
from rca_calibration import calibrate

name = "RS03AXPS-SF03A-2A-CTDPFA302-streamed-ctdpf_sbe43_sample"
ds = xr.open_zarr(f"s3://ooi-data/{name}", storage_options={"anon": True})
ds = calibrate(ds.sel(time=slice("2024-09-01", "2024-09-08")), store=name)
```

The original variables are not changed. Each one gains three companions:

| Added | Meaning |
|---|---|
| `X_calibrated` | the value, where a calibration supports it; otherwise NaN |
| `X_calibration_flag` | why, see below |
| `X_calibration_level` | 1 good, 2 minor issues, 3 use with caution, 4 not recommended, 0 none |

`X_calibrated` also carries `calibration_package` (name and version) and `calibration_segments`: the periods of `segments.csv` that touch the data, as JSON, each with its deployment, start, stop, flag, value, level and `record_id`.

A store with no calibrations raises an error, so a mistyped name is not missed. In a pipeline that runs every stream through the same step, `calibrate(ds, store=name, if_missing="ignore")` returns such a dataset unchanged. `rca_calibration.VERSION` is the package version, read from `manifest.json`.

| Flag | Meaning | `X_calibrated` |
|---|---|---|
| 0 | no calibration of this deployment, or later than the last check | NaN |
| 1 | compared with ship data, no correction needed | the original value |
| 2 | corrected | corrected value |
| 3 | a calibration exists but is withheld; the reason is in `segments.csv` | NaN |
| 4 | an OOI annotation masks this period (see below) | NaN |
| 5 | inside a calibrated period, but OOI's QARTOD summary flag for this sample is *fail* (4) | NaN |
| 6 | conductivity drop: salinity reads low in deep water | NaN |
| 7 | nitrate drift beyond the sensor's accuracy between deployment and recovery | NaN |
| 8 | the sensor failed from a reviewed date until recovery | NaN |

## Corrections

| Variable | Formula | Not needed when |
|---|---|---|
| Salinity | value + offset | the offset is below 0.02 PSU |
| Oxygen | value x gain | the gain is within 0.02 of 1 |
| Nitrate | value + offset | the offset is within 2 umol/L |

## Limits

- **Salinity refers to the ship CTD, not to Autosal.** `ship_ctd_minus_autosal_psu` in `calibrations.csv` gives the difference for every calibration.
- One calibration stands for a whole deployment, usually from its first weeks. Slow oxygen drift after that is not known.
- **Only the three variables are corrected.** Variables OOI computes from salinity are not recomputed: density, oxygen (its salinity compensation) and salinity-corrected nitrate. The largest salinity offset applied is given in `segments.csv`; recompute those variables from the calibrated salinity if you need them consistent with it.
- **Nitrate** offsets are for OOI's L2 nitrate from Stream Engine 1.20.22 or later. `calibrate` refuses older data. Do not use them on RCA's own `dissolved_nitrate`.
- Oxygen is not flagged during conductivity drops, because the salinity error changes it by less than the sensor's accuracy in most of them.
- The deep-water check that finds conductivity drops cannot resolve changes below about 0.03 PSU, and is weaker at Axial Base.
- **Flags 6, 7 and 8** mark what our own checks found, one number per cause; take 6 and up for all of them. The dates of flag 8 are in `package.toml` (`valid_until`). Flags 6 and 8 are set on salinity and on nitrate, which uses the CTD's salinity; flag 7 only on nitrate. Where several causes cover the same time the flag is the first of 6, 7, 8, 4 that applies, and `reason` names them all. Flags 6 and 8 are marked in deployments without a calibration (0) or with a withheld one (3) too; a period corrected during a steady drop stays 2.
- **OOI annotations** (flag 4) limit a calibration only where the reviewed decision ledger of the [RCA-CRESST products](https://github.com/ooi-data/rca-cicoes-cresst) masks the variable, so the package and those products mask the same windows. `manifest.json` gives the ledger commit and SHA-256; `package.toml` lists the few decisions that differ, with reasons. A salinity mask also limits nitrate, but not oxygen. `annotation_decisions.csv` gives the decision on every annotation.
- OOI's QARTOD summary flags: a sample flagged *fail* is not used in any calibration and gets flag 5. *Suspect* is treated as pass. Flag 5 needs the store's `X_qartod_results` variable; without it the flag is never set.

## Files

| File | Contents |
|---|---|
| `calibrations.csv` | every calibration: value, decision, status and its reasons, cast, spread, record id |
| `segments.csv` | what is applied: each deployment split into periods with a flag, a value and a reason |
| `calibration_files/` | the full record and table of each calibration: inputs with SHA-256 and source, code version, all variants |
| `cube_check/` | every calibrated sample compared with the served stores; conductivity drops |
| `ooi_annotations.json` | the OOI annotations used, as downloaded |
| `annotation_decisions.csv` | each annotation, the ledger's decision and reason, and which variables it limits |
| `package.toml`, `cruises.toml` | the rules, reviewed decisions and run configuration |
| `manifest.json` | code commit and the SHA-256 of every file |

Each row of `segments.csv` also says how its calibration was graded:

| Column | Meaning |
|---|---|
| `used` | true when the period's samples are calibrated (flag 1 or 2) |
| `level_set_by_checks` | the checks that set `level`, separated by spaces; empty at level 1 |
| `check_<name>` | the outcome of one check: `pass`, `marginal`, `fail`, or `n/a` when it could not be assessed; empty when the check does not apply to the variable |
| `check_<name>_value` | the number that check measured; empty when there was nothing to measure |

A check's severity decides how far a marginal or failed outcome lowers the level; the worst one sets it. Each check, its unit, target and limit are listed in the [manual](https://ooi-cabledarray.github.io/calibrationPipeline/segments/). `calibrations.csv` has the same `check_` columns, and its `level_set_by` and `other_issues` put the marginal and failed ones in words.

To trace a value: `segments.csv` -> `record_id` -> `calibrations.csv` -> `calibration_files/<run>/<variable>/calibration_record.json`.
