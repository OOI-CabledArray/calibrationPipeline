# Steps shared by all three

```mermaid
flowchart LR
  A[Bottle samples] --> B[Ship CTD cast]
  B --> C{Same water?}
  P[Profiler data from OOINet] --> C
  C --> D[Correction]
  D --> E{Checks}
  E -->|pass| F[Used]
  E -->|critical check fails| G[Withheld]
```

Nitrate skips the ship CTD: the sensor is compared with the bottles directly.

## Data used

| Data | Source |
|---|---|
| Profiler salinity and nitrate | OOINet, requested as NetCDF |
| Profiler oxygen | the public OOI Zarr store of the profiler CTD (`s3://ooi-data`), over the time windows of OOINet requests |
| Ship CTD casts, bottle salinity, Winkler oxygen, bottle nitrate | [discreteSummaries](https://github.com/OOI-CabledArray/discreteSummaries)|
| Start, peak and end time of each profile | [profileIndices](https://github.com/OOI-CabledArray/profileIndices)|
| Known instrument problems | OOI's annotations, with the reviewed decisions of the [RCA-CRESST annotation ledger](https://github.com/ooi-data/rca-cicoes-cresst) |


## Match the same water

If a sensor is compared with a cast at equal **depth**, the movement of a water mass is likely to look like sensor error. So the sensor is compared with the cast at equal **temperature**, as the OOI guide recommends ([Palevsky et al., 2023](../references.md#palevsky2023), §1.5.4 and §3.6).

For salinity and oxygen:

1. Take the first six complete upcasts after the ship cast.
2. Average each upcast in 1 m bins.
3. Give each bin the ship value found at the bin's own temperature.
4. Use only deeper water. Near the surface, temperature does not identify the water as cleanly.
5. Leave out temperatures at which the ship values disagree.

--8<-- "temperature_match.md"

If the result is too scattered, the same water is compared by depth instead. The *Match* column of each results table says which was used.

## Grade each result

Each calibration goes through the checks listed on its page. A check passes, is marginal, or fails. Its severity decides how far that lowers the status, and the worst check sets the status.

--8<-- "severity.md"

- Level 4 is never applied.
- When the cast and the profiles are more than 48 hours apart, temperature and depth matching must agree. If they don't, the result is withheld.

## Review each result

Every result was then reviewed against two further lines of evidence:

- **Deep-water check.** Daily median salinity at 175–215 dbar is compared between all deployments at equal temperature. It shows when a conductivity cell clogs or drifts. It cannot resolve changes below about 0.03 PSU.

!!! note "QARTOD flags"
    OOI's automatic QARTOD summary flags ([IOOS QARTOD](https://ioos.noaa.gov/project/qartod)) are applied as the guide recommends (§1.5.2). A sample flagged *fail* for the variable, its temperature, pressure or salinity is not used. *Suspect* is treated as *pass*, because many good samples carry it.
