"""Solar elevation, NOAA general solar position approximation (Spencer, 1971)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def sun_elevation_deg(times, lat_deg: float, lon_deg: float) -> np.ndarray:
    """Solar elevation in degrees (Spencer, 1971)."""
    t = pd.DatetimeIndex(pd.to_datetime(times, utc=True))
    doy = t.dayofyear.to_numpy()
    hour = (t.hour + t.minute / 60 + t.second / 3600).to_numpy()
    g = 2 * np.pi / 365 * (doy - 1 + (hour - 12) / 24)
    eqt = 229.18 * (0.000075 + 0.001868 * np.cos(g) - 0.032077 * np.sin(g) - 0.014615 * np.cos(2 * g) - 0.040849 * np.sin(2 * g))
    decl = (0.006918 - 0.399912 * np.cos(g) + 0.070257 * np.sin(g) - 0.006758 * np.cos(2 * g) + 0.000907 * np.sin(2 * g)
            - 0.002697 * np.cos(3 * g) + 0.00148 * np.sin(3 * g))
    tst = hour * 60 + eqt + 4 * lon_deg
    ha = np.radians(tst / 4 - 180)
    lat = np.radians(lat_deg)
    cz = np.sin(lat) * np.sin(decl) + np.cos(lat) * np.cos(decl) * np.cos(ha)
    return 90 - np.degrees(np.arccos(np.clip(cz, -1, 1)))
