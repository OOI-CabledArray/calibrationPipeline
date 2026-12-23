# RCA shallow-profiler calibrations

The salinity, oxygen and nitrate sensors on the three shallow profilers of the Ocean Observatories Initiative (OOI) Regional Cabled Array (RCA), checked against ship measurements from 2015 to 2025 and corrected where the ship data support it.

- **To use the corrections:** download the [correction table](#the-correction-table).
- **To look at the results:** [get the viewer running](viewer/start.md).
- **To read the methods:** read [Salinity](methods/salinity.md), [Oxygen](methods/oxygen.md) and [Nitrate](methods/nitrate.md), then the [limits](limits.md).

## The correction table

Each [release](https://github.com/OOI-CabledArray/calibrationPipeline/releases/latest) of the public repository carries the corrections as one file, `segments.csv`, with one row per period of a deployment. To apply it, match each sample on `store`, `zarr_variable`, `deployment` and `start_utc` <= time < `stop_utc`. Where `flag` is 2, add `value` (salinity, nitrate) or multiply by it (oxygen), as `method` says. Do not correct samples whose QARTOD summary flag is *fail* (4). [The segments.csv release](segments.md) explains how the file is built and what every column holds.

The table and everything behind it are in the repository, in `data_package/`:

| File | Contents |
|---|---|
| `segments.csv` | One row per period of a deployment: store, variable, deployment, start, stop, flag, value and level, whether it is used, and the outcome and value of every check |
| `rca_calibration.py` | `calibrate(ds, store=name)`: adds calibrated values, flags and levels to a dataset opened from `s3://ooi-data` |
| `calibrations.csv` | One row per calibration, with its cruise, cast, spread and checks |
| `calibration_files/` | The full record and table of each calibration |
| `cube_check/` | The comparison with the served stores |
| `README.md` | How to apply it, and what every flag and column means |
| `manifest.json` | The code version and the SHA-256 of every file |

`calibrate()` never changes the original data: each variable gains `_calibrated`, `_calibration_flag` and `_calibration_level` next to it. Use flags 1 and 2.

Flag 4 marks periods an OOI annotation masks. Flags from 6 up mark what this pipeline found itself, one number per cause: 6 conductivity drop, 7 nitrate drift, 8 sensor failed until recovery. Where one of these and an annotation cover the same time, ours is the flag and `reason` names both.

## Results

--8<-- "version.md"

--8<-- "summary.md"

- A correction is made only when it is larger than the comparison can resolve: 0.02 PSU for salinity, 2 % for oxygen, 2 µmol/L for nitrate.
- A calibration that fails a critical check is withheld.
- The original data is never changed. Corrected values are added next to them.

![Bars showing which periods are corrected, unchanged, withheld or not calibrated](assets/plots/validity.png)
/// figure-caption
Every deployment by site and variable. White: no data in the served store.
///

## The three profilers

--8<-- "sites.md"

Each profiler carries its sensors up and down through roughly the upper 200 m several times a day. The array is described by [Kelley et al. (2014)](references.md#kelley2014), [Smith et al. (2018)](references.md#smith2018) and [Trowbridge et al. (2019)](references.md#trowbridge2019).

## Why correct?

Sensors left in the sea for a year drift and foul. OOI advises users to check them against the bottle samples and ship casts made when the instruments are swapped ([Palevsky et al., 2023](references.md#palevsky2023), §1.5.4). This project does that the same way for every deployment, and records every input and setting in a trackable and manageable way.
