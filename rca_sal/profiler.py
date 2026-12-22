"""profiler ctd loading and upcasts."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

from rca_sal import eos80, pss78
from rca_sal.ooi_qc import qartod_fail

# ooinet names to pipeline names
COLUMN_MAP = {
    "time": ["time"],
    "depth_m": ["depth"],
    "pressure_dbar": ["seawater_pressure", "sea_water_pressure", "ctdpf_sbe43_sample-seawater_pressure"],
    "temperature_c": ["seawater_temperature", "sea_water_temperature"],
    "conductivity_sm": ["seawater_conductivity", "sea_water_electrical_conductivity"],
    "salinity_psu": ["practical_salinity", "sea_water_practical_salinity"],
}


def _tidy(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    for name, candidates in COLUMN_MAP.items():
        col = next((c for c in candidates if c in df.columns), None)
        if col is None:
            raise KeyError(f"profiler file has no column for {name}; looked for {candidates}")
        out[name] = df[col]
    if "qartod_fail" in df:
        out["qartod_fail"] = df["qartod_fail"].to_numpy(bool)
    if pd.api.types.is_numeric_dtype(out["time"]):
        # csv time is ntp seconds since 1900
        out["time"] = pd.Timestamp("1900-01-01", tz="UTC") + pd.to_timedelta(out["time"], unit="s")
    else:
        out["time"] = pd.to_datetime(out["time"], utc=True)
    return out.sort_values("time").reset_index(drop=True)


STORE_FILL_BELOW = -9.0e6             # fill values in the stores


def complete_window(ds: xr.Dataset, name: str) -> xr.Dataset:
    """add depth, position, conductivity to window."""
    pressure = next((v for v in ("int_ctd_pressure", "sea_water_pressure") if v in ds), None)
    if pressure is None or not {"geospatial_lat_min", "geospatial_lon_min"} <= set(ds.attrs):
        raise KeyError(f"{name} has no pressure or store position: pull it again with scripts/get_raw.py --force")
    ds = ds.assign({v: ds[v].copy(data=np.where(ds[v].values > STORE_FILL_BELOW, ds[v].values, np.nan)) for v in ds.data_vars if ds[v].dtype.kind == "f"})
    lat, lon = (float(ds.attrs[k]) for k in ("geospatial_lat_min", "geospatial_lon_min"))
    add = {"depth": eos80.depth_from_pressure(ds[pressure].values, lat), "lat": np.full(ds.sizes["time"], lat), "lon": np.full(ds.sizes["time"], lon)}
    s, t = "sea_water_practical_salinity", "sea_water_temperature"
    if pressure == "sea_water_pressure" and s in ds and "sea_water_electrical_conductivity" not in ds:
        # ooi salinity is pss-78 of conductivity
        add["sea_water_electrical_conductivity"] = pss78.conductivity_from_salinity(ds[s].values, ds[t].values, ds[pressure].values)
    return ds.assign({k: ("time", v) for k, v in add.items()})


@contextmanager
def open_sensor(path: str | Path):
    """ooinet file or pulled zarr window."""
    with xr.open_dataset(path) as ds:
        yield complete_window(ds, Path(path).name) if "replaces_file" in ds.attrs else ds


def read_files(files, required=(), units_of: str | None = None, qartod=(), fail=None, **columns) -> pd.DataFrame:
    """time, columns and file name."""
    frames, units = [], set()
    for path in [files] if isinstance(files, (str, Path)) else files:
        with open_sensor(path) as ds:
            if missing := [v for v in required if v not in ds]:
                raise KeyError(f"{Path(path).name} has no {missing}")
            frames.append(pd.DataFrame({"time": pd.to_datetime(ds["time"].values, utc=True), "file": Path(path).name,
                                        **{k: ds[v].values if v in ds else np.nan for k, v in columns.items()},
                                        **({"qartod_fail": qartod_fail(ds, qartod, fail)} if qartod else {})}))
            units.add(ds[units_of].attrs.get("units") if units_of else None)
    if len(units) != 1:
        raise ValueError(f"the files disagree on the units of {units_of}: {sorted(map(str, units))}")
    df = pd.concat(frames, ignore_index=True).sort_values("time", ignore_index=True)
    df.attrs["units"] = units.pop()
    return df


def read_ooinet_nc(path: str | Path, qartod=(), fail=None) -> pd.DataFrame:
    with open_sensor(path) as ds:
        dim = ds["depth"].dims[0]          # 'obs' in some files, 'time' in others
        keep = [v for v in ds.variables if ds[v].dims == (dim,)]
        df = ds[keep].to_dataframe().reset_index()
        if qartod:
            df["qartod_fail"] = qartod_fail(ds, qartod, fail)
    return _tidy(df)


def read_profiler(paths, qartod=(), fail=None) -> pd.DataFrame:
    """one table from the profiler files."""
    paths = [paths] if isinstance(paths, (str, Path)) else list(paths)
    if all(str(p).lower().endswith(".nc") for p in paths):
        return pd.concat([read_ooinet_nc(p, qartod, fail) for p in paths], ignore_index=True).sort_values("time").reset_index(drop=True)
    return _tidy(pd.concat([pd.read_csv(p, low_memory=False) for p in paths], ignore_index=True))


# ---------------------------------------------------------------- upcasts

@dataclass
class UpcastParams:
    smooth_s: float = 15.0        # rolling-median window for depth before differentiating
    w_ascend: float = -0.03       # ascent speed threshold, m/s
    max_gap_s: float = 30.0       # bridge short pauses inside one ascent
    min_span_m: float = 100.0     # minimum upcast span


def label_upcasts(df: pd.DataFrame, p: UpcastParams = UpcastParams()) -> pd.DataFrame:
    """label upcasts in the samples."""
    df = df.copy()
    n = len(df)
    df["upcast_id"] = -1
    df["w_ms"] = np.nan
    if n < 3:
        return df
    t = (df["time"] - df["time"].iloc[0]).dt.total_seconds().to_numpy()
    if np.any(np.diff(t) <= 0):
        raise ValueError("profiler times must be strictly increasing (sort and de-duplicate first)")
    dt = float(np.median(np.diff(t)))
    win = max(3, int(round(p.smooth_s / dt)) | 1)
    z = pd.Series(df["depth_m"].to_numpy(dtype=float)).rolling(win, center=True, min_periods=1).median().to_numpy()
    w = np.gradient(z, t)
    df["w_ms"] = w
    idx = np.flatnonzero(np.isfinite(w) & (w < p.w_ascend))
    ids = np.full(n, -1)
    if idx.size:
        breaks = np.flatnonzero(np.diff(t[idx]) > p.max_gap_s) + 1
        depth = df["depth_m"].to_numpy(dtype=float)
        k = 0
        for seg in np.split(idx, breaks):
            a, b = seg[0], seg[-1]
            if np.nanmax(depth[a:b + 1]) - np.nanmin(depth[a:b + 1]) >= p.min_span_m:
                ids[a:b + 1] = k
                k += 1
    df["upcast_id"] = ids
    return df


def ascending_mask(df: pd.DataFrame) -> np.ndarray:
    """ascending when depth decreased."""
    d = df["depth_m"].to_numpy()
    m = np.zeros(len(d), dtype=bool)
    m[1:] = np.diff(d) < 0
    return m


def mean_time(times) -> pd.Timestamp:
    """mean of a time series."""
    t = pd.DatetimeIndex(pd.to_datetime(times, utc=True))
    return pd.Timestamp(int(t.asi8.mean()), unit=t.unit if hasattr(t, "unit") else "ns", tz="UTC")


def upcast_summary(df: pd.DataFrame) -> pd.DataFrame:
    g = df[df["upcast_id"] >= 0].groupby("upcast_id")
    return pd.DataFrame({
        "start": g["time"].min(), "end": g["time"].max(),
        "mid_time": g["time"].apply(lambda s: s.min() + (s.max() - s.min()) / 2),
        "mean_time": g["time"].apply(mean_time),
        "depth_min": g["depth_m"].min(), "depth_max": g["depth_m"].max(), "n": g.size(),
        "mean_speed_ms": g["w_ms"].mean(),
    })


def sound_upcasts(df: pd.DataFrame, min_depth_m: float, max_departure_psu: float, window: int) -> pd.Series:
    """upcasts with plausible deep salinity."""
    u = df[df["upcast_id"] >= 0]
    m = u[u["depth_m"] >= min_depth_m].groupby("upcast_id")["salinity_psu"].median().reindex(sorted(u["upcast_id"].unique()))
    v, n = m.to_numpy(float), len(m)
    ok = np.ones(n, bool)
    for i in range(n):
        a = min(max(0, i - window // 2), max(0, n - window))
        near = v[a:a + window]
        if np.isfinite(v[i]) and np.isfinite(near).sum() >= 3:
            ok[i] = abs(v[i] - np.nanmedian(near)) <= max_departure_psu
    return pd.Series(ok, index=m.index, name="sound")
