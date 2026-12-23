"""apply calibrations to zarr; see readme.md."""
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

HERE = Path(__file__).resolve().parent
FLAGS = {0: "no_calibration", 1: "within_accuracy_unchanged", 2: "corrected", 3: "calibration_withheld", 4: "ooi_annotation",
         5: "qartod_fail", 6: "conductivity_drop", 7: "nitrate_drift", 8: "sensor_failed_until_recovery"}
QARTOD_FAIL = 4  # ioos qartod fail flag (https://ioos.noaa.gov/project/qartod)
SEGMENT_KEYS = ("deployment", "start_utc", "stop_utc", "flag", "value", "level", "record_id")


def version(package=HERE) -> str | None:
    """package version from its manifest."""
    m = Path(package) / "manifest.json"
    return json.loads(m.read_text(encoding="utf8"))["version"] if m.is_file() else None


VERSION = version()


def segments(package=HERE) -> pd.DataFrame:
    """calibration periods, one row each."""
    s = pd.read_csv(Path(package) / "segments.csv")
    for c in ("start_utc", "stop_utc"):
        s[c] = pd.to_datetime(s[c], utc=True, format="ISO8601").dt.tz_convert(None).astype("datetime64[ns]")
    return s


def _apply(values, deployment, time, rows, method):
    values = np.asarray(values, dtype="float64")
    out, flag, level = np.full(values.shape, np.nan), np.zeros(values.shape, "uint8"), np.zeros(values.shape, "uint8")
    if not values.size:
        return out, flag, level
    time = np.asarray(time).astype("datetime64[ns]")
    first, last = time.min(), time.max()
    for dep, start, stop, f, lev, value in rows:
        if stop <= first or start > last:
            continue
        m = (deployment == dep) & (time >= start) & (time < stop)
        flag[m], level[m] = f, lev
        if f == 1:
            out[m] = values[m]
        elif f == 2:
            out[m] = values[m] + value if method == "add" else values[m] * value
    return out, flag, level


def _version(text) -> tuple:
    m = re.search(r"version (\d+(?:\.\d+)+)", str(text))
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def _overlap(s: pd.DataFrame, time) -> str:
    """periods touching the data, as json."""
    if not time.size:
        return "[]"
    t = time.values.astype("datetime64[ns]")
    s = s[(s["stop_utc"] > t.min()) & (s["start_utc"] <= t.max())]
    def one(r):
        out = {k: r[k] for k in SEGMENT_KEYS if k in r.index}
        for k in ("start_utc", "stop_utc"):
            out[k] = pd.Timestamp(out[k]).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        return {k: (None if isinstance(v, float) and np.isnan(v) else v.item() if hasattr(v, "item") else v) for k, v in out.items()}
    return json.dumps([one(r) for _, r in s.sort_values("start_utc").iterrows()])


def calibrate(ds: xr.Dataset, store: str | None = None, package=HERE, if_missing: str = "raise") -> xr.Dataset:
    """ds plus calibrated values, flags, levels."""
    if if_missing not in ("raise", "ignore"):
        raise ValueError(f"if_missing is 'raise' or 'ignore', not {if_missing!r}")
    store = store or ds.attrs.get("source")
    table = segments(package)
    table = table[table["store"] == store]
    if table.empty:
        if if_missing == "ignore":
            return ds
        raise ValueError(f"no calibrations for the store {store!r} (if_missing='ignore' returns the data unchanged)")
    if not np.issubdtype(ds["time"].dtype, np.datetime64):
        raise ValueError("time is not decoded: open the store with decode_times=True")
    new = {}
    for name, s in table.groupby("zarr_variable"):
        if name not in ds:
            continue
        units, method, need = s["data_units"].iloc[0], s["method"].iloc[0], s["stream_engine_min"].dropna()
        if ds[name].attrs.get("units") != units:
            raise ValueError(f"{name} is in {ds[name].attrs.get('units')!r}; the calibration is for {units!r}")
        if len(need) and _version(ds.attrs.get("title")) < _version(f"version {need.iloc[0]}"):
            raise ValueError(f"{name}: the calibration is for Stream Engine {need.iloc[0]} or later; this dataset is {ds.attrs.get('title')!r}")
        rows = [(r.deployment, r.start_utc.to_datetime64(), r.stop_utc.to_datetime64(), r.flag, r.level, r.value) for r in s.itertuples()]
        v, dep = xr.unify_chunks(ds[name], ds["deployment"])
        t = xr.DataArray(ds["time"].values, dims=ds["time"].dims)
        if v.chunks is not None:
            t = t.chunk({"time": v.chunksizes["time"]})
        got = xr.apply_ufunc(_apply, v, dep, t, kwargs={"rows": rows, "method": method}, output_core_dims=[[], [], []],
                             dask="parallelized", output_dtypes=["float64", "uint8", "uint8"])
        cal, flag, level = (x.assign_coords(ds[name].coords) for x in got)
        if f"{name}_qartod_results" in ds:
            bad = (ds[f"{name}_qartod_results"] == QARTOD_FAIL) & flag.isin([1, 2])
            cal, flag = cal.where(~bad), flag.where(~bad, 5).astype("uint8")
        about = {"calibration_package": str(table["package"].iloc[0])}
        new[f"{name}_calibrated"] = cal.assign_attrs(units=units, long_name=f"{name}, calibrated against ship data",
                                                     ancillary_variables=f"{name}_calibration_flag {name}_calibration_level",
                                                     calibration_segments=_overlap(s, ds["time"]), **about)
        new[f"{name}_calibration_flag"] = flag.assign_attrs(flag_values=np.array(list(FLAGS), "uint8"), flag_meanings=" ".join(FLAGS.values()), **about)
        new[f"{name}_calibration_level"] = level.assign_attrs(
            flag_values=np.arange(5, dtype="uint8"), flag_meanings="none good minor_issues use_with_caution not_recommended", **about)
    return ds.assign(new)
