"""seafloor ctd offsets and gains."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import eos80, ooi_qc
from .oxygen import summary_number
from .profiler import read_files

USABLE = ("accepted", "unflagged")                 # discrete-sample statuses used (instruments.sample_status)
INSTRUMENT_VARIABLES = {"salinity": "sea_water_practical_salinity", "oxygen": "corrected_dissolved_oxygen",
                        "pressure": "sea_water_pressure", "temperature": "sea_water_temperature"}


def read_instrument(path) -> pd.DataFrame:
    """one ooinet seafloor ctd file."""
    d = read_files(path, INSTRUMENT_VARIABLES.values(), **INSTRUMENT_VARIABLES)
    return d.drop(columns="file").dropna(subset=["time"]).reset_index(drop=True)


def bottle_table(matches: pd.DataFrame) -> pd.DataFrame:
    """reference values per instrument, bottle."""
    m = matches[matches["niskin_ok"]].copy()
    for c in ("CTD Salinity 1 [psu]", "CTD Temperature 1 [deg C]", "CTD Pressure [db]"):
        m[c] = summary_number(m[c])
    m["o2_umolkg"] = eos80.oxygen_mll_to_umolkg(m["Discrete Oxygen [mL/L]"], m["CTD Salinity 1 [psu]"], m["CTD Temperature 1 [deg C]"], m["CTD Pressure [db]"])
    m["sal_ref"] = m["Discrete Salinity [psu]"].where(m["salinity_status"].isin(USABLE))
    m["o2_ref"] = m["o2_umolkg"].where(m["oxygen_status"].isin(USABLE))
    g = m.groupby(["rd", "bottle"], sort=True)
    same = ("time", "deployment", "timing", "rov", "distance_km", "depth_difference_m", "gap_hours", "label_names_instrument")
    return g.agg(cruise=("Cruise", "first"), cast=("Cast", "first"), **{c: (c, "first") for c in same},
                 salinity_bottle=("sal_ref", "mean"), n_salinity_replicates=("sal_ref", "count"),
                 oxygen_bottle_umolkg=("o2_ref", "mean"), n_oxygen_replicates=("o2_ref", "count"),
                 ctd_salinity_at_bottle=("CTD Salinity 1 [psu]", "mean")).reset_index()


def window_values(inst: pd.DataFrame, times, half_window: pd.Timedelta, annotations=(), refdes=None) -> pd.DataFrame:
    """median, iqr and count."""
    inst, n_excl = ooi_qc.drop_excluded(ooi_qc.mark_exclusions(inst, list(annotations), refdes))
    t = inst["time"].dt.tz_convert("UTC").dt.tz_localize(None).to_numpy("datetime64[ns]")
    rows = []
    for tb in pd.to_datetime(pd.Series(times), utc=True):
        tb = tb.tz_localize(None)
        lo = np.searchsorted(t, (tb - half_window).to_datetime64())
        hi = np.searchsorted(t, (tb + half_window).to_datetime64(), side="right")
        w = inst.iloc[lo:hi]
        row = {"n_samples": len(w), "n_annotation_excluded": n_excl}
        for k in INSTRUMENT_VARIABLES:
            row |= {f"inst_{k}": float(w[k].median()), f"inst_{k}_iqr": float(w[k].quantile(0.75) - w[k].quantile(0.25))}
        rows.append(row)
    return pd.DataFrame(rows)


def compare(bottles: pd.DataFrame, values: pd.DataFrame) -> pd.DataFrame:
    """bottle table with differences."""
    b = pd.concat([bottles.reset_index(drop=True), values.reset_index(drop=True)], axis=1)
    b["salinity_offset"] = b["salinity_bottle"] - b["inst_salinity"]
    b["ctd_minus_instrument"] = b["ctd_salinity_at_bottle"] - b["inst_salinity"]
    b["oxygen_gain"] = b["oxygen_bottle_umolkg"] / b["inst_oxygen"]
    return b


def deployment_summary(b: pd.DataFrame) -> pd.DataFrame:
    """per instrument and deployment results."""
    def stats(x: pd.Series, name: str) -> dict:
        return {f"n_{name}": len(x), f"{name}_median": float(x.median()), f"{name}_iqr": float(x.quantile(0.75) - x.quantile(0.25)),
                f"{name}_min": float(x.min()), f"{name}_max": float(x.max())}
    rows = []
    for (rd, dep), g in b.groupby(["rd", "deployment"], sort=True):
        rows.append({"reference_designator": rd, "deployment": int(dep), "first_bottle": g["time"].min(), "last_bottle": g["time"].max(),
                     "cruises": ",".join(sorted(g["cruise"].unique())),
                     **stats(g["salinity_offset"].dropna(), "salinity_offset"), **stats(g["oxygen_gain"].dropna(), "oxygen_gain")})
    return pd.DataFrame(rows)
