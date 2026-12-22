# Page by page

1. Choose a **Run** (year and site) in the sidebar.
2. Choose a page.
3. Read the blue box. It gives the correction, or says none is needed.
4. Check the status.

| Status | Meaning |
|---|---|
| 1 good | All important checks pass |
| 2 minor issues | Usable; a secondary check is off target |
| 3 use with caution | Usable, but read the reasons first |
| 4 not recommended | Not applied |

## Reading the profile plots

| Mark | Meaning |
|---|---|
| Black line | Ship CTD |
| Brown dashes | Profiler sensor as served by OOI |
| Red line | Profiler sensor after the correction |
| Green squares | Bottle samples |

**The correction works when red lies on black, or on the squares.** Trust the temperature panel over the depth panel. A gap that appears only against depth is water that moved between the cast and the profile, not sensor error ([why](../methods/shared.md#match-the-same-water)).

## Deployments

Every calibration with its value, status and checks. **YAML** and **JSON** download the same table.

![Deployments page](../assets/screens/deployments.png)

## Salinity

**Shipboard CTD vs Autosal** checks the ship's CTD against bottle salinity before it is used as the reference. Points near zero are good.

![Shipboard CTD vs Autosal page](../assets/screens/autosal.png)

**Profiler vs shipboard CTD** gives the salinity correction.

![Profiler vs shipboard CTD page](../assets/screens/profiler.png)

!!! warning "Sign of the offset"
    The card shows *profiler minus ship*. The value to **add** has the opposite sign. This manual and the data package always give the value to add.

## Oxygen

**Shipboard CTD vs Winkler** is step 1: the ship's oxygen sensor against titrated bottles.

![Shipboard CTD vs Winkler page](../assets/screens/winkler.png)

**DOFSTA vs shipboard CTD** is step 2: the profiler's oxygen sensor (DOFSTA) against the corrected ship sensor. Its gain already includes step 1.

![DOFSTA vs shipboard CTD page](../assets/screens/dofsta.png)

**Shipboard CTD vs Winkler by cruise** shows how far the ship's sensor was off on each cruise.

![Shipboard CTD vs Winkler by cruise page](../assets/screens/oxygen_cruises.png)

## Nitrate

**SUNA vs bottles** compares the nitrate sensor (SUNA) directly with bottle nitrate.

![SUNA vs bottles page](../assets/screens/nitrate.png)

## Provenance and export

Every input file with its source and SHA-256, the settings, the code version, the flags, and all tables as downloads.

![Provenance and export page](../assets/screens/provenance.png)

## Raw data from OOI

Pulls the raw data the selected run used from the public OOI Zarr stores, compares each window with the OOINet file of the same time, and plots it. See [Raw data](../provenance.md#raw-data).

## Other pages

The viewer also has pCO2 and chlorophyll pages. They are not part of the data package and are not covered here.
