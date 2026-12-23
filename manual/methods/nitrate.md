# Nitrate

**In short:** the SUNA nitrate sensor was compared directly with nitrate measured in bottles. A correction is made only when the difference is larger than the sensor's accuracy, 2 µmol/L ([Palevsky et al., 2023](../references.md#palevsky2023), §3.1).

## The sensor value

The SUNA measures ultraviolet absorption and calculates nitrate from it ([Johnson and Coletti, 2002](../references.md#johnson2002)). Seawater itself absorbs too, and that depends on temperature and salinity ([Sakamoto et al., 2009](../references.md#sakamoto2009)).

This work uses OOI's L2 product `salinity_corrected_nitrate` with the updated temperature correction of [Plant et al. (2023)](../references.md#plant2023), which OOI serves from Stream Engine 1.20.22.

!!! warning "Use these offsets only with that version"
    They do not fit older L2 nitrate, or `dissolved_nitrate` from RCA's own quality-controlled product, which also includes the pressure correction of [Sakamoto et al. (2017)](../references.md#sakamoto2017).

## Method

The steps follow chapter 3 of the OOI guide.

1. **Choose the profile** closest in time to the cast that spans at least 100 m.
2. **Remove spikes:** samples more than 2 µmol/L from a running median of 5.
3. **Keep negative values.** 
4. **Match by temperature.** The sensor is read at each bottle's temperature (§3.6).
5. **Drop large errors:** bottles more than 10 µmol/L from the median difference.
6. **Take the median:**

\[
\text{offset to add} = \operatorname{median}_k\left(N_{\text{bottle},k} - N_{\text{SUNA},k}\right)
\qquad
N_{\text{corrected}} = N_{\text{OOI}} + \text{offset to add}
\]

## Example: Oregon Offshore, August 2017

![SUNA and bottle nitrate against depth and temperature, and the difference per bottle](../assets/plots/nitrate_example.png)
/// figure-caption
The offset is +2.84 µmol/L, and RMSE falls from 3.6 to 1.8 µmol/L.
///

## Results

![Nitrate offset applied to every deployment period](../assets/plots/nitrate_corrections.png)
/// figure-caption
Every deployment period in the package (`segments.csv`). Each bar spans one period and sits at the measured value; its colour is the package flag, and only flag 2 changes the data. Grey columns have no calibration (flag 0). Dotted lines mark deployment starts, with the deployment number. Blank time is time with no data in the store.
///

**By site and year.** Most offsets are within the sensor's ±2 µmol/L, and they are mostly positive: the SUNA usually reads a little below the bottles. Five are applied: Oregon Offshore 2017 (+2.84) and 2021 (−2.32), Axial Base 2021 (−4.98) and 2022 (+2.05), and Slope Base 2024 (+4.88 µmol/L). The two negative 2021 offsets may partly come from low 2021 bottles (see below). Two are withheld: Oregon Offshore 2023, because the correction does not improve the match, and Slope Base 2025, because the cast fell inside a conductivity drop. These periods have no calibration: Oregon Offshore deployment 3 (2016), Slope Base deployments 8 and 9 (2020 and 2021), and Axial Base deployment 9, which has no usable 2023 profiles. The 2018 and 2023 Axial Base cruises serve only as end points for drift. The Oregon Offshore nitrate store has no deployment 1. Nitrate is also outside validity wherever an OOI annotation masks the CTD salinity it is computed from, as the RCA-CRESST annotation ledger decides; this covers all of Oregon Offshore deployment 2 (2015-2016), whose CTD OOI marks suspect for a possible pump failure.

![Nitrate offset of every calibration by site and year](../assets/plots/nitrate_all_runs.png)
/// figure-caption
Offset to add. Inside the green band (±2 µmol/L) the sensor is left unchanged.
///

### Every comparison, before and after

=== "Axial Base"

    ![SUNA against bottle nitrate, every year, at Axial Base](../assets/plots/nitrate_regressions_RS03AXPS.png)

=== "Slope Base"

    ![SUNA against bottle nitrate, every year, at Slope Base](../assets/plots/nitrate_regressions_RS01SBPS.png)

=== "Oregon Offshore"

    ![SUNA against bottle nitrate, every year, at Oregon Offshore](../assets/plots/nitrate_regressions_CE04OSPS.png)
/// figure-caption
One panel per cruise year, with the measured correction and what was done with it. Brown: as measured. Red: corrected, drawn only where the correction is applied. Each point is one bottle, matched by temperature. Dashed: 1:1. Open points differ by more than 10 µmol/L from the median and are not used.
///

=== "Axial Base"

    ![SUNA nitrate profile with bottles, every year, at Axial Base](../assets/plots/nitrate_profiles_RS03AXPS.png)

=== "Slope Base"

    ![SUNA nitrate profile with bottles, every year, at Slope Base](../assets/plots/nitrate_profiles_RS01SBPS.png)

=== "Oregon Offshore"

    ![SUNA nitrate profile with bottles, every year, at Oregon Offshore](../assets/plots/nitrate_profiles_CE04OSPS.png)
/// figure-caption
The profile used for each calibration, by depth, with the bottles. The offset comes from the temperature match above, so bottles need not lie on the line here where the water moved between cast and profile.
///

=== "Axial Base"

    ![SUNA minus bottle nitrate by depth, every year, at Axial Base](../assets/plots/nitrate_differences_RS03AXPS.png)

=== "Slope Base"

    ![SUNA minus bottle nitrate by depth, every year, at Slope Base](../assets/plots/nitrate_differences_RS01SBPS.png)

=== "Oregon Offshore"

    ![SUNA minus bottle nitrate by depth, every year, at Oregon Offshore](../assets/plots/nitrate_differences_CE04OSPS.png)
/// figure-caption
SUNA − bottle at equal temperature. Green band: ±2 µmol/L. Differences too large for the axes are left out of view.
///

![RMSE before and after correction for every calibration](../assets/plots/nitrate_rmse.png)
/// figure-caption
Root-mean-square difference from the ship reference, before and after correction. Open circles are left as measured: no correction needed, withheld or end point.
///

### All values

--8<-- "nitrate_results.md"

*RMSE in µmol/L.*

### Withheld

--8<-- "nitrate_withheld.md"

## Drift during a deployment

Two deployments could be checked at both ends:

--8<-- "nitrate_drift.md"

Deployment 4 was stable. Deployment 6 was not. A straight line between its two offsets passes 2 µmol/L of change on 11 January 2021, so data after that date are flagged and not calibrated. Drift in the other deployments is unknown.

## Keep in mind

- **The 2021 bottles may read low.** At equal temperature, bottle nitrate in 2021 is lower than in any other year at Axial Base and Oregon Offshore. Differences between years are of similar size, so the cause is open. Part of the negative 2021 offsets may come from the bottles.
- **Some comparisons are far apart in time.** Check *Hours from cast* in the table.
- **Some rely on only a few discreet bottles.** Check *Bottles*.

## Checks

--8<-- "nitrate_checks.md"
