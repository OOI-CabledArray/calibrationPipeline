# Oxygen

**In short:** bottle oxygen corrects the ship's sensor, and the ship's sensor corrects the profiler's. The result is one gain per deployment.

```mermaid
flowchart LR
  W[Winkler bottles] -->|step 1: gain| S[Ship SBE 43]
  S -->|step 2: gain| D[Profiler SBE 43F]
```

**Why two steps?** Bottles are few; the ship sensor gives a full profile. The OOI guide asks users to calibrate the cast's SBE 43 with the bottles before using its profile ([Palevsky et al., 2023](../references.md#palevsky2023), §2.5.4).The SBE 43 drifts in slope while its zero stays stable, so the error grows with the oxygen value ([Sea-Bird Application Note 64-2](../references.md#an642)) this means a gain is used not an offset.

## Method

**1. Correct the ship sensor.** Winkler titrations ([Carpenter, 1965](../references.md#carpenter1965); [Culberson et al., 1991](../references.md#culberson1991)) are divided by the ship value at the same depth:

\[
g_{\text{ship}} = \operatorname{median}_i\left(\frac{O_{\text{Winkler},i}}{O_{\text{ship}}(z_i)}\right)
\]

- Titrations flagged bad or questionable are left out.
- Bottles deeper than the profiler are left out.
- Ship oxygen from before the CTD pump started is removed.
- mL/L is converted to µmol/kg with the factor 44 660 and EOS-80 density ([Fofonoff and Millard, 1983](../references.md#fofonoff1983)).

**2. Correct the profiler.** Below 60 m, at [equal temperature](shared.md#match-the-same-water):

\[
g = \operatorname{median}_k\left(\frac{g_{\text{ship}}\,O_{\text{ship},k}}{O_{\text{profiler},k}}\right)
\qquad
O_{\text{corrected}} = g \times O_{\text{OOI}}
\]

\(g\) already contains \(g_{\text{ship}}\). Do not apply both.

The profiler oxygen is `corrected_dissolved_oxygen` from the public Zarr store the package applies to: the profiler CTD stream, where OOI merges the SBE 43F (DOFSTA). So the gain is measured on the same values it corrects. Depth comes from the store's pressure and the site latitude, as OOI computes it.

**3. Cross-check.** A second gain is computed directly from the bottles and the profiler, without the ship sensor. A large disagreement lowers the status.

## Example: Axial Base, August 2025

![Winkler oxygen against ship CTD oxygen](../assets/plots/oxygen_winkler_step.png)
/// figure-caption
Step 1. The ship gain is 1.015.
///

![Ship and profiler oxygen against depth and temperature, with the difference before and after correction](../assets/plots/oxygen_example.png)
/// figure-caption
Step 2. The gain is 1.302: the profiler read about 23 % low. RMSE falls from 59 to 17 µmol/kg. Near 140 m oxygen changes sharply at almost constant temperature, so the match is poor there; the median is little affected.
///

## Every cruise: ship oxygen against Winkler

![Winkler oxygen against ship CTD oxygen, one regression per cruise, 2015 to 2025](../assets/plots/oxygen_cruise_regressions.png)
/// figure-caption
Step 1 for every cruise, before any gain. Each point is one Niskin bottle (replicates averaged). Points above the dashed line: the ship sensor reads low. *Offset* is the median ship CTD − Winkler in µmol/kg. Only the casts used to calibrate a profiler are included, and the 2021 values have the [sensor fault](oxygen-2021.md) removed. The regression is shown for information; the gain applied is the median ratio of each cast.
///

![Median ship CTD minus Winkler oxygen of each cruise and cast](../assets/plots/oxygen_cruise_offsets.png)
/// figure-caption
The same bottles as one offset per cruise (black bar) and per cast (symbols).
///

## Results

![Oxygen gain applied to every deployment period](../assets/plots/oxygen_corrections.png)
/// figure-caption
Every deployment period in `segments.csv`. Each bar spans one period and sits at the measured value; its colour is the package flag, and only flag 2 changes the data. Grey columns have no calibration (flag 0). Dotted lines mark deployment starts, with the deployment number. Blank time is time with no data in the store.
///

**By site and year.** Oxygen needs the most correction of the three variables: 17 of the 32 calibrations are applied, 6 need none and 9 are withheld. Axial Base reads low in most years. Its gain is 1.04–1.15 in 2015–2019 and 0.93–0.98 in 2020–2022. In 2024 and 2025 it is 1.25 and 1.30, the largest gains applied anywhere. Slope Base gains stay between 0.98 and 1.10. Four of its years are withheld, mostly because the cast was days away from the profiles. Oregon Offshore's largest applied gain is 1.17, in 2021. It has four withheld years: 2015 and 2016 because OOI marked the sensor suspect, 2018 because the gain does not improve the match, and 2024 (0.68) because the cast was 115 hours away. The 2021 gains at Axial Base and Slope Base use ship oxygen after the repair described over in [The 2021 ship oxygen fault](oxygen-2021.md). Axial Base has no calibration for 2018, as for salinity. At Slope Base in 2018, oxygen uses cast CTD-002, which falls in the two-week deployment 5, while salinity and nitrate use CTD-006 in deployment 6. The year-long deployment 6 therefore has no oxygen calibration.

![Oxygen gain of every calibration by site and year](../assets/plots/oxygen_all_runs.png)
/// figure-caption
Gain to multiply by. Inside the green band (±2 %) the sensor is left unchanged.
///

### Every comparison, before and after

=== "Axial Base"

    ![Profiler oxygen against calibrated ship oxygen, every year, at Axial Base](../assets/plots/oxygen_regressions_RS03AXPS.png)

=== "Slope Base"

    ![Profiler oxygen against calibrated ship oxygen, every year, at Slope Base](../assets/plots/oxygen_regressions_RS01SBPS.png)

=== "Oregon Offshore"

    ![Profiler oxygen against calibrated ship oxygen, every year, at Oregon Offshore](../assets/plots/oxygen_regressions_CE04OSPS.png)
/// figure-caption
One panel per cruise year, with the measured correction and what was done with it. Brown: as measured. Red: corrected, drawn only where the correction is applied. Each dot is one 1 m depth bin at equal temperature. Dashed: 1:1.
///

=== "Axial Base"

    ![Profiler minus ship oxygen by depth, every year, at Axial Base](../assets/plots/oxygen_differences_RS03AXPS.png)

=== "Slope Base"

    ![Profiler minus ship oxygen by depth, every year, at Slope Base](../assets/plots/oxygen_differences_RS01SBPS.png)

=== "Oregon Offshore"

    ![Profiler minus ship oxygen by depth, every year, at Oregon Offshore](../assets/plots/oxygen_differences_CE04OSPS.png)
/// figure-caption
The same bins as a difference by depth. Steep oxygen layers give large differences even when the gain is right; a few of these lie outside the axes.
///

![RMSE before and after correction for every calibration](../assets/plots/oxygen_rmse.png)
/// figure-caption
Root-mean-square difference from the ship reference, before and after correction. Open circles are left as measured: no correction needed, withheld or end point.
///

### All values

--8<-- "oxygen_results.md"

*RMSE in µmol/kg.*

### Withheld

--8<-- "oxygen_withheld.md"

## Two cruises with a faulty ship sensor

- **2021, cruise TN393.** Every analog channel of the ship CTD read about 1.6 V too high, so ship oxygen read about 1.9 and 2.6 times the bottle values on the two casts used. The cause could be measured and removed. See [The 2021 ship oxygen fault](oxygen-2021.md).
- **2017, cruise RR1713-RR1717.** The ship sensor needed gains of 1.30 to 1.39, so it read 23–28 % below the Winklers, and one gain may not describe the error fully. No cause was found, so only the Winkler gain was applied. Treat the 2017 gains with more care.

## Checks

--8<-- "oxygen_checks.md"

The 5–10 % range for `gain_departure_from_one` is the drift the guide quotes for 100 days, from [Nicholson et al. (2008)](../references.md#nicholson2008).
