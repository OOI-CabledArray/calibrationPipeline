"""Profiler versus reference CTD: salinity offset and AN31 conductivity slope.

Profiler samples are averaged in depth bins, salinity is smoothed with a centred rolling mean, and the reference profile is interpolated
linearly onto the bin mid-points z_k. With s_k the binned profiler value and r_k the reference value:
    offset = median_k(s_k - r_k),   RMSE = sqrt(mean_k((s_k - r_k)^2)).
The AN31 slope is computed on the same bins (an31_slope).

Matched by temperature (match_by_temperature) the reference in bin k is the reference value at the profiler's own temperature instead of at its
depth, so a layer that moved up or down between the cast and the profile does not appear as sensor error. Only the water below a minimum depth
is compared: above it temperature does not identify the water.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict, field

import numpy as np
import pandas as pd

from . import correction
from .pss78 import conductivity_from_salinity, salinity_from_conductivity


def bin_and_smooth(depth, values: dict, bin_size: float = 1.0, smooth_window: int = 5,
                   smooth: tuple = ("salinity_psu",)) -> pd.DataFrame:
    """average variables in depth bins."""
    depth = np.asarray(depth, dtype=float)
    if depth.size == 0 or not np.isfinite(depth).any():
        raise ValueError("no finite depths to bin")
    edges = np.arange(0, np.nanmax(depth) + bin_size, bin_size)
    out = pd.DataFrame({k: np.asarray(v, dtype=float) for k, v in values.items()})
    out["_bin"] = pd.cut(depth, edges)
    g = out.groupby("_bin", observed=False)
    b = g.mean()
    b["n_samples"] = g.size()
    b.index = [iv.mid for iv in b.index]
    b.index.name = "depth_bin_m"
    for k in smooth:
        b[k] = b[k].rolling(smooth_window, center=True, min_periods=1).mean()
    return b


def reference_at(bin_depth, ref_depth, ref_value, extrapolate: bool = True) -> np.ndarray:
    """reference interpolated onto bin midpoints."""
    ref = pd.DataFrame({"d": np.asarray(ref_depth, dtype=float), "v": np.asarray(ref_value, dtype=float)})
    ref = ref[np.isfinite(ref["d"]) & np.isfinite(ref["v"])].sort_values("d")
    z = np.asarray(bin_depth, dtype=float)
    at = np.interp(z, ref["d"], ref["v"])
    return at if extrapolate else np.where((z < ref["d"].min()) | (z > ref["d"].max()), np.nan, at)


class NoMatch(ValueError):
    """too little profile matched by temperature."""


def temperature_curve(temperature, value, bin_c: float, max_spread: float) -> pd.Series:
    """reference value as function of temperature."""
    q = pd.DataFrame({"t": np.asarray(temperature, float), "v": np.asarray(value, float)}).dropna()
    g = q.groupby((q["t"] / bin_c).round())["v"]
    c = g.median()[g.quantile(0.95) - g.quantile(0.05) <= max_spread]
    c.index = c.index.to_numpy(float) * bin_c
    return c


def match_by_temperature(samples: pd.DataFrame, columns: list[str], value: str, ref_depth, ref_temperature, ref_value, spec: dict,
                         kind: str, bin_size: float = 1.0) -> tuple[pd.DataFrame, pd.Series]:
    """binned upcasts with reference values."""
    z, t, v = (np.asarray(a, float) for a in (ref_depth, ref_temperature, ref_value))
    lo, hi, margin, tb = spec["min_depth_m"], float(samples["depth_m"].max()), spec["reference_margin_m"], spec["temperature_bin_c"]
    deep = (z >= lo - margin) & (z <= hi + margin)
    curve = temperature_curve(t[deep], v[deep], tb, spec["max_reference_spread"])
    if curve.empty:
        raise NoMatch(f"the shipboard CTD has no unambiguous temperature below {lo:g} m")
    nodes, per, values = curve.index.to_numpy(), [], {}
    for k, u in samples.groupby("upcast_id") if "upcast_id" in samples else [(0, samples)]:
        b = bin_and_smooth(u["depth_m"], {c: u[c] for c in dict.fromkeys([*columns, value, "temperature_c"])}, bin_size, smooth=())
        x = b["temperature_c"].to_numpy()
        near = np.array([np.isfinite(q) and np.abs(nodes - q).min() <= tb for q in x])
        b["reference"] = np.where(near & (b.index.to_numpy(float) >= lo), np.interp(x, nodes, curve.to_numpy()), np.nan)
        ok = b["reference"].notna() & b[value].notna()
        if ok.any():
            values[int(k)] = float(np.median(correction.pointwise(kind, b.loc[ok, value], b.loc[ok, "reference"])))
        per.append(b)
    out = pd.concat(per).groupby(level=0).mean()
    matched = pd.concat(b.dropna(subset=["reference", value]) for b in per)
    if matched.index.nunique() < spec["min_bins"]:
        raise NoMatch(f"only {matched.index.nunique()} depth bins below {lo:g} m could be matched by temperature; {spec['min_bins']} are needed")
    both = matched.groupby(level=0)[[value, "reference"]].mean()         # averaged over the same upcasts
    out["reference"] = both["reference"].reindex(out.index)
    out.loc[both.index, value] = both[value]
    out["n_samples"] = pd.concat(per).groupby(level=0)["n_samples"].sum()
    return out, pd.Series(values, dtype=float)


@dataclass
class CorrectionResult:
    kind: str
    value: float                 # offset (additive) or gain (multiplicative)
    iqr: float                   # iqr of per-bin discrepancy
    rmse: float                  # rmse before correction
    n_bins: int
    depth_min_m: float
    depth_max_m: float
    rmse_after: float            # rmse after correction
    diffs: pd.Series = field(repr=False, default=None)

    def summary(self) -> dict:
        d = asdict(self)
        d.pop("diffs")
        return d


def estimate_correction(binned: pd.DataFrame, ref_depth, ref_value, col: str = "salinity_psu",
                        kind: str = "additive", extrapolate: bool = True, ref_at=None) -> CorrectionResult:
    """median discrepancy with iqr and rmse."""
    z = binned.index.to_numpy(dtype=float)
    ref_at = reference_at(z, ref_depth, ref_value, extrapolate) if ref_at is None else np.asarray(ref_at, float)
    sensor = binned[col].to_numpy()
    valid = np.isfinite(sensor) & np.isfinite(ref_at)
    if not valid.any():
        raise ValueError("no overlapping depth bins between profiler and reference")
    disc = correction.pointwise(kind, sensor[valid], ref_at[valid])
    value = float(np.median(disc))
    diff = sensor[valid] - ref_at[valid]
    q75, q25 = np.percentile(disc, [75, 25])
    after = correction.apply(kind, sensor[valid], value) - ref_at[valid]
    return CorrectionResult(kind, value, float(q75 - q25), float(np.sqrt(np.mean(diff ** 2))),
                            int(valid.sum()), float(z[valid].min()), float(z[valid].max()),
                            float(np.sqrt(np.mean(after ** 2))), pd.Series(diff, index=z[valid]))


def an31_slope(binned: pd.DataFrame, ref_depth, ref_sal, smooth_window: int = 5,
               col: str = "salinity_psu", offset: float | None = None, extrapolate: bool = True, ref_at=None) -> dict:
    """Sea-Bird AN31 conductivity slope with zero offset.

    alpha_k = profiler conductivity in bin k, beta_k = conductivity of the reference salinity at the profiler temperature and pressure
    (PSS-78), slope = sum(alpha_k beta_k) / sum(alpha_k^2).

    The salinity S(slope * C, T, P) is smoothed like the offset path, and both RMSEs are computed on the same bins against the same
    reference. Bins whose smoothed value comes only from bridging an empty bin are excluded. If `offset` is given, the RMSE after the
    additive offset on these bins is returned as `rmse_after_offset`.
    """
    z_all = binned.index.to_numpy(dtype=float)
    ref_all = reference_at(z_all, ref_depth, ref_sal, extrapolate) if ref_at is None else np.asarray(ref_at, float)
    need = ["conductivity_sm", "temperature_c", "pressure_dbar", col]
    ok = binned[need].notna().all(axis=1).to_numpy() & np.isfinite(ref_all)
    if not ok.any():
        raise ValueError("no bins with conductivity, temperature, pressure and reference")
    b = binned.loc[ok]
    alpha = b["conductivity_sm"].to_numpy()
    t, p = b["temperature_c"].to_numpy(), b["pressure_dbar"].to_numpy()
    beta = conductivity_from_salinity(ref_all[ok], t, p)
    slope = float(np.sum(alpha * beta) / np.sum(alpha ** 2))
    s_slope = pd.Series(np.nan, index=binned.index)
    s_slope[ok] = salinity_from_conductivity(alpha * slope, t, p)
    s_slope = s_slope.rolling(smooth_window, center=True, min_periods=1).mean()
    sensor = binned[col].to_numpy()
    both = ok & np.isfinite(s_slope.to_numpy())
    r_pre = sensor[both] - ref_all[both]
    r_post = s_slope.to_numpy()[both] - ref_all[both]
    r_off = sensor[both] - offset - ref_all[both] if offset is not None else None
    return {"slope": slope, "n_bins": int(both.sum()),
            "rmse_after_offset": float(np.sqrt(np.mean(r_off ** 2))) if r_off is not None else None,
            "rmse_before": float(np.sqrt(np.mean(r_pre ** 2))),
            "rmse_after": float(np.sqrt(np.mean(r_post ** 2))),
            "residual_median_after": float(np.median(r_post)),
            "salinity_slope_corrected": s_slope}
