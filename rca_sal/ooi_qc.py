"""ooi annotations and qartod flags."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd

EXCLUDED = "annotation_excluded"
QARTOD_FAIL = "qartod_fail"


def read_annotations(path) -> list[dict]:
    """annotations of an annotations file."""
    raw = json.loads(Path(path).read_text(encoding="utf8"))
    return [{k: v for k, v in a.items() if k != "source"} for a in (raw.get("annotations", []) if isinstance(raw, dict) else raw)]


def _utc(v):
    if v in (None, ""):
        return None
    t = pd.Timestamp(v)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def applies(a: dict, refdes: str | None) -> bool:
    """does an annotation concern this instrument."""
    if not refdes:
        return True
    site, node, sensor = refdes.split("-", 2)
    return all(a.get(k) in (None, v) for k, v in (("subsite", site), ("node", node), ("sensor", sensor)))


def _inside(times, a: dict) -> np.ndarray:
    t = pd.DatetimeIndex(times)
    m = np.ones(len(t), dtype=bool)
    if (s := _utc(a.get("start"))) is not None:
        m &= np.asarray(t >= s)
    if (e := _utc(a.get("stop"))) is not None:
        m &= np.asarray(t <= e)
    return m


def mark_exclusions(df: pd.DataFrame, annotations: list[dict], refdes: str | None) -> pd.DataFrame:
    """mark samples inside exclusion annotations."""
    ex = np.zeros(len(df), dtype=bool)
    for a in annotations or []:
        if a.get("exclusion_flag") and applies(a, refdes):
            ex |= _inside(df["time"], a)
    return df.assign(**{EXCLUDED: ex})


def drop_excluded(sub: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """samples outside exclusions, and count."""
    ex = sub[EXCLUDED].to_numpy(bool) if EXCLUDED in sub else np.zeros(len(sub), dtype=bool)
    return sub[~ex], int(ex.sum())


def qartod_fail(ds, names, fail) -> np.ndarray:
    """true where any listed qartod flag fails."""
    out = np.zeros(ds.sizes[ds["time"].dims[0]], dtype=bool)
    for name in names:
        if f"{name}_qartod_results" in ds:
            out |= np.asarray(ds[f"{name}_qartod_results"].values == fail)
    return out


def drop_qartod_fail(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """samples without a qartod fail, and count."""
    if QARTOD_FAIL not in df:
        return df, 0
    bad = df[QARTOD_FAIL].to_numpy(bool)
    return df.loc[~bad].drop(columns=QARTOD_FAIL).reset_index(drop=True), int(bad.sum())


def annotations_on_samples(annotations: list[dict], refdes: str | None, times) -> list[dict]:
    """annotations covering at least one sample."""
    out = []
    for a in annotations or []:
        if applies(a, refdes) and (n := int(_inside(times, a).sum())):
            out.append({"id": a.get("id"), "qc_flag": a.get("qc_flag"), "exclusion_flag": bool(a.get("exclusion_flag")),
                        "sensor": a.get("sensor"), "start": a.get("start"), "stop": a.get("stop"), "n_samples": n,
                        "annotation": a.get("annotation")})
    return out


def code_version(root: str | Path) -> dict:
    """git commit and dirty state."""
    def git(*args):
        try:
            r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return None
        return r.stdout.strip() if r.returncode == 0 else None
    status = git("status", "--porcelain", "--", "rca_sal", "scripts", "config")
    return {"git_commit": git("rev-parse", "HEAD"), "uncommitted_changes_in_code_or_config": None if status is None else bool(status)}
