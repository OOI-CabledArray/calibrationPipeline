# Run your own files

**Run your files** applies the same salinity and oxygen calculations to a new cast. The files stay in a temporary folder for your browser session and are not added to the repository. Nitrate cannot be uploaded.

![Run your files page](../assets/screens/upload.png)

## Files

| File | Salinity | Oxygen |
|---|:-:|:-:|
| Profiler CTD NetCDF from OOINet (`ctdpf_sbe43_sample`) | yes | |
| Profiler oxygen NetCDF from OOINet (`do_fast_sample`) | | yes |
| Ship CTD `.cnv` (downcast) | yes | yes |
| Ship CTD `.btl` | yes | yes |
| Autosal workbook | yes | |
| Cast log | yes | |
| Winkler workbook | | yes |

The `.cnv` needs the columns `prDM`, `depSM` and `sal00`; for oxygen also `t090C` and `sbeox0ML/L`. Each file can be up to 200 MB.

## Steps

1. Fill in the cruise and cast details. Write the cast exactly as in the cast log and Winkler workbook, for example `CTD-007`.
2. Add the files for salinity, oxygen or both, and run.
3. Open the result from the **Run** list; every page can show it.
4. Download the outputs to keep them. They are gone when the session ends.
