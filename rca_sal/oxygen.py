"""dofsta gain from winklers via ship ctd."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from . import calibrate as cal
from . import correction, eos80
from .profiler import read_files

CTD_O2_MLL = "sbeox0ML/L"


def _col(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n - 1


def _sheet(path, sheet):
    """cell reader for xls or xlsx."""
    if str(path).lower().endswith(".xls"):
        import xlrd
        ws = xlrd.open_workbook(str(path)).sheet_by_name(sheet)
        return (lambda r, c: ws.cell_value(r, c) if c < ws.ncols else ""), ws.nrows
    import openpyxl
    ws = openpyxl.load_workbook(path, data_only=True, read_only=True)[sheet]
    grid = [list(row) for row in ws.iter_rows(values_only=True)]
    return (lambda r, c: ("" if grid[r][c] is None else grid[r][c]) if c < len(grid[r]) else ""), len(grid)


def read_winkler(path: str | Path, cast: str, sheet: str = "Winkler Calculations") -> pd.DataFrame:
    """winkler titrations of one cast."""
    cell, nrows = _sheet(path, sheet)
    hdr = next(r for r in range(nrows) if str(cell(r, _col("B"))).strip() == "Cast #")
    rows = []
    for r in range(hdr + 2, nrows):
        if str(cell(r, _col("B"))).strip() != cast:
            continue
        o2 = cell(r, _col("AM"))
        if o2 in ("", None):
            continue
        rows.append({"sheet_row": r + 1, "cast": cast, "niskin": cell(r, _col("G")),
                     "bottle_flag": cell(r, _col("H")), "depth_m": cell(r, _col("J")),
                     "pressure_dbar": cell(r, _col("K")), "o2_winkler_umolkg": float(o2)})
    if not rows:
        raise ValueError(f"no Winkler rows for cast {cast!r} in {path}")
    return pd.DataFrame(rows)


SUMMARY_MISSING = -9999999
SUMMARY_COLS = {"cast": "Cast", "niskin": "Niskin/Bottle Position", "niskin_flag": "Niskin Flag", "pressure_dbar": "CTD Pressure [db]",
                "depth_m": "CTD Depth [m]", "ctd_sal": "CTD Salinity 1 [psu]", "ctd_t90": "CTD Temperature 1 [deg C]",
                "o2_ml_l": "Discrete Oxygen [mL/L]", "o2_flag": "Discrete Oxygen Flag", "o2_replicate_flag": "Discrete Oxygen Replicate Flag"}


def summary_number(s: pd.Series) -> pd.Series:
    """summary column as numbers."""
    return pd.to_numeric(s, errors="coerce").mask(lambda x: x <= SUMMARY_MISSING)


def summary_flag_bits(flag) -> set[int] | None:
    """bits set in a summary flag."""
    s = str(flag).strip()
    if not s.startswith("*"):
        return None
    return {i for i, ch in enumerate(reversed(s[1:])) if ch == "1"}


def flag_accepted(flag, bad: set[int]) -> bool | None:
    """whether a summary flag is acceptable."""
    bits = summary_flag_bits(flag)
    return None if bits is None else 2 in bits and not bits & bad


def cast_rows(d: pd.DataFrame, cast: str, ctd_file: str | None = None) -> pd.DataFrame:
    """rows of one cast in a summary."""
    d = d[d["Cast"].astype(str).str.strip() == str(cast)]
    same = d["CTD File"].astype(str).str.strip() == ctd_file if ctd_file is not None and "CTD File" in d else np.zeros(len(d), bool)
    return d[same] if same.any() else d


def _bottle_flag(o2_bits: set[int] | None, niskin_bits: set[int] | None) -> float:
    """workbook-style quality code from flags."""
    if o2_bits is None:
        return float("nan")
    if 4 in o2_bits:
        return 4.0
    if 3 in o2_bits or (niskin_bits or set()) & {3, 4, 5, 6, 7}:
        return 3.0
    return 2.0


def read_discrete_oxygen(path: str | Path, cast: str, ctd_file: str | None = None) -> pd.DataFrame:
    """winkler oxygen from a discrete summary."""
    d = pd.read_csv(path)
    miss = [c for c in SUMMARY_COLS.values() if c not in d.columns]
    if miss:
        raise KeyError(f"discrete summary {path} lacks columns {miss}")
    d = cast_rows(d, cast, ctd_file).rename(columns={v: k for k, v in SUMMARY_COLS.items()})
    num = ["niskin", "pressure_dbar", "depth_m", "ctd_sal", "ctd_t90", "o2_ml_l"]
    d[num] = d[num].apply(summary_number)
    d = d[d["o2_ml_l"].notna()]
    if d.empty:
        raise ValueError(f"no discrete oxygen for cast {cast!r} in {path}")
    o2b, nkb = d["o2_flag"].map(summary_flag_bits), d["niskin_flag"].map(summary_flag_bits)
    flags = ["o2_flag", "niskin_flag", "o2_replicate_flag"]
    out = d.assign(sheet_row=d.index + 2, cast=cast, bottle_flag=[_bottle_flag(a, b) for a, b in zip(o2b, nkb)], **d[flags].astype(str),
                   o2_winkler_umolkg=eos80.oxygen_mll_to_umolkg(d["o2_ml_l"], d["ctd_sal"], d["ctd_t90"], d["pressure_dbar"]))
    out = out[["sheet_row", "cast", "niskin", "bottle_flag", "depth_m", "pressure_dbar", "o2_winkler_umolkg", "o2_ml_l", "ctd_sal", "ctd_t90",
               *flags]].rename(columns={"ctd_sal": "ctd_sal_at_bottle", "ctd_t90": "ctd_t90_at_bottle"})
    return out[np.isfinite(out["o2_winkler_umolkg"])].reset_index(drop=True)


def ctd_o2_umolkg(ctd: pd.DataFrame) -> pd.Series:
    """ship sbe43 oxygen in umol/kg."""
    if "sbox0Mm/Kg" in ctd.columns:
        return ctd["sbox0Mm/Kg"]
    for need in (CTD_O2_MLL, "sal00", "t090C", "prDM"):
        if need not in ctd.columns:
            raise KeyError(f"CTD file lacks {need!r}; cannot derive oxygen in umol/kg")
    return pd.Series(eos80.oxygen_mll_to_umolkg(ctd[CTD_O2_MLL], ctd["sal00"], ctd["t090C"], ctd["prDM"]), index=ctd.index)


def remove_analog_offset(ctd: pd.DataFrame, volts: np.ndarray, sensors: list[dict], reference_type: str = "NotInUse",
                         max_decode_counts: int = 2) -> tuple[pd.DataFrame, dict]:
    """remove analog channel voltage offset."""
    oxy = [s for s in sensors if s["type"] == "OxygenSensor"]
    ref = [s for s in sensors if s["type"] == reference_type]
    if not oxy or "coefficients" not in oxy[0]:
        raise ValueError("the .xmlcon has no SBE 43 oxygen sensor with 2007-equation coefficients")
    if len(ref) != 1:
        raise ValueError(f"the .xmlcon has {len(ref)} {reference_type} channels; exactly one is needed as the zero reference")
    o, r, c = oxy[0], ref[0], oxy[0]["coefficients"]
    n = len(ctd)
    if volts.shape[1] < n:
        raise ValueError(f"the .hex has {volts.shape[1]} scans, fewer than the .cnv's {n}")
    v_ox, v_ref = volts[o["voltage_channel"], :n], volts[r["voltage_channel"], :n]
    diff = float(np.nanmax(np.abs(v_ox - ctd["sbeox0V"].to_numpy(float))))
    if diff > max_decode_counts * 5 / 4095:          # 12-bit a/d counts, 0-5 v
        raise ValueError(f"the .hex oxygen voltage does not match the .cnv's sbeox0V scan by scan (max difference {diff:.4f} V)")
    t, p = ctd["t090C"].to_numpy(float), ctd["prDM"].to_numpy(float)
    delta = c["Soc"] * v_ref * ctd["oxsolML/L"].to_numpy(float) * (1 + c["A"] * t + c["B"] * t**2 + c["C"] * t**3) * np.exp(c["E"] * p / (t + 273.15))
    out = ctd.copy()
    before = out[CTD_O2_MLL].to_numpy(float)
    out[CTD_O2_MLL] = before - delta
    if "sbox0Mm/Kg" in out.columns:
        out["sbox0Mm/Kg"] = out["sbox0Mm/Kg"] * np.where(before != 0, (before - delta) / before, np.nan)
    info = {"oxygen_sensor_serial": o["serial"], "oxygen_voltage_channel": o["voltage_channel"],
            "reference_channel_type": reference_type, "reference_voltage_channel": r["voltage_channel"], "n_scans": n,
            "reference_v_median": float(np.median(v_ref)), "reference_v_min": float(v_ref.min()), "reference_v_max": float(v_ref.max()),
            "decode_max_abs_diff_v": diff, "o2_removed_mll_median": float(np.nanmedian(delta)),
            "o2_mll_median_before": float(np.nanmedian(before)), "o2_mll_median_after": float(np.nanmedian(before - delta))}
    return out, info


def drop_startup(ctd: pd.DataFrame, interval_s: float, spec: dict) -> tuple[pd.DataFrame, dict | None]:
    """drop sbe43 oxygen before it settles."""
    n = lambda s: max(1, int(round(s / interval_s)))  # noqa: E731
    p, o = ctd["prDM"].to_numpy(float), ctd[CTD_O2_MLL].rolling(n(1), center=True, min_periods=1).median().to_numpy(float)
    wet = np.flatnonzero(p >= spec["min_pressure_dbar"])
    if not wet.size:
        return ctd, None
    i0, step = int(wet[0]), n(spec["rise_s"])
    j = np.arange(i0, min(len(o) - step, i0 + n(spec["window_s"])))
    hit = j[o[j + step] - o[j] >= spec["min_rise_mll"]]
    if not hit.size:
        return ctd, None
    k = int(hit[-1]) + step
    end = min(len(o) - 1, k + n(spec["settle_s"]))
    out = ctd.copy()
    out.loc[out.index[:end + 1], [c for c in (CTD_O2_MLL, "sbox0Mm/Kg") if c in out]] = np.nan
    first = int(hit[np.argmax(o[hit + step] - o[hit])])
    return out, {"seconds_in_water": float((k - i0) * interval_s), "jump_pressure_dbar": float(p[k]), "rise_mll": float(o[first + step] - o[first]),
                 "n_scans_removed": end + 1, "removed_to_pressure_dbar": float(np.nanmax(p[:end + 1]))}


@dataclass
class WinklerGain:
    gain: float
    n: int
    iqr: float
    ratios: np.ndarray           # nan below the ctd profile
    ctd_at_winkler: np.ndarray


def winkler_gain(wink_depth, wink_o2, ctd_depth, ctd_o2, extrapolate: bool = True) -> WinklerGain:
    """gain-only ctd calibration to winkler."""
    at = cal.reference_at(wink_depth, ctd_depth, ctd_o2, extrapolate)
    ratio = correction.pointwise("multiplicative", at, np.asarray(wink_o2, float))   # reference / sensor
    ok = np.isfinite(ratio)
    if not ok.any():
        raise ValueError("no Winkler bottle lies within the depth range of the shipboard CTD profile")
    q75, q25 = np.percentile(ratio[ok], [75, 25])
    return WinklerGain(float(np.median(ratio[ok])), int(ok.sum()), float(q75 - q25), ratio, at)


def ctd_winkler_fit(ctd, winkler) -> dict:
    """ship ctd against winkler at bottles."""
    x, y = np.asarray(ctd, float), np.asarray(winkler, float)
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    out = {"n": int(x.size), "median_offset": float(np.median(x - y)) if x.size else float("nan"),
           "median_ratio": float(np.median(y[x != 0] / x[x != 0])) if (x != 0).any() else float("nan"),
           "slope": float("nan"), "slope_se": float("nan"), "intercept": float("nan"), "r2": float("nan"), "rmse": float("nan")}
    sxx = float(((x - x.mean()) ** 2).sum()) if x.size else 0.0
    if x.size < 3 or sxx == 0:
        return out
    slope = float(((x - x.mean()) * (y - y.mean())).sum() / sxx)
    intercept = float(y.mean() - slope * x.mean())
    sse = float(((y - intercept - slope * x) ** 2).sum())
    syy = float(((y - y.mean()) ** 2).sum())
    out.update(slope=slope, intercept=intercept, slope_se=float(np.sqrt(sse / (x.size - 2) / sxx)), r2=1 - sse / syy if syy > 0 else float("nan"),
               rmse=float(np.sqrt(sse / (x.size - 2))))
    return out


def cruise_bottles(out: Path, cfg: dict) -> pd.DataFrame:
    """niskin rows of every oxygen run."""
    bad, frames = cfg["parameters"]["oxygen"]["winkler_bad_flags"], []
    for path in sorted(Path(out).glob("*/oxygen/winkler_check.csv")):
        run = path.parent.parent.name
        rec, d = json.loads((path.parent / "calibration_record.json").read_text(encoding="utf8")), pd.read_csv(path)
        d = d[(d["variant_id"] == rec["rca:primaryVariant"]) & ~d["bottle_flag"].isin(bad)]
        d = d.groupby("niskin", as_index=False).agg(depth_m=("winkler_depth_m", "mean"), winkler=("o2_winkler_umolkg", "mean"),
                                                    ctd=("o2_ctd_at_winkler_umolkg", "mean")).dropna(subset=["winkler", "ctd"])
        year, _, code = run.partition("-")
        frames.append(d.assign(run=run, year=int(year), site=cfg["sites"][code or cfg["sites"]["default"]]["short_name"],
                               **{k: rec["rca:cruise"][k] for k in ("cruise", "ship_cruise_id", "cast")}))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def within_profiler_range(winkler: pd.DataFrame, deepest_m: float) -> pd.DataFrame:
    """winklers within the profiler depth range."""
    return winkler[winkler["depth_m"] <= deepest_m].reset_index(drop=True)


def read_oxygen_zarr(paths, qartod=(), fail=None) -> pd.DataFrame:
    """zarr oxygen windows to tidy table."""
    import xarray as xr
    from .ooi_qc import qartod_fail
    o2, frames = "corrected_dissolved_oxygen", []
    for path in [paths] if isinstance(paths, (str, Path)) else paths:
        with xr.open_dataset(path) as ds:
            if missing := [v for v in (o2, "sea_water_pressure", "sea_water_temperature") if v not in ds] + (["latitude"] if "geospatial_lat_min" not in ds.attrs else []):
                raise KeyError(f"{Path(path).name} has no {missing}: pull it again with scripts/get_raw.py --instrument DOFSTA --force")
            frames.append(pd.DataFrame({"time": pd.to_datetime(ds["time"].values, utc=True), "o2_umolkg": ds[o2].values.astype(float),
                                        "temperature_c": ds["sea_water_temperature"].values.astype(float),
                                        # ooi depth: unesco 1983 from pressure, latitude
                                        "depth_m": eos80.depth_from_pressure(ds["sea_water_pressure"].values.astype(float), float(ds.attrs["geospatial_lat_min"])),
                                        **({"qartod_fail": qartod_fail(ds, qartod, fail)} if qartod else {})}))
            units = ds[o2].attrs.get("units")
    d = pd.concat(frames, ignore_index=True).sort_values("time", ignore_index=True)
    d.attrs["units"] = units
    return d


def read_dofsta_nc(paths, qartod=(), fail=None) -> pd.DataFrame:
    """dofsta netcdf to tidy table."""
    o2 = "corrected_dissolved_oxygen"
    d = read_files(paths, ("depth", o2), o2, qartod, fail, depth_m="depth", o2_umolkg=o2, temperature_c="sea_water_temperature").drop(columns="file")
    return d.astype({c: float for c in ("depth_m", "o2_umolkg", "temperature_c")})
