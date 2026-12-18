"""solar elevation against geometry at noon."""
import numpy as np
import pandas as pd

from rca_sal.solar import sun_elevation_deg

LAT, LON = 44.5, -125.4
NOON_UTC_H = 12 - LON / 15            # solar noon, equation of time ignored


def _at(day: str, hours: float) -> float:
    return float(sun_elevation_deg(pd.DatetimeIndex([pd.Timestamp(day, tz="UTC") + pd.Timedelta(hours=hours)]), LAT, LON)[0])


def test_summer_solstice_noon_and_midnight():
    assert abs(_at("2024-06-20", NOON_UTC_H) - (90 - LAT + 23.44)) < 0.6
    assert abs(_at("2024-06-20", NOON_UTC_H + 12) - -(90 - LAT - 23.44)) < 0.6


def test_winter_solstice_noon():
    assert abs(_at("2024-12-21", NOON_UTC_H) - (90 - LAT - 23.44)) < 0.6


def test_vectorised():
    t = pd.date_range("2024-06-20", periods=48, freq="h", tz="UTC")
    e = sun_elevation_deg(t, LAT, LON)
    assert e.shape == (48,) and np.all(np.abs(e) <= 90)
