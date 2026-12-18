# The 2021 ship oxygen fault

**In short:** on five casts in August 2021 the ship's oxygen sensor read far too high: about 1.9 times the bottle values at Axial Base and 2.6 times at Slope Base. The sensor was not the cause. Every analog channel of the ship CTD carried an extra 1.6 V. The extra voltage was recorded on an unused channel, so it could be subtracted from the raw data.

| | |
|---|---|
| Cruise | TN393 (Cabled-12), R/V Thomas G. Thompson |
| Affected casts | CTD-001 to CTD-005, 3–6 August 2021 |
| Not affected | CTD-006 and CTD-007 |
| Calibrations that use an affected cast | Axial Base 2021 (CTD-001), Slope Base 2021 (CTD-005) |
| Sensor | Ship SBE 43, serial number 2778 |

This is the **ship's** sensor, not the one on the profiler. It matters because the profiler is corrected to it.

## What was wrong

Fouling makes this type of sensor read low ([Sea-Bird Application Note 64-2](../references.md#an642)). Here it read far too high. The recorded profile (brown) lies far to the right of the bottles (green):

![Ship oxygen as recorded, after removing the offset and after the Winkler gain, with the Winkler bottles](../assets/plots/fault_profiles.png)
/// figure-caption
The two casts used for calibration. Removing the offset (blue) does most of the work. The normal Winkler gain (black) does the rest.
///

## How the cause was found

Channel 7 of the CTD had nothing connected. It should read 0 V. The raw files show it didn't:

![Voltage of the unused channel on each cast](../assets/plots/fault_unused_channel.png)
/// figure-caption
Median voltage of the unused channel over each whole cast.
///

Other sensors on the same cast show the same step. All of them are voltage sensors that share the CTD's analog input:

--8<-- "fault_channels.md"

*Median volts over the cast; for the light sensor, the 5th percentile, which is the dark deep water and should be near 0 V. The transmissometer rises less because it is already close to the 5 V limit.*

For future diagnostics, the following where helpful in finding that this was an electronics issue. First, a channel without a sensor shows the offset not one that should be streaming data. Second, The fluorometer, light sensor and transmissometer shift on the same five casts. And finally the offset is gone on the following CTD-006 and CTD-007. The root cause inside the CTD is not known but it is shown to be fixed in some capacity. My running theory is that somehow some water was able to breach inside of the CTD unit and add an analog disruption to the signal before it hits the shipboard box, but its up for more investigation.
 
**Salinity is not affected.** Temperature, conductivity and pressure are measured as frequencies, not voltages.

## Why a gain alone is not enough

Scaling a profile that carries a constant extra voltage gives the right value on average but the wrong shape. The same calculation was run with and without the fix:

--8<-- "fault_effect.md"

- The RMSE left after correction falls by more than half at both sites.
- The direct gain uses the same bottles but never the ship sensor, so the fault cannot affect it. After the fix, the two-step gain agrees with it to within 0.01 at both sites.

## The correction

The SBE 43 equation is linear in voltage ([Sea-Bird Application Note 64-2](../references.md#an642); [Owens and Millard, 1985](../references.md#owens1985)). The extra voltage therefore adds a known amount of oxygen, which is subtracted at every scan:

\[
O_{\text{fixed}} = O_{\text{recorded}} - S_{oc}\,V_{\text{unused}}\;O_{\text{sol}}(T,S)\,\left(1 + AT + BT^2 + CT^3\right)\,e^{EP/K}
\]

| Symbol | Meaning | Source |
|---|---|---|
| \(V_{\text{unused}}\) | Voltage of the unused channel at that scan | raw `.hex` file |
| \(S_{oc}, A, B, C, E\) | Calibration coefficients of this sensor | `.xmlcon` file |
| \(O_{\text{sol}}\) | Oxygen solubility | `.cnv` file |
| \(T, S, P, K\) | Temperature (°C), salinity, pressure, temperature (K) | ship CTD |

Steps:

1. Decode all eight voltages from the raw `.hex` file.
2. Check that the decoded oxygen voltage matches the one in the processed `.cnv`, scan by scan. The run stops if it does not. The largest difference was 0.0005 V.
3. Subtract the oxygen that the extra voltage added.
4. Continue with the [normal two steps](oxygen.md#method): Winkler gain, then profiler gain.

No value was tuned to fit the bottles. The size of the fix comes only from the unused channel.

## What remains uncertain

- **The fix is not perfect.** Afterwards the ship sensor still reads high, with ship gains of 0.921 and 0.884. The offset may not have been identical on every channel. The Winkler gain absorbs most of what is left.
- **The Slope Base result is withheld anyway.** Its cast was 479 hours from the profiles, and no reliable temperature match could confirm it.
- **Axial Base is used**, at status 2, with a gain of 0.930.


!!! warning "Using these casts for something else"
    The published `.cnv` and `.btl` files still contain the fault. Do not use their oxygen, fluorescence, light or beam transmission for CTD-001 to CTD-005 without removing it.
