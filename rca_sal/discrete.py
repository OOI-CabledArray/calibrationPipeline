"""autosal and samplelist workbook readers."""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd

from .instruments import BAD_NISKIN_BITS, BAD_SAMPLE_BITS, REPLICATE_BITS
from .oxygen import cast_rows, flag_accepted, summary_flag_bits, summary_number


def normalize_bottle_id(x) -> str:
    """normalise sample and bottle ids."""
    if isinstance(x, float) and x.is_integer():
        x = int(x)
    s = str(x).strip()
    m = re.fullmatch(r"(?:[A-Za-z]+[- ]*)?0*(\d+)(?:\.0+)?", s)
    return m.group(1) if m else s


ID_HEADERS = ("uw bottle id", "salt bottle #")


def read_autosal(path: str | Path) -> tuple[pd.DataFrame, dict]:
    """read the autosal analyses sheet."""
    ws = openpyxl.load_workbook(path, data_only=True, read_only=True).worksheets[0]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    header = {}
    for r in rows[:12]:
        for i, v in enumerate(r):
            if isinstance(v, str):
                key = v.strip().rstrip(":").lower()
                nxt = r[i + 1] if i + 1 < len(r) else None
                if key in ("std. batch no.", "k15 value", "salinity", "std. 2rt", "date", "analyst", "bath temp.", "client", "filename"):
                    header[key] = nxt
                elif v.startswith("Salinity Sample Analyses"):
                    header["instrument"] = v
    norm = lambda x: str(x).strip().lower() if x else ""  # noqa: E731
    hdr_i = next((i for i, r in enumerate(rows) if any(norm(x) in ID_HEADERS for x in r)), None)
    if hdr_i is None:
        raise ValueError(f"no bottle-ID column ({' / '.join(ID_HEADERS)}) found in {path}")
    hdr = [norm(x) for x in rows[hdr_i]]
    c = next(i for i, x in enumerate(hdr) if x in ID_HEADERS)
    c_rt = next((i for i, x in enumerate(hdr) if x.startswith("avg")), c + 1)
    c_sal = next((i for i, x in enumerate(hdr) if x == "salinity"), c + 2)
    c_note = next((i for i, x in enumerate(hdr) if x == "notes"), None)
    out = []
    for r in rows[hdr_i + 1:]:
        bid, rt, sal = r[c], r[c_rt], r[c_sal]
        note = r[c_note] if c_note is not None and len(r) > c_note else None
        if bid is None or not isinstance(sal, (int, float)):
            continue
        out.append({"bottle_id": normalize_bottle_id(bid), "ratio_2rt": rt, "salinity": float(sal), "autosal_note": note})
    df = pd.DataFrame(out)
    df["is_standard_check"] = ~df["bottle_id"].str.fullmatch(r"\d+")
    return df, header


def read_sample_list(path: str | Path, sheet: str = "SampleList") -> pd.DataFrame:
    """a sheet of the cast log."""
    rows = list(openpyxl.load_workbook(path, data_only=True, read_only=True)[sheet].iter_rows(values_only=True))
    df = pd.DataFrame(rows[1:], columns=rows[0])
    return df.dropna(how="all")


def salinity_samples_for_cast(sample_list: pd.DataFrame, cast: str) -> pd.DataFrame:
    """niskin position, depth and bottle number."""
    s = sample_list[(sample_list["Cast"] == cast) & sample_list["Salinity Bottle Number"].notna()]
    out = s[["Cast", "Niskin/Bottle Position", "Niskin Flag", "Target Depth", "Salinity Bottle Number",
             "Discrete Salinity Flag", "Discrete Salinity Replicate Flag"]].copy()
    out.columns = ["cast", "niskin", "niskin_flag", "target_depth_m", "sample_id", "salinity_flag", "replicate_flag"]
    out["niskin"] = out["niskin"].astype(int)
    out["sample_id"] = out["sample_id"].astype(str).str.strip().str.replace(r"\.0$", "", regex=True)
    out["bottle_id"] = out["sample_id"].map(normalize_bottle_id)
    return out.reset_index(drop=True)


def read_summary_salinity(path: str | Path, cast: str, niskin_ok_text: str, salinity_ok_text: str,
                          ctd_file: str | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """bottle salinity from a discrete summary."""
    d = cast_rows(pd.read_csv(path, low_memory=False, encoding_errors="replace"), cast, ctd_file)
    if d.empty:
        raise ValueError(f"cast {cast!r} is not in {path}")
    sal = summary_number(d["Discrete Salinity [psu]"])
    d = d.assign(sal=sal)[sal.notna()]

    def replicate_text(flag) -> str | None:
        return "; ".join(REPLICATE_BITS[k] for k in sorted(summary_flag_bits(flag) or ()) if k in REPLICATE_BITS) or None

    def flag_text(accepted: list, ok_text: str) -> str | None:
        return ok_text if True in accepted else None if set(accepted) == {None} else "not acceptable"

    d["s_ok"] = pd.Series([flag_accepted(f, BAD_SAMPLE_BITS) for f in d["Discrete Salinity Flag"]], d.index, object)
    rows = []
    for niskin, g in d.groupby(d["Niskin/Bottle Position"].astype(int), sort=True):
        good = [ok is not False for ok in g["s_ok"]]
        use = g[good] if any(good) else g
        first = g.iloc[0]
        rows.append({"cast": str(cast), "niskin": int(niskin), "niskin_flag": flag_text([flag_accepted(first["Niskin Flag"], BAD_NISKIN_BITS)], niskin_ok_text),
                     "target_depth_m": pd.to_numeric(first["CTD Depth [m]"], errors="coerce"), "sample_id": f"{cast} Niskin {int(niskin)}",
                     "salinity_flag": flag_text(list(use["s_ok"]), salinity_ok_text),
                     "replicate_flag": next((t for t in map(replicate_text, use["Discrete Salinity Replicate Flag"]) if t), None),
                     "bottle_id": str(int(niskin)), "salinity": float(use["sal"].mean()), "n_replicates": int(len(use))})
    out = pd.DataFrame(rows, columns=["cast", "niskin", "niskin_flag", "target_depth_m", "sample_id", "salinity_flag", "replicate_flag", "bottle_id",
                                      "salinity", "n_replicates"])
    autosal = pd.DataFrame({"bottle_id": out["bottle_id"], "ratio_2rt": np.nan, "salinity": out["salinity"],
                            "autosal_note": [f"mean of {n} replicate(s) in the discrete summary" for n in out["n_replicates"]], "is_standard_check": False})
    return out.drop(columns=["salinity", "n_replicates"]), autosal
