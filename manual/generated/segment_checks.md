| Column | Variable | The value | Unit | Severity | Pass | Fail unless |
| --- | --- | --- | --- | --- | --- | --- |
| `check_temperature_match_reliable` | Salinity | 1 when the sensor was matched to the ship by temperature, 0 when depth had to be used | 1 or 0 | major | >= 1 | > 0 |
| `check_temperature_match_reliable` | Oxygen | 1 when the sensor was matched to the ship by temperature, 0 when depth had to be used | 1 or 0 | major | >= 1 | > 0 |
| `check_far_cast_agreement` | Salinity | Only when cast and profiles are more than 48 h apart: difference between the temperature and the depth match | PSU | critical | <= 0.02 | <= 0.05 |
| `check_far_cast_agreement` | Oxygen | Only when cast and profiles are more than 48 h apart: difference between the temperature and the depth match | gain | critical | <= 0.03 | <= 0.06 |
| `check_rmse_reduction_pct` | Salinity | How much the correction lowers the RMSE; negative when it raises it | % | critical | >= 5 | > 0 |
| `check_rmse_reduction_pct` | Oxygen | How much the correction lowers the RMSE; negative when it raises it | % | critical | >= 50 | > 0 |
| `check_rmse_reduction_pct` | Nitrate | How much the correction lowers the RMSE; negative when it raises it | % | critical | >= 25 | > 0 |
| `check_reference_median_abs_psu` | Salinity | Ship CTD against Autosal bottles: size of the median difference | PSU | major | <= 0.005 | <= 0.01 |
| `check_primary_minus_single_upcast_psu` | Salinity | Difference between the offset used and the one from the single upcast nearest the cast | PSU | major | <= 0.02 | <= 0.05 |
| `check_primary_minus_single_upcast_gain` | Oxygen | Difference between the gain used and the one from the single upcast nearest the cast | gain | major | <= 0.01 | <= 0.02 |
| `check_iqr_psu` | Salinity | Spread (IQR) of the differences over the depth bins | PSU | major | <= 0.03 | <= 0.05 |
| `check_sensor_agreement_psu` | Salinity | Difference between the offsets from the two ship salinity sensors | PSU | minor | <= 0.005 | <= 0.01 |
| `check_time_gap_h` | Salinity | Hours between the cast and the profiles, without sign | h | minor | <= 6 | <= 24 |
| `check_time_gap_h` | Oxygen | Hours between the cast and the profiles, without sign | h | minor | <= 6 | <= 24 |
| `check_time_gap_h` | Nitrate | Hours between the cast and the profiles, without sign | h | minor | <= 6 | <= 24 |
| `check_chain_vs_direct_gain` | Oxygen | Difference between the gain through the ship sensor and the gain straight from the bottles | gain | major | <= 0.01 | <= 0.03 |
| `check_gain_departure_from_one` | Oxygen | Distance of the gain from 1 | gain | major | <= 0.05 | <= 0.1 |
| `check_winkler_bottles_used` | Oxygen | Winkler bottles that set the ship gain | bottles | major | >= 3 | > 1 |
| `check_gain_iqr` | Oxygen | Spread (IQR) of the gain over the depth bins | gain | major | <= 0.05 | <= 0.1 |
| `check_matchups_used` | Nitrate | Bottles matched to the SUNA profile | bottles | major | >= 6 | > 3 |
| `check_offset_abs_um` | Nitrate | Size of the offset | µmol/L | major | <= 2 | <= 5 |
| `check_fit_r2` | Nitrate | R² of the line through SUNA against bottles | R² | major | >= 0.98 | > 0.95 |
| `check_fit_slope_departure` | Nitrate | Distance of that line's slope from 1 | slope | major | <= 0.05 | <= 0.1 |
| `check_temperature_vs_depth_offset_um` | Nitrate | Difference between the temperature and the depth match | µmol/L | minor | <= 0.5 | <= 1 |
| `check_profile_offset_range_um` | Nitrate | Range of the offsets from the SUNA profiles around the cast | µmol/L | minor | <= 1 | <= 2 |
| `check_full_profile` | Nitrate | Listed only when the profiler was parked, so just one depth could be compared; always *fail*, never a value |  | major |  |  |
