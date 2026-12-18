# Salinity

**In short:** the profiler CTD was compared with the ship CTD in the same deep water. Most deployments were left unchanged. Where a correction is needed, one number is added.

## Method

**1. Check the ship CTD.** Its salinity is compared with bottles measured on an Autosal salinometer. Bottles flagged by the cruise are left out; bottles more than 0.01 PSU from the cast's median difference are marked as outliers. Reference practice for samples is in the GO-SHIP manual ([Hood et al., 2010](../references.md#hood2010)).

**2. Compare the profiler.** The profiler's OOI L2 practical salinity (PSS-78; [Lewis, 1980](../references.md#lewis1980); [Perkin and Lewis, 1980](../references.md#perkin1980)) is compared with the ship CTD below 140 m at [equal temperature](shared.md#match-the-same-water).

**3. Take the median** over the depth bins \(k\):

\[
\text{offset to add} = -\,\operatorname{median}_k\left(S_{\text{profiler},k} - S_{\text{ship},k}\right)
\]

\[
S_{\text{corrected}} = S_{\text{OOI}} + \text{offset to add}
\]

The median keeps a few bad bins from moving the result.

**4. Cross-check.** A conductivity slope is computed from the same bins by Sea-Bird's method ([Application Note 31](../references.md#an31)). It is reported in every record but not applied.

## Example: Slope Base, August 2025

![Ship and profiler salinity against depth and temperature, with the difference before and after correction](../assets/plots/salinity_example.png)
/// figure-caption
The largest salinity correction, +0.230 PSU. RMSE falls from 0.229 to 0.002 PSU. In the middle panel the raw profiler (brown) misses the ship curve for its water; corrected (red), it lies on it.
///

This offset is real but not permanent. The cast happened to fall inside a segment when the conductivity cell read low, so the correction is applied **only from 22 August to 7 September 2025**. The rest of the deployment is left uncalibrated.

![Daily salinity anomaly of the Slope Base deployment of 2025](../assets/plots/salinity_conductivity_drop.png)
/// figure-caption
The deep-water check of the same deployment.
///

## Results

![Salinity offset applied to every deployment period](../assets/plots/salinity_corrections.png)
/// figure-caption
Every deployment period in the package v 1.2.0 (`segments.csv`). Each bar spans one period and sits at the measured value; its colour is the package flag, and only flag 2 changes the data. Grey columns have no calibration (flag 0). Dotted lines mark deployment starts, with the deployment number. Blank time is time with no data in the store.
///

**By site and year.** Most deployments need no correction: 20 of the 31 calibrations are used unchanged, inside ±0.02 PSU. Six are applied. Axial Base reads slightly low in 2020 and 2025 (+0.021 and +0.023 PSU). Oregon Offshore reads high in 2021 and 2023 (−0.045 and −0.030 PSU), and Slope Base in 2022 (−0.032 PSU). The largest value, +0.23 PSU at Slope Base in 2025, is applied only from 22 August to 7 September 2025 as noted above. Five are withheld: Axial Base 2019, Slope Base 2021 and 2023, and Oregon Offshore 2022 and 2025. Every first deployment has no calibration, neither does Oregon Offshore deployment 2 (2015). Oregon Offshore deployment 10 (September 2022 to May 2023) has none for any variable: the 2022 cruise calibrated deployment 9, which lasted only 16 days before it.

![Salinity offset of every calibration by site and year](../assets/plots/salinity_all_runs.png)
/// figure-caption
Offset to add. Inside the green band (±0.02 PSU) the sensor is left unchanged.
///

--8<-- "salinity_results.md"

*RMSE in PSU. \* Every Autosal bottle of the cast is an outlier; the median of all is shown.*

### Withheld

--8<-- "salinity_withheld.md"

## How good is the ship CTD?

![Ship CTD minus Autosal for every cast](../assets/plots/salinity_autosal.png)
/// figure-caption
Ship CTD minus Autosal at the cast used for each calibration.
///

The corrections bring the profiler to the ship CTD, not to Autosal. In 9 of 31 casts the two differ by more than 0.01 PSU. The difference is listed for every calibration.

## When the conductivity cell read low

The deep-water check found these periods. Salinity and nitrate are flagged in them and not corrected. Nitrate is included because its calculation uses the CTD salinity.

--8<-- "conductivity_drops.md"

## Checks

--8<-- "salinity_checks.md"

*PSU unless the name says otherwise.*
