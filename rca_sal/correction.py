"""correction kinds and time interpolation."""
from __future__ import annotations

import numpy as np
import pandas as pd

KINDS = ("additive", "multiplicative")


def _check(kind: str) -> None:
    if kind not in KINDS:
        raise ValueError(f"unknown correction kind {kind!r}; expected one of {KINDS}")


def pointwise(kind: str, sensor, reference) -> np.ndarray:
    """per-bin discrepancy; median is correction."""
    _check(kind)
    s, r = np.asarray(sensor, dtype=float), np.asarray(reference, dtype=float)
    return s - r if kind == "additive" else r / s


def apply(kind: str, raw, value):
    _check(kind)
    return raw - value if kind == "additive" else raw * value


def interpolate_value(t1, t2, v1: float, v2: float, times) -> np.ndarray:
    """linear interpolation between two points."""
    # pandas 3 infers resolution; use ns
    t = pd.DatetimeIndex(pd.to_datetime(times, utc=True)).as_unit("ns").asi8
    edge = [pd.Timestamp(x).as_unit("ns").value for x in (t1, t2)]
    return np.interp(t, edge, [v1, v2])
