"""Carbonate-system bottle samples of the RCA cruises (guide §4.5.3).

Bottles come from the BCO-DMO merged discrete summaries (2015-2024) and, for cruises not in it, from the carbonate lab's
sample data joined to the shipboard sample log and the cruise discrete summary (cast start times). Every carbon value is
the lab's: DIC and pCO2 measured, pCO2 at in situ temperature; alkalinity and pH calculated by the lab from the two. Phosphate and
silicate are reported in µmol/L (uM) and converted to µmol/kg with the potential density at the bottle, as the oxygen conversion is.
Casts are assigned to a site later, by position (rca_sal.windows.assign_site); Target_Asset is kept for reference only.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from .eos80 import sigma_theta
from .oxygen import summary_number as _num


def column_name(c: str) -> str:
    """bco-dmo style summary column name."""
    return re.sub(r"\s*\[.*\]$", "", str(c)).strip().replace("/", "_").replace(" ", "_")


def _per_kg(umol_l, s, t, p):
    """µmol/l to µmol/kg using sigma-theta."""
    return np.asarray(umol_l, float) * 1000.0 / (sigma_theta(s, t, p) + 1000.0)


def read_bco_dmo(path) -> pd.DataFrame:
    """summary rows with a carbon sample."""
    d = pd.read_csv(path, low_memory=False)
    out = pd.DataFrame({
        "cruise": d["Cruise"], "cast": d["Cast"], "niskin": d["Niskin_Bottle_Position"].astype(str),
        "target_asset": d["Target_Asset"], "cast_start_utc": pd.to_datetime(d["Start_Time"], utc=True, errors="coerce"),
        "depth_m": _num(d["CTD_Depth"]), "pressure_dbar": _num(d["CTD_Pressure"]),
        "temperature_c": _num(d["CTD_Temperature_1"]), "salinity_psu": _num(d["CTD_Salinity_1"]),
        "dic_umol_kg": _num(d["Discrete_DIC"]), "pco2_uatm": _num(d["Discrete_pCO2"]),
        "dic_flag": d["Discrete_DIC_Flag"], "pco2_flag": d["Discrete_pCO2_Flag"], "niskin_flag": d["Niskin_Flag"],
        "alk_calc_umol_kg": _num(d["Calculated_Alkalinity"]), "ph_calc_total": _num(d["Calculated_pH"]),
        "phosphate_umol_l": _num(d["Discrete_Phosphate"]), "silicate_umol_l": _num(d["Discrete_Silicate"]),
        "latitude": _num(d["Start_Latitude"]), "longitude": _num(d["Start_Longitude"]), "source": "bco-dmo",
    })
    s, t, p = (out[c].to_numpy(float) for c in ("salinity_psu", "temperature_c", "pressure_dbar"))
    out["phosphate_umol_kg"] = _per_kg(out.pop("phosphate_umol_l"), s, t, p)
    out["silicate_umol_kg"] = _per_kg(out.pop("silicate_umol_l"), s, t, p)
    return out[out["dic_umol_kg"].notna() | out["pco2_uatm"].notna()].reset_index(drop=True)


def read_lab_cruise(sample_data_xlsx, sample_log_csv, summary_csv, cruise: str) -> pd.DataFrame:
    """one cruise of carbonate lab data."""
    x = pd.read_excel(sample_data_xlsx)
    x.columns = [str(c).split(" (")[0].strip() for c in x.columns]
    raw = pd.read_csv(sample_log_csv, header=None, dtype=str)
    hdr = raw.index[raw[1].eq("CTD ID")][0]
    log = pd.read_csv(sample_log_csv, skiprows=int(hdr), dtype=str)
    log["cast"] = log["CTD ID"].str.replace(f"{cruise}_", "", regex=False)
    s = pd.read_csv(summary_csv, low_memory=False)
    s.columns = [column_name(c) for c in s.columns]
    casts = s.drop_duplicates("Cast")[["Cast", "Start_Time", "Target_Asset", "Start_Latitude", "Start_Longitude"]].rename(columns={"Cast": "cast"})
    x = x.merge(log[["Sample Bottle Number", "cast", "Niskin Bottle Number"]], left_on="sampleID",
                right_on="Sample Bottle Number", how="left").merge(casts, on="cast", how="left")
    if x["Start_Time"].isna().any():
        raise ValueError(f"{cruise}: samples without a cast start time: {list(x.loc[x['Start_Time'].isna(), 'sampleID'])}")
    pc = next(c for c in x.columns if c.lower().startswith("pco2"))
    return pd.DataFrame({
        "cruise": cruise, "cast": x["cast"], "niskin": x["Niskin Bottle Number"].astype(str), "target_asset": x["Target_Asset"],
        "cast_start_utc": pd.to_datetime(x["Start_Time"], utc=True), "depth_m": _num(x["SampleD"]), "pressure_dbar": np.nan,
        "temperature_c": _num(x["SampleT"]), "salinity_psu": _num(x["SampleS"]),
        "dic_umol_kg": _num(x["TCO2"]), "pco2_uatm": _num(x[pc]), "dic_flag": None, "pco2_flag": None, "niskin_flag": None,
        "alk_calc_umol_kg": _num(x["alk"]), "ph_calc_total": _num(x["pHt"]), "phosphate_umol_kg": np.nan, "silicate_umol_kg": np.nan,
        "latitude": _num(x["Start_Latitude"]), "longitude": _num(x["Start_Longitude"]), "source": f"lab:{cruise}", "lab_comment": x.get("comments"),
    })
