"""Shallow-profiler chlorophyll fluorometers (FLORT) against the cruise extracted chlorophyll, per OOINet request window.

Bottles: Discrete_Chlorophyll of the OOI RCA discrete summaries (BCO-DMO dataset 1001459, 2015-2024; later cruises from the
FinalSummaries). Method (BCO-DMO dataset description and cruise READMEs): acetone extraction on board, fluorometric detection on a
Turner Designs TD-700 by the University of Washington Marine Chemistry Laboratory, JGOFS core-measurement protocols (UNESCO 1994);
detection limit 0.02 µg/L. Replicate rows of one Niskin are averaged. A bottle is used when its fluorescence flag carries
"acceptable" and neither "questionable" nor "bad" (bits 2, 3, 4), and its Niskin has no problem bit; values below the
detection limit are kept but cannot enter the gain. Bottles are assigned to a site by position (cast start within
`max_distance_km` of the fluorometer's median deployment position), not by the summary's target-asset label.

Sensor samples (OOINet L1 fluorometric_chlorophyll_a, the factory scale factor and dark counts applied):
  - samples inside an OOI annotation with exclusion_flag are dropped (rca_sal.ooi_qc); QARTOD flags are not used;
  - only night samples are compared: in daylight, non-photochemical quenching lowers the in situ fluorescence per unit
    chlorophyll near the surface (Roesler et al. 2017), while the extracted bottle value is not affected; night is the sun below
    `night_sun_elevation_deg` at the sample's time and the site position (NOAA solar-position approximation);
  - depth from the co-located CTDPF pressure (EOS-80).
In situ dark (OOI BGC guide §5.5.4): the minimum of each profile below `deep_dark_min_depth_m` (the profiler's deep leg, where
the bottles show near-zero chlorophyll), and the median of the first `dark_first_profiles` of those minima in the window; a
profile ends where the profiler leaves that depth or the samples stop for more than `profile_gap_min`. The minimum is taken over
the profile's 1 m depth-bin medians, not single samples: the guide's rule comes from floats that report about one value per
metre, while this fluorometer logs about one per second, whose lowest single values are noise and spikes. The dark is subtracted
from every sensor value before the comparison.
Matching: for each bottle, the night samples of the window within `depth_tol_m` of its depth; sensor value = their median minus
the dark. Gain: median of bottle / (sensor - dark) over pairs where both exceed `min_chl_ratio_ug_l`
(chl_corrected = gain x (sensor - dark)). The factory calibration of these fluorometers is known to overestimate extracted
chlorophyll by about a factor of two on average, with large regional and seasonal spread (Roesler et al. 2017), so the gain is
reported per window, not imposed. Fluorescence per unit chlorophyll also varies with species, light history and nutrient state,
so a gain from one cruise describes those days, not the deployment.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import ooi_qc, windows
from .carbon import column_name
from .eos80 import depth_from_pressure
from .instruments import BAD_NISKIN_BITS, BAD_SAMPLE_BITS
from .oxygen import flag_accepted, summary_flag_bits, summary_number as _num
from .profiler import read_files
from .solar import sun_elevation_deg


def read_summary(path, source: str) -> pd.DataFrame:
    """rows of a discrete summary."""
    d = pd.read_csv(path, low_memory=False)
    d.columns = [column_name(c) for c in d.columns]
    d = d.rename(columns={"Niskin_Bottle_Position": "niskin"})
    chl = _num(d["Discrete_Chlorophyll"])
    d = d[chl.notna()]
    return pd.DataFrame({
        "cruise": d["Cruise"].astype(str).str.strip(), "cast": d["Cast"].astype(str).str.strip(), "niskin": d["niskin"].astype(str).str.strip(),
        "cast_start_utc": pd.to_datetime(d["Start_Time"], utc=True, errors="coerce"),
        "latitude": _num(d["Start_Latitude"]), "longitude": _num(d["Start_Longitude"]),
        "depth_m": _num(d["CTD_Depth"]), "pressure_dbar": _num(d["CTD_Pressure"]),
        "chl_ug_l": _num(d["Discrete_Chlorophyll"]), "phaeo_ug_l": _num(d["Discrete_Phaeopigment"]),
        "ctd_fluorescence": _num(d["CTD_Fluorescence"]) if "CTD_Fluorescence" in d else np.nan,
        "chl_flag": d["Discrete_Fluorescence_Flag"], "replicate_flag": d["Discrete_Fluorescence_Replicate_Flag"],
        "niskin_flag": d["Niskin_Flag"], "target_asset": d["Target_Asset"], "source": source,
    })


def bottles(rows: pd.DataFrame, detection_limit: float) -> pd.DataFrame:
    """one row per niskin, replicates averaged."""
    g = rows.assign(bottle_id=rows["cruise"] + "/" + rows["cast"] + "/" + rows["niskin"]).groupby("bottle_id", sort=False)
    out = g.first().assign(chl_ug_l=g["chl_ug_l"].mean(), chl_replicate_sd=g["chl_ug_l"].std(ddof=1), n_replicates=g["chl_ug_l"].size(),
                           phaeo_ug_l=g["phaeo_ug_l"].mean(), chl_flag=g["chl_flag"].agg(lambda s: ";".join(sorted(set(map(str, s))))))

    def judge(r) -> tuple[str, bool]:
        for col, bad in (("chl_flag", BAD_SAMPLE_BITS), ("niskin_flag", BAD_NISKIN_BITS)):
            for f in str(r[col]).split(";"):
                if hit := (summary_flag_bits(f) or set()) & bad:
                    return f"{col.replace('_', ' ')} bits {sorted(hit)}", False
                if col == "chl_flag" and flag_accepted(f, bad) is False:
                    return "chlorophyll not marked acceptable", False
        notes = []
        if r["chl_ug_l"] < detection_limit:
            notes.append(f"below the detection limit ({detection_limit} µg/L)")
        if r["n_replicates"] > 1:
            notes.append(f"mean of {int(r['n_replicates'])} replicates")
        return "; ".join(notes) or "acceptable", True
    j = out.apply(judge, axis=1, result_type="expand")
    return out.assign(flag_text=j[0], usable=j[1].astype(bool)).reset_index()


def read_window(request_dir: Path, ref_des: str, lat_deg: float, lon_deg: float, night_deg: float) -> tuple[pd.DataFrame, list, list[Path]]:
    """sensor samples of one request."""
    fl = sorted(f for f in request_dir.glob("*.nc") if ref_des in f.name and "flort_d_data_record" in f.name)
    if not fl:
        return pd.DataFrame(), [], []
    s = read_files(fl, chl_sensor_ug_l="fluorometric_chlorophyll_a", raw_signal_chl="raw_signal_chl", pressure_dbar="int_ctd_pressure")
    s["depth_m"] = depth_from_pressure(s["pressure_dbar"].to_numpy(float), lat_deg)
    s["sun_elevation_deg"] = sun_elevation_deg(s["time"], lat_deg, lon_deg)
    s["night"] = s["sun_elevation_deg"] < night_deg
    annotations, ann_files = windows.read_annotations(request_dir, ref_des)
    s = ooi_qc.mark_exclusions(s, annotations, ref_des)
    return s, ooi_qc.annotations_on_samples(annotations, ref_des, s["time"]), fl + ann_files


def in_situ_dark(s: pd.DataFrame, min_depth_m: float, first: int, gap_min: float) -> tuple[float, int]:
    """dark offset from profile minima."""
    v = s[~s[ooi_qc.EXCLUDED] & s["chl_sensor_ug_l"].notna() & s["depth_m"].notna()]
    deep = v["depth_m"] >= min_depth_m
    leg = (deep.ne(deep.shift()) | v["time"].diff().gt(pd.Timedelta(minutes=gap_min))).cumsum()
    d = v[deep].assign(leg=leg[deep], bin=np.floor(v.loc[deep, "depth_m"]))
    mins = d.groupby(["leg", "bin"])["chl_sensor_ug_l"].median().groupby(level="leg", sort=True).min()
    return float(mins.iloc[:first].median()), len(mins)


def match(b: pd.DataFrame, s: pd.DataFrame, depth_tol_m: float, dark: float) -> pd.DataFrame:
    """one row per bottle, night samples."""
    valid = ~s[ooi_qc.EXCLUDED] & s["chl_sensor_ug_l"].notna() & s["depth_m"].notna()
    ok, day = s[valid & s["night"]], s[valid & ~s["night"]]
    rows = []
    for r in b.itertuples():
        m, dm = (x[(x["depth_m"] - r.depth_m).abs() <= depth_tol_m] if pd.notna(r.depth_m) else x.iloc[:0] for x in (ok, day))
        h = (m["time"] - r.cast_start_utc).dt.total_seconds() / 3600
        rows.append({"bottle_id": r.bottle_id, "n_samples": len(m),
                     "sensor_median_ug_l": m["chl_sensor_ug_l"].median(), "sensor_q25_ug_l": m["chl_sensor_ug_l"].quantile(0.25),
                     "sensor_q75_ug_l": m["chl_sensor_ug_l"].quantile(0.75), "sensor_day_median_ug_l": dm["chl_sensor_ug_l"].median(),
                     "n_day_samples": len(dm), "hours_from_cast_min": h.min(), "hours_from_cast_max": h.max()})
    out = pd.DataFrame(rows)
    chl = b.set_index("bottle_id").loc[out["bottle_id"], "chl_ug_l"].to_numpy()
    out["sensor_dark_corrected_ug_l"] = out["sensor_median_ug_l"] - (dark if np.isfinite(dark) else 0.0)
    out["ratio"] = chl / out["sensor_dark_corrected_ug_l"]
    out["diff_ug_l"] = chl - out["sensor_dark_corrected_ug_l"]
    return out


def window_summary(m: pd.DataFrame, s: pd.DataFrame, min_chl: float, deep_min_depth_m: float, dark: float, n_dark_profiles: int) -> dict:
    """gain of one window."""
    deep = s[s["night"] & ~s[ooi_qc.EXCLUDED] & (s["depth_m"] >= deep_min_depth_m)]["chl_sensor_ug_l"]
    base = {"sensor_dark_ug_l": dark, "n_dark_profiles": n_dark_profiles,
            "sensor_deep_median_ug_l": float(deep.median()), "n_deep_samples": int(len(deep)),
            "n_night_samples": int((s["night"] & ~s[ooi_qc.EXCLUDED]).sum())}
    g = m[m["usable"] & m["sensor_dark_corrected_ug_l"].notna()]
    r = g[(g["chl_ug_l"] > min_chl) & (g["sensor_dark_corrected_ug_l"] > min_chl)]
    if r.empty:
        return {**base, "n_bottles_matched": int(len(g)), "n_bottles_gain": 0, "gain": np.nan}
    gain = float(r["ratio"].median())
    out = {**base, "n_bottles_matched": int(len(g)), "n_bottles_gain": int(len(r)), "gain": gain,
           "gain_q25": float(r["ratio"].quantile(0.25)), "gain_q75": float(r["ratio"].quantile(0.75)),
           "rmse_before_ug_l": float(np.sqrt(np.mean(g["diff_ug_l"] ** 2))),
           "rmse_after_ug_l": float(np.sqrt(np.mean((g["chl_ug_l"] - gain * g["sensor_dark_corrected_ug_l"]) ** 2))),
           "depth_min_m": float(g["depth_m"].min()), "depth_max_m": float(g["depth_m"].max())}
    if len(g) >= 3:
        x, y = g["sensor_dark_corrected_ug_l"].to_numpy(float), g["chl_ug_l"].to_numpy(float)
        out["ols_slope"], out["ols_intercept_ug_l"] = (float(v) for v in np.polyfit(x, y, 1))
        out["r2"] = float(np.corrcoef(x, y)[0, 1] ** 2)
    return out
