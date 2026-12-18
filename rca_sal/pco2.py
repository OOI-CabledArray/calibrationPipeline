"""SAMI-CO2 (PCO2W) seawater pCO2 against the cruise bottle pCO2 (OOI BGC guide §4.5.3), per OOINet request window.

Sensor samples (OOINet L1 pco2_seawater):
  - samples inside an OOI annotation with exclusion_flag are dropped (rca_sal.ooi_qc); QARTOD flags are not used;
  - a sample counts as stationary when the co-located profiler CTDPF moved at most `max_motion_dbar` over the `response_time_min` before
    it (the SAMI-CO2 response time, guide §4.1); only stationary samples are compared;
  - the CTDPF file OOINet delivers with the request carries pressure only; a sample's temperature is the SAMI thermistor's, the
    temperature the L1 pCO2 is computed at.
Bottles: the lab's in situ pCO2 (and DIC), assigned to a sensor by the cast start position (within `max_distance_km`). Samples
flagged questionable or bad (summary bits 3, 4), Niskins with a problem bit, and lab-commented samples are kept for display but not
used; replicate rows of one Niskin are averaged. The bottle pCO2 is recomputed at the sensor's temperature with PyCO2SYS from
DIC + pCO2 (constants of guide §4.5.3: Lueker 2000, Dickson 1990 KHSO4, Perez & Fraga 1987 KF, Lee 2010 borate; phosphate and
silicate in µmol/kg when measured), so a temperature mismatch between bottle and sensor does not appear as an offset.
Matching: for each usable bottle, the stationary samples of the window within `depth_tol_m` of its depth (by depth) or within
`temperature_tol_c` of its temperature (by temperature). offset = median(bottle - sensor median). The offset is reported as
warranted only when it exceeds the sensor accuracy plus the sensor's own variability at the matched samples (guide §4.5.3: no
correction when the bottle and the sensor envelopes overlap).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import ooi_qc, windows
from .eos80 import depth_from_pressure
from .instruments import BAD_NISKIN_BITS, BAD_SAMPLE_BITS
from .oxygen import flag_accepted, summary_flag_bits
from .profiler import read_files

CO2SYS_OPTIONS = {"opt_k_carbonic": 10, "opt_k_bisulfate": 1, "opt_k_fluoride": 2, "opt_total_borate": 2, "opt_pH_scale": 1}
CO2SYS_REFERENCES = {"opt_k_carbonic": "Lueker et al. 2000", "opt_k_bisulfate": "Dickson 1990", "opt_k_fluoride": "Perez and Fraga 1987",
                     "opt_total_borate": "Lee et al. 2010", "opt_pH_scale": "total scale"}


def bottle_usable(b: pd.DataFrame) -> pd.DataFrame:
    """add flag text and usability."""
    def judge(r) -> tuple[str, bool]:
        if pd.isna(r.pco2_uatm) or pd.isna(r.dic_umol_kg):
            return "no pCO2 or DIC value", False
        if isinstance(r.get("lab_comment"), str) and r.lab_comment.strip():
            return f"lab comment: {r.lab_comment.strip()}", False
        notes = []
        for col, bad in (("pco2_flag", BAD_SAMPLE_BITS), ("dic_flag", BAD_SAMPLE_BITS), ("niskin_flag", BAD_NISKIN_BITS)):
            if hit := (summary_flag_bits(r.get(col)) or set()) & bad:
                return f"{col.replace('_', ' ')} bits {sorted(hit)}", False
            if col != "niskin_flag" and flag_accepted(r.get(col), bad) is False:
                notes.append(f"{col.replace('_', ' ')} not marked acceptable")
        if summary_flag_bits(r.get("pco2_flag")) is None:
            notes.append("pCO2 not flagged")
        return "; ".join(notes) or "acceptable", True
    j = b.apply(judge, axis=1, result_type="expand")
    return b.assign(flag_text=j[0], usable=j[1].astype(bool))


def merge_replicates(b: pd.DataFrame) -> pd.DataFrame:
    """mean dic and pco2 per niskin."""
    rows = []
    for _, g in b.groupby("bottle_id", sort=False):
        use = g[g["usable"]] if g["usable"].any() else g
        r = use.iloc[0].copy()
        r["dic_umol_kg"], r["pco2_uatm"], r["n_replicates"] = use["dic_umol_kg"].mean(), use["pco2_uatm"].mean(), len(use)
        if len(use) > 1:
            r["flag_text"] = "; ".join(dict.fromkeys(use["flag_text"])) + f"; mean of {len(use)} replicates"
        rows.append(r)
    return pd.DataFrame(rows).reset_index(drop=True)


def bottle_pco2_at(b: pd.DataFrame, temperature_out) -> np.ndarray:
    """bottle pco2 from carbonate chemistry."""
    import PyCO2SYS as pyco2
    r = pyco2.sys(par1=b["dic_umol_kg"].to_numpy(float), par2=b["pco2_uatm"].to_numpy(float), par1_type=2, par2_type=4,
                  salinity=b["salinity_psu"].to_numpy(float), temperature=b["temperature_c"].to_numpy(float),
                  temperature_out=np.asarray(temperature_out, float), pressure=0, pressure_out=0,
                  total_phosphate=b["phosphate_umol_kg"].fillna(0).to_numpy(float), total_silicate=b["silicate_umol_kg"].fillna(0).to_numpy(float),
                  **CO2SYS_OPTIONS)
    return np.asarray(r["pCO2_out"], float)


def read_window(request_dir: Path, ref_des: str, response_time_min: float, max_motion_dbar: float, lat_deg: float) -> tuple[pd.DataFrame, list, list[Path]]:
    """sensor samples with ctd context."""
    pc = sorted(f for f in request_dir.glob("*.nc") if ref_des in f.name and "sami_data_record" in f.name and "_cal_" not in f.name)
    if not pc:
        return pd.DataFrame(), [], []
    s = read_files(pc, ("pco2_seawater", "pco2w_thermistor_temperature"), pco2_sensor_uatm="pco2_seawater", pressure_dbar="int_ctd_pressure",
                   thermistor_c="pco2w_thermistor_temperature", deployment="deployment").drop(columns="file")
    ctd_files = sorted(request_dir.glob("*CTDPF*.nc"))
    used = pc + ctd_files
    s["motion_dbar"], s["salinity_psu"] = np.nan, np.nan
    if ctd_files:
        p = read_files(ctd_files, ("sea_water_pressure",), p="sea_water_pressure").set_index("time")["p"]
        win = pd.Timedelta(minutes=response_time_min)
        s["motion_dbar"] = [p.loc[t - win:t].max() - p.loc[t - win:t].min() for t in s["time"]]
    s["temperature_c"] = s["thermistor_c"]
    s["stationary"] = s["motion_dbar"] <= max_motion_dbar
    s["depth_m"] = depth_from_pressure(s["pressure_dbar"].to_numpy(float), lat_deg)
    annotations, ann_files = windows.read_annotations(request_dir, ref_des)
    used += ann_files
    s = ooi_qc.mark_exclusions(s, annotations, ref_des)
    on = ooi_qc.annotations_on_samples(annotations, ref_des, s["time"])
    return s, on, used


def match(bottles: pd.DataFrame, s: pd.DataFrame, by: str, tol: float) -> pd.DataFrame:
    """matched stationary samples per bottle."""
    ok = s[s["stationary"].fillna(False) & ~s[ooi_qc.EXCLUDED] & s["pco2_sensor_uatm"].notna()]
    key = "depth_m" if by == "depth" else "temperature_c"
    rows = []
    for b in bottles.itertuples():
        m = ok[(ok[key] - getattr(b, key)).abs() <= tol]
        v, h = m["pco2_sensor_uatm"], (m["time"] - b.cast_start_utc).dt.total_seconds() / 3600
        rows.append({"bottle_id": b.bottle_id, "match_by": by, "n_samples": len(m), "sensor_median_uatm": v.median(), "sensor_std_uatm": v.std(ddof=1),
                     "sensor_min_uatm": v.min(), "sensor_max_uatm": v.max(), "sensor_temperature_c": m["temperature_c"].median(),
                     "sensor_salinity_psu": m["salinity_psu"].median(), "sensor_depth_m": m["depth_m"].median(), "hours_from_cast_min": h.min(),
                     "hours_from_cast_max": h.max()})
    out = bottles[["bottle_id"]].merge(pd.DataFrame(rows), on="bottle_id")
    have = out["sensor_temperature_c"].notna()
    out["bottle_pco2_at_sensor_t_uatm"] = np.nan
    if have.any():
        bb = bottles.set_index("bottle_id").loc[out.loc[have, "bottle_id"]]
        out.loc[have, "bottle_pco2_at_sensor_t_uatm"] = bottle_pco2_at(bb.reset_index(), out.loc[have, "sensor_temperature_c"])
    out["diff_uatm"] = out["bottle_pco2_at_sensor_t_uatm"] - out["sensor_median_uatm"]
    return out


def window_summary(m: pd.DataFrame, accuracy_uatm: float) -> dict:
    """offset of one window."""
    g = m[m["usable"] & m["diff_uatm"].notna()]
    if g.empty:
        return {"n_bottles_matched": 0, "offset_uatm": np.nan, "sensor_spread_uatm": np.nan, "envelope_uatm": np.nan, "correction_warranted": None}
    spread = float(np.nanmedian(g["sensor_std_uatm"])) if g["sensor_std_uatm"].notna().any() else 0.0
    off = float(g["diff_uatm"].median())
    env = accuracy_uatm + spread
    return {"n_bottles_matched": int(len(g)), "offset_uatm": off, "offset_relative": float(np.median(g["diff_uatm"] / g["sensor_median_uatm"])),
            "rmse_before_uatm": float(np.sqrt(np.mean(g["diff_uatm"] ** 2))),
            "rmse_after_uatm": float(np.sqrt(np.mean((g["diff_uatm"] - off) ** 2))),
            "sensor_spread_uatm": spread, "envelope_uatm": env, "correction_warranted": bool(abs(off) > env),
            "depth_min_m": float(g["depth_m"].min()), "depth_max_m": float(g["depth_m"].max())}
