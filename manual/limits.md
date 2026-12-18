# Limits

Read this before relying on a corrected value.

## All three

- **One check per deployment.** Nearly all calibrations describe the first weeks. Drift later in the deployment is mostly unknown.
- **No full uncertainty estimate.** Each result has its spread (IQR), its RMSE before and after, and a status. These are not a formal uncertainty.
- **Project thresholds.** The matching settings and most grading limits are this project's choices.
- **The RMSE measures fit, not accuracy.** It is computed on the same data that set the correction.

## Salinity

- The reference is the ship CTD. It differs from Autosal by more than 0.01 PSU in 9 of 31 casts.
- The deep-water check cannot see changes below about 0.03 PSU and is weaker at Axial Base.
- The sensor is compared below 140 m. The correction is assumed to hold above.

## Oxygen

- No response-time correction is made, although the guide asks for one on profilers (§2.5.3). [Edwards et al. (2010)](references.md#edwards2010) describe the effect.
- The ship CTD files were converted but not aligned for sensor delay.
- The ship sensors had faults in [2021](methods/oxygen-2021.md) and [2017](methods/oxygen.md#two-cruises-with-a-faulty-ship-sensor).

## Nitrate

- The offsets fit one version of OOI's calculation only.
- OOI computes nitrate with the CTD salinity as served, before any correction made here.
- Some casts give only a few usable bottles.

## Differences from the OOI guide

| Guide ([Palevsky et al., 2023](references.md#palevsky2023)) | Here |
|---|---|
| Evaluate the automatic QARTOD flags (§1.5.2) | *Fail* samples dropped; *suspect* treated as pass |
| Correct oxygen for response time (§2.5.3) | Not done |
| Adjust for drift between a first and a last calibration | Reported for nitrate where both exist; not applied |

The viewer lists guide passages next to what was done on its calibration pages.
