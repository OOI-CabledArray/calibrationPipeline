"""cut test slices from public stores."""
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

HERE = Path(__file__).resolve().parent
OUT = HERE / "data" / "zarr"
WINDOWS = json.loads((HERE / "data" / "zarr_windows.json").read_text(encoding="utf8"))
SEGMENTS = HERE.parent / "data_package" / "segments.csv"


def main(only: list[str]) -> None:
    seg = pd.read_csv(SEGMENTS)
    OUT.mkdir(parents=True, exist_ok=True)
    for store, spans in WINDOWS.items():
        if only and store not in only:
            continue
        shutil.rmtree(OUT / f"{store}.zarr", ignore_errors=True)
        ds = xr.open_zarr(f"s3://ooi-data/{store}", storage_options={"anon": True})
        names = sorted(set(seg.loc[seg["store"] == store, "zarr_variable"]))
        keep = ["deployment", *names, *(f"{n}_qartod_results" for n in names if f"{n}_qartod_results" in ds)]
        parts = [ds[keep].sel(time=slice(a, b)) for a, b in spans]
        out = xr.concat(parts, "time").load()
        _, first = np.unique(out["time"].values, return_index=True)
        out = out.isel(time=np.sort(first))
        out.attrs = {k: ds.attrs[k] for k in ("title", "source") if k in ds.attrs} | {"test_slices": json.dumps(spans)}
        for v in out.variables.values():
            v.encoding = {}
        out.to_zarr(OUT / f"{store}.zarr", mode="w", zarr_format=2, consolidated=True)
        print(store, out.sizes["time"], "samples")


if __name__ == "__main__":
    main(sys.argv[1:])
