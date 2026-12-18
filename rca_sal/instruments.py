"""match summary bottles to deployed instruments."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .eos80 import depth_from_pressure
from .oxygen import flag_accepted, summary_flag_bits, summary_number

ROV_CAST_BIT = 13                                  # flags.csv castflags: rov bottle sample
BAD_SAMPLE_BITS = {3, 4}                           # discretesampleflags: questionable, bad
BAD_NISKIN_BITS = {3, 4, 5, 6, 7}                  # niskin flags that exclude a bottle
# replicate flags count samples, not quality
REPLICATE_BITS = {1: "duplicate analysis of one sample", 2: "single sample", 3: "duplicate samples from one Niskin", 4: "triplicate samples from one Niskin"}
EARTH_RADIUS_KM = 6371.0
SENSOR_CLASSES = ("CTDPF", "CTDBP", "DOSTA", "DOFST")
_PLACEMENTS = {"SF": "shallow profiler", "PC": "200 m platform", "DP": "deep profiler", "SP": "surface-piercing profiler",
               "RID": "surface mooring", "LJ": "seafloor", "MJ": "seafloor"}
FIXED_DEPTH = {"200 m platform", "surface mooring", "seafloor"}


def instrument_code(rd: str) -> str:
    """short name from a reference designator."""
    return rd.split("-")[3]


def instrument_class(rd: str) -> str:
    """instrument class: ctd or oxygen."""
    return "CTD" if instrument_code(rd).startswith("CTD") else "oxygen"


def placement(rd: str) -> str:
    """instrument position from its node code."""
    name = next((name for prefix, name in _PLACEMENTS.items() if rd.split("-")[1].startswith(prefix)), None)
    if name is None:
        raise ValueError(f"unknown node code in {rd!r}")
    return name


def read_deployments(frames: list[pd.DataFrame]) -> pd.DataFrame:
    """ctd and oxygen deployments from asset management."""
    d = pd.concat(frames, ignore_index=True)
    d = d[d["Reference Designator"].str.split("-").str[3].str.startswith(SENSOR_CLASSES, na=False)]
    out = pd.DataFrame({"rd": d["Reference Designator"], "deployment": d["deploymentNumber"].astype(int),
                        "start": pd.to_datetime(d["startDateTime"], utc=True), "stop": pd.to_datetime(d["stopDateTime"], utc=True),
                        "lat": d["lat"].astype(float), "lon": d["lon"].astype(float), "depth_m": d["deployment_depth"].astype(float)})
    return out.sort_values(["rd", "deployment"]).reset_index(drop=True)


def distance_km(lat1, lon1, lat2, lon2):
    """great-circle distance in km."""
    p = np.pi / 180
    a = np.sin((np.asarray(lat2) - lat1) * p / 2) ** 2 + np.cos(lat1 * p) * np.cos(np.asarray(lat2) * p) * np.sin((np.asarray(lon2) - lon1) * p / 2) ** 2
    return 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(a))


STATUSES = ("accepted", "unflagged", "flagged", "none")      # best first


def sample_status(value: pd.Series, flag: pd.Series) -> list[str]:
    """summary flag status of a value."""
    name = {True: "accepted", None: "unflagged", False: "flagged"}
    return ["none" if pd.isna(v) else name[flag_accepted(f, BAD_SAMPLE_BITS)] for v, f in zip(value, flag)]


def prepare_summary(summary: pd.DataFrame) -> pd.DataFrame:
    """summary rows, fill values removed."""
    s = summary.copy()
    for c in ("Discrete Salinity [psu]", "Discrete Oxygen [mL/L]", "CTD Pressure [db]", "CTD Depth [m]"):
        s[c] = summary_number(s[c])
    s["time"] = pd.to_datetime(s["CTD Bottle Closure Time [UTC]"], utc=True, errors="coerce")
    s["bottle"] = s["Cruise"].astype(str) + "|" + s["Cast"].astype(str) + "|" + s["Niskin/Bottle Position"].astype(str)
    s["salinity_status"] = sample_status(s["Discrete Salinity [psu]"], s["Discrete Salinity Flag"])
    s["oxygen_status"] = sample_status(s["Discrete Oxygen [mL/L]"], s["Discrete Oxygen Flag"])
    s["niskin_ok"] = [flag_accepted(f, BAD_NISKIN_BITS) is True for f in s["Niskin Flag"]]
    s["rov"] = [ROV_CAST_BIT in (summary_flag_bits(f) or ()) for f in s["Cast Flag"]]
    z = depth_from_pressure(s["CTD Pressure [db]"], s["Start Latitude [degrees]"])
    s["depth_m"] = np.where(np.isfinite(z), z, s["CTD Depth [m]"])
    return s


EPOCH = pd.Timestamp("1970-01-01", tz="UTC")


def _hours(ts: pd.Series) -> np.ndarray:
    return ((ts - EPOCH) / pd.Timedelta(hours=1)).to_numpy(float)


def match_samples(summary: pd.DataFrame, deployments: pd.DataFrame, max_distance_km: float, max_distance_rov_km: float,
                  max_depth_difference_m: float, max_gap_hours: float) -> pd.DataFrame:
    """bottle and instrument pairs within limits."""
    s = prepare_summary(summary)
    s = s[s["time"].notna() & s["Start Latitude [degrees]"].notna() & s["Start Longitude [degrees]"].notna()].reset_index(drop=True)
    th, lat, lon, rov = _hours(s["time"]), s["Start Latitude [degrees]"].to_numpy(float), s["Start Longitude [degrees]"].to_numpy(float), s["rov"].to_numpy(bool)
    limit_km = np.where(rov, max_distance_rov_km, max_distance_km)
    pairs = []
    for rd, dep in deployments.groupby("rd", sort=True):
        fixed = placement(rd) in FIXED_DEPTH
        start = _hours(dep["start"])
        stop = np.where(dep["stop"].notna(), _hours(dep["stop"].fillna(EPOCH)), np.inf)
        gap = np.maximum(np.maximum(start[None, :] - th[:, None], th[:, None] - stop[None, :]), 0.0)
        k = gap.argmin(axis=1)
        g = gap[np.arange(len(th)), k]
        km = distance_km(dep["lat"].to_numpy(float)[k], dep["lon"].to_numpy(float)[k], lat, lon)
        dz = (s["depth_m"].to_numpy(float) - dep["depth_m"].to_numpy(float)[k])
        keep = (g <= max_gap_hours) & (km <= limit_km)
        if fixed:
            keep &= np.abs(dz) <= max_depth_difference_m
        pairs.append(s[keep].assign(rd=rd, deployment=dep["deployment"].to_numpy()[k][keep], distance_km=km[keep],
                                    depth_difference_m=np.abs(dz[keep]) if fixed else np.nan, gap_hours=g[keep],
                                    timing=np.where(g[keep] == 0, "deployed", "gap")))
    m = pd.concat(pairs, ignore_index=True)
    m["label_names_instrument"] = [any(c.strip() in (instrument_code(rd), rd.split("-")[0]) for c in str(lab).split(","))
                                   for rd, lab in zip(m["rd"], m["Target Asset"])]
    return m


def inventory(matches: pd.DataFrame) -> pd.DataFrame:
    """bottle counts per instrument and cruise."""
    rows = []
    for (rd, cruise, timing), g in matches.groupby(["rd", "Cruise", "timing"], sort=True):
        ok = g[g["niskin_ok"]]
        depth = g["depth_difference_m"]
        row = {"reference_designator": rd, "instrument": instrument_code(rd), "class": instrument_class(rd), "placement": placement(rd), "cruise": cruise,
               "year": int(g["time"].min().year), "timing": timing, "deployment": int(g["deployment"].iloc[0]), "bottles": int(g["bottle"].nunique()),
               "bottles_niskin_ok": int(ok["bottle"].nunique()), "rov_bottles": int(g.loc[g["rov"], "bottle"].nunique()),
               "distance_km_median": float(g["distance_km"].median()), "distance_km_max": float(g["distance_km"].max()),
               "depth_difference_m_median": float(depth.median()), "depth_difference_m_max": float(depth.max()),
               "gap_hours_median": float(g["gap_hours"].median()), "gap_hours_max": float(g["gap_hours"].max()),
               "label_names_instrument": bool(g["label_names_instrument"].all())}
        for variable in ("salinity", "oxygen"):
            if variable == "salinity" and instrument_class(rd) != "CTD":
                row.update({f"{variable}_{c}": np.nan for c in STATUSES})
                continue
            best = ok.groupby("bottle")[f"{variable}_status"].agg(lambda s: min(s, key=STATUSES.index))
            row.update({f"{variable}_{c}": int((best == c).sum()) for c in STATUSES})
        rows.append(row)
    return pd.DataFrame(rows)


def request_windows(matches: pd.DataFrame, gap_h: float, pad_h: float) -> pd.DataFrame:
    """request windows per instrument."""
    rows = []
    for rd, g in matches[matches["niskin_ok"]].groupby("rd", sort=True):
        t = g.drop_duplicates("bottle")["time"].sort_values().reset_index(drop=True)
        for _, c in t.groupby((t.diff() > pd.Timedelta(hours=gap_h)).cumsum()):
            rows.append({"rd": rd, "begin": c.min() - pd.Timedelta(hours=pad_h), "end": c.max() + pd.Timedelta(hours=pad_h), "bottles": len(c)})
    return pd.DataFrame(rows, columns=["rd", "begin", "end", "bottles"])


def merge_windows(win: pd.DataFrame, by: list[str], **agg) -> pd.DataFrame:
    """merge overlapping windows."""
    if win.empty:
        return win
    w = win.sort_values([*by, "begin"], ignore_index=True)
    last_end = w.groupby(by)["end"].cummax().groupby([w[k] for k in by]).shift()
    n = (~(w["begin"] <= last_end)).cumsum().rename("n")
    return w.groupby([*by, n]).agg({"begin": "first", "end": "max", **agg}).droplevel("n").reset_index()
