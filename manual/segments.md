# The segments.csv release

Each [release](https://github.com/OOI-CabledArray/calibrationPipeline/releases/latest) is one file, `segments.csv`. It says, for every moment of the three shallow profilers' salinity, oxygen and nitrate records, whether the data are corrected, by how much, and why or why not.

--8<-- "segment_size.md"

## How it is built

```mermaid
flowchart TD
  A[Zarr stores, ship casts, bottles] --> B[One calibration per deployment]
  B --> C[Checks and review:<br>value, level, used or withheld]
  D[Start and end of every deployment<br>in the Zarr stores] --> E[Split each deployment into periods]
  C --> E
  F[OOI annotations the<br>RCA-CRESST ledger masks] --> E
  G[Our own checks: conductivity drops,<br>nitrate drift, failed sensor] --> E
  E --> H[segments.csv]
  H --> I[GitHub release]
```

1. **Calibrate.** Each deployment is compared with the ship cast and bottles of its cruise ([steps](methods/shared.md)). The result is one number: an offset or a gain.
2. **Grade and review.** The checks below give each calibration a level. Level 4 is withheld, and so are the calibrations named in `config/package.toml`, each with its reason.
3. **Check against the served data.** Every sample a calibration used is looked up in the public Zarr store. The build stops if they differ.
4. **Lay out the deployments.** Each deployment starts as one period, from its first to its last sample in the store.
5. **Cut the periods.** A period is cut wherever an annotation, a conductivity drop, a nitrate drift or a failed sensor begins or ends. Each piece gets one flag, and `reason` says why. Where several causes overlap, the flag is the first of 6, 7, 8, 4 that applies and `reason` names them all.
6. **Add the value.** Only pieces with flag 2 get a `value`.
7. **Release.** `scripts/build_package.py` writes the file, and refuses results made with uncommitted code. `scripts/release_package.py` copies it from the commit, checks its SHA-256 against `manifest.json`, and never overwrites a released version.

The periods of a store and variable never overlap, and together they cover every deployment in the store.

## How to use it

Match a sample to its row on `store`, `zarr_variable`, `deployment` and `start_utc` <= time < `stop_utc`. Then, where `flag` is 2:

- `method` is `add` (salinity, nitrate): corrected = served value + `value`
- `method` is `multiply` (oxygen): corrected = served value × `value`

Do not correct samples whose QARTOD summary flag is *fail* (4). `calibrate()` in `data_package/rca_calibration.py` does all of this.

!!! warning "Do not save the file from Excel"
    Excel changes times and numbers when it saves a CSV, and the SHA-256 no longer matches.

## Flags

Rows with each flag in this version:

--8<-- "segment_flags.md"

Flag 5 is not in the file: `calibrate()` sets it on single samples that QARTOD marks *fail*.

## Columns

| Column | Contents |
|---|---|
| `package` | Name and version of the release |
| `store` | Name of the Zarr store in `s3://ooi-data` |
| `zarr_variable` | Variable in that store |
| `deployment` | Deployment number, as in the store |
| `start_utc`, `stop_utc` | The period; the start belongs to it, the stop does not |
| `flag` | See above |
| `method` | `add` or `multiply` |
| `value` | The offset or gain to apply; only where `flag` is 2 |
| `level` | Grade of the calibration: 1 good, 2 minor issues, 3 use with caution, 4 not recommended, 0 none |
| `data_units` | Units the data must be in |
| `stream_engine_min` | Nitrate only: oldest OOI Stream Engine version the offset fits |
| `run` | The calibration run: cruise year and site; the year alone is Axial Base |
| `record_id` | ID of the full calibration record; see [Trace a value](provenance.md#trace-a-value) |
| `reason` | Why the period is not calibrated; empty for flags 1 and 2 |
| `used` | True for flags 1 and 2 |
| `level_set_by_checks` | The checks that decided `level`; empty at level 1 |
| `check_…` | Outcome of one check: `pass`, `marginal`, `fail` or `n/a` |
| `check_…_value` | The number that check measured |

## Checks

Every check has two columns side by side: the outcome, and the measured value under the same name with `_value` added. For example, `check_iqr_psu` is `pass` and `check_iqr_psu_value` is the IQR in PSU.

- A value that meets *Pass* passes. One that misses *Fail unless* fails. Anything between is `marginal`.
- `n/a`: the check could not be assessed or was not needed. The RMSE reduction is `n/a` when no correction is needed, but its value is still given.
- `fail` or `marginal` can also come from too little evidence, for example when no usable bottle confirms the ship CTD. There may then be no value.
- Both columns are empty when the check does not apply to the variable, or the deployment has no calibration.
- The checks grade the calibration, not the period, so every period of a deployment repeats them.
- Severity decides how far a marginal or failed check lowers the level ([table](methods/shared.md#grade-each-result)).

--8<-- "segment_checks.md"
