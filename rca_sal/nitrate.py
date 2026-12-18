"""Shallow-profiler SUNA nitrate against the discrete nitrate of a CTD cast (OOI BGC Best Practices guide v1.1.1, chapter 3).

Sensor value: OOI L2 salinity_corrected_nitrate (temperature-salinity correction of Plant et al. 2023, used by OOI since 2026-11) in umol/L, with the profiler CTD temperature,
salinity and depth that OOINet merges into the stream.

Cleaning (guide 3.5.2):
  - samples inside an OOI annotation with exclusion_flag are dropped (rca_sal.ooi_qc);
  - spike test: x_i is removed when |x_i - median(x_{i-k..i+k})| > threshold, the running median taken within one profile;
  - negative concentrations are counted and reported, not removed.

Matchup (guide 3.6): the SUNA profile closest in time to the cast among those spanning at least min_profile_span_m ('full'). Each profile
is binned in depth (median per bin) and the sensor value at a bottle is interpolated linearly at the bottle's CTD temperature (recommended)
or depth, only inside the profile's range. A record with a smaller span was taken with the profiler parked ('parked'): its median is one
point, compared with the bottle profile interpolated at the record's temperature or depth (one matchup). A record whose merged CTD
temperature is constant was taken while the CTD was not sampling; it is not compared.

Discrete-sample quality control (guide 3.5.3): a matchup is an outlier when |(N_bottle - N_sensor) - median(N_bottle - N_sensor)|
exceeds bottle_outlier_um; outliers are reported and left out of the statistics.

Correction (guide 3.5.3, offset as a step function):
  offset  d = median_k(N_bottle,k - N_sensor,k) over the matchups that are not outliers,   N_corrected = N_sensor + d.
Also reported: RMSE before and after, and the least-squares fit N_sensor = a + b * N_bottle with R^2 (guide figure 3.4).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .instruments import BAD_NISKIN_BITS, STATUSES, sample_status
from .oxygen import cast_rows, flag_accepted, summary_number
from .profiler import read_files

NC_VARIABLES = {"nitrate": "salinity_corrected_nitrate", "nitrate_uncorrected": "nitrate_concentration", "temperature": "sea_water_temperature",
                "salinity": "sea_water_practical_salinity", "pressure": "int_ctd_pressure", "depth": "depth"}


def read_nutnr_nc(paths, qartod=(), fail=None) -> pd.DataFrame:
    """tidy suna table from netcdf."""
    d = read_files(paths, NC_VARIABLES.values(), NC_VARIABLES["nitrate"], qartod, fail, **NC_VARIABLES, lat="lat", lon="lon")
    number = d.pop("file").str.extract(r"deployment(\d{4})_", expand=False)
    return d.assign(deployment=number.fillna("-1").astype(int)).dropna(subset=["time", "nitrate"]).reset_index(drop=True)


def label_profiles(d: pd.DataFrame, gap_min: float, min_samples: int) -> pd.DataFrame:
    """add profile ids by time gaps."""
    new = d["time"].diff() > pd.Timedelta(minutes=gap_min)
    if "deployment" in d:
        new |= d["deployment"].diff().fillna(0).ne(0)
    pid = new.cumsum().to_numpy() + 1
    size = pd.Series(pid).map(pd.Series(pid).value_counts())
    pid = np.where(size.to_numpy() >= min_samples, pid, 0)
    renum = {old: i + 1 for i, old in enumerate(sorted(set(pid) - {0}))}
    return d.assign(profile_id=[renum.get(p, 0) for p in pid])


def spike_mask(x: pd.Series, profile: pd.Series, window: int, threshold: float) -> np.ndarray:
    """spikes against a running median."""
    med = x.groupby(profile.to_numpy()).transform(lambda s: s.rolling(window, center=True, min_periods=1).median())
    return (x - med).abs().to_numpy() > threshold


def profile_summary(d: pd.DataFrame, cast_time: pd.Timestamp) -> pd.DataFrame:
    g = d[d["profile_id"] > 0].groupby("profile_id")
    s = g.agg(start_utc=("time", "min"), end_utc=("time", "max"), n_samples=("nitrate", "size"),
              deployment=("deployment", "first") if "deployment" in d else ("nitrate", lambda x: -1),
              depth_min_m=("depth", "min"), depth_max_m=("depth", "max"), temperature_min=("temperature", "min"), temperature_max=("temperature", "max"))
    s["mean_time_utc"] = g["time"].apply(lambda t: t.min() + (t - t.min()).mean())
    s["hours_from_cast"] = (s["mean_time_utc"] - cast_time).dt.total_seconds() / 3600
    return s


def bin_profile(p: pd.DataFrame, bin_size: float) -> pd.DataFrame:
    """per-bin medians of one profile."""
    k = np.ceil(p["depth"].to_numpy(float) / bin_size)
    b = p.assign(depth_bin_m=(k - 0.5) * bin_size).groupby("depth_bin_m")[["nitrate", "temperature", "depth"]].median()
    return b.reset_index()


def sensor_at(binned: pd.DataFrame, x_col: str, x) -> np.ndarray:
    """sensor nitrate interpolated at x."""
    b = binned.dropna(subset=[x_col, "nitrate"]).sort_values(x_col)
    xs, ys = b[x_col].to_numpy(float), b["nitrate"].to_numpy(float)
    x = np.asarray(x, float)
    out = np.interp(x, xs, ys) if len(xs) else np.full(x.shape, np.nan)
    return np.where((x >= xs.min()) & (x <= xs.max()), out, np.nan) if len(xs) else out


def bottle_at(bottles: pd.DataFrame, x_col: str, x: float) -> float:
    """bottle nitrate interpolated at x."""
    b = bottles.dropna(subset=[x_col, "nitrate_bottle"]).sort_values(x_col)
    xs, ys = b[x_col].to_numpy(float), b["nitrate_bottle"].to_numpy(float)
    if len(xs) == 0 or not (xs.min() <= x <= xs.max()):
        return float("nan")
    return float(np.interp(x, xs, ys))


def read_discrete_nitrate(path, cast: str) -> pd.DataFrame:
    """discrete nitrate from a summary."""
    d = cast_rows(pd.read_csv(path, low_memory=False), cast)
    if d.empty:
        raise ValueError(f"cast {cast!r} is not in {path}")
    num = lambda c: summary_number(d[c])  # noqa: E731
    rows = pd.DataFrame({"niskin": d["Niskin/Bottle Position"].astype(str), "time_utc": pd.to_datetime(d["CTD Bottle Closure Time [UTC]"], utc=True, errors="coerce"),
                         "pressure_dbar": num("CTD Pressure [db]"), "depth_m": num("CTD Depth [m]"), "temperature": num("CTD Temperature 1 [deg C]"),
                         "nitrate_bottle": num("Discrete Nitrate [uM]"), "nitrite_bottle": num("Discrete Nitrite [uM]"), "status": sample_status(num("Discrete Nitrate [uM]"), d["Discrete Nutrients Flag"]),
                         "niskin_ok": [flag_accepted(f, BAD_NISKIN_BITS) is True for f in d["Niskin Flag"]]})
    rows["usable"] = rows["status"].isin(("accepted", "unflagged")) & rows["niskin_ok"]
    g = rows.groupby("niskin", sort=False)
    out = g.agg({**dict.fromkeys(("time_utc", "pressure_dbar", "depth_m", "temperature"), "first"), "nitrite_bottle": "mean", "niskin_ok": "first",
                 "status": lambda s: min(s, key=STATUSES.index)}).reset_index()
    out["nitrate_bottle"] = g.apply(lambda x: x.loc[x["usable"], "nitrate_bottle"].mean(), include_groups=False).to_numpy()
    out["n_replicates"] = g.apply(lambda x: int(x["usable"].sum()), include_groups=False).to_numpy()
    out["usable"] = out["n_replicates"] > 0
    return out.sort_values("depth_m").reset_index(drop=True)


def outliers(bottle, sensor, threshold: float) -> np.ndarray:
    """outliers from the median difference."""
    diff = np.asarray(bottle, float) - np.asarray(sensor, float)
    ok = np.isfinite(diff)
    if not ok.any():
        return np.zeros(diff.shape, bool)
    return ok & (np.abs(diff - np.median(diff[ok])) > threshold)


def matchup_stats(bottle, sensor, accuracy: float, outlier=None) -> dict:
    """offset, rmse and linear fit."""
    b, s = np.asarray(bottle, float), np.asarray(sensor, float)
    out_mask = np.zeros(b.shape, bool) if outlier is None else np.asarray(outlier, bool)
    ok = np.isfinite(b) & np.isfinite(s) & ~out_mask
    b, s = b[ok], s[ok]
    n = int(ok.sum())
    if n == 0:
        return {"n_matchups": 0, "n_outliers": int(out_mask.sum())}
    diff = b - s
    off = float(np.median(diff))
    out = {"n_matchups": n, "n_outliers": int(out_mask.sum()), "offset_um": off, "offset_iqr_um": float(np.subtract(*np.percentile(diff, [75, 25]))),
           "mean_diff_um": float(diff.mean()), "rmse_before_um": float(np.sqrt(np.mean(diff ** 2))),
           "rmse_after_um": float(np.sqrt(np.mean((diff - off) ** 2))), "max_abs_diff_um": float(np.abs(diff).max()),
           "within_accuracy": bool(abs(off) <= accuracy)}
    if n >= 3 and np.ptp(b) > 0:
        slope, intercept = np.polyfit(b, s, 1)
        r = np.corrcoef(b, s)[0, 1]
        out.update({"fit_slope": float(slope), "fit_intercept_um": float(intercept), "fit_r2": float(r * r)})
    return out
