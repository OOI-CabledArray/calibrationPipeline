"""calibrate() on saved slices of the stores."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "package"))
import rca_calibration as rc  # noqa: E402

PACKAGE = ROOT / "data_package"
SLICES = sorted((ROOT / "tests" / "data" / "zarr").glob("*.zarr"))
pytestmark = pytest.mark.skipif(not (PACKAGE / "segments.csv").is_file(), reason="no package built")


def store_of(path: Path) -> str:
    return path.name.removesuffix(".zarr")


def expected(ds: xr.Dataset, store: str, name: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """flags, levels and values built independently."""
    seg = rc.segments(PACKAGE)
    seg = seg[(seg["store"] == store) & (seg["zarr_variable"] == name)]
    time, dep, x = ds["time"].values, ds["deployment"].values, ds[name].values.astype("float64")
    flag, level, out = np.zeros(len(time), "uint8"), np.zeros(len(time), "uint8"), np.full(len(time), np.nan)
    for r in seg.itertuples():
        m = (dep == r.deployment) & (time >= r.start_utc.to_datetime64()) & (time < r.stop_utc.to_datetime64())
        flag[m], level[m] = r.flag, r.level
        if r.flag == 1:
            out[m] = x[m]
        elif r.flag == 2:
            out[m] = x[m] + r.value if r.method == "add" else x[m] * r.value
    if f"{name}_qartod_results" in ds:
        bad = (ds[f"{name}_qartod_results"].values == rc.QARTOD_FAIL) & np.isin(flag, [1, 2])
        flag[bad], out[bad] = 5, np.nan
    return flag, level, out


def test_slices_exist():
    assert len(SLICES) >= 4


@pytest.mark.parametrize("path", SLICES, ids=store_of)
@pytest.mark.parametrize("lazy", [True, False], ids=["dask", "memory"])
def test_flags_levels_and_values_match_the_segments(path, lazy):
    ds = xr.open_zarr(path)
    if not lazy:
        ds = ds.load()
    out = rc.calibrate(ds, store=store_of(path), package=PACKAGE).compute()
    names = sorted(set(rc.segments(PACKAGE).query("store == @store_of(@path)")["zarr_variable"]) & set(ds.data_vars))
    assert names
    for name in names:
        flag, level, value = expected(ds.load(), store_of(path), name)
        np.testing.assert_array_equal(out[f"{name}_calibration_flag"].values, flag)
        np.testing.assert_array_equal(out[f"{name}_calibration_level"].values, level)
        np.testing.assert_array_equal(out[f"{name}_calibrated"].values, value)
        assert out[f"{name}_calibration_flag"].dtype == np.uint8 and out[f"{name}_calibration_level"].dtype == np.uint8
        xr.testing.assert_identical(out[name].load(), xr.open_zarr(path)[name].load())


def test_every_flag_is_exercised():
    seen = set()
    for path in SLICES:
        out = rc.calibrate(xr.open_zarr(path), store=store_of(path), package=PACKAGE)
        for v in out.data_vars:
            if v.endswith("_calibration_flag"):
                seen |= set(np.unique(out[v].values).tolist())
    assert seen == set(rc.FLAGS)


def test_suspect_is_treated_as_pass():
    n = 0
    for path in SLICES:
        ds = xr.open_zarr(path).load()
        out = rc.calibrate(ds, store=store_of(path), package=PACKAGE)
        for name in [v.removesuffix("_calibration_flag") for v in out.data_vars if v.endswith("_calibration_flag")]:
            if f"{name}_qartod_results" in ds:
                m = ds[f"{name}_qartod_results"].values == 3
                n += int(m.sum())
                assert np.isin(out[f"{name}_calibration_flag"].values[m], [0, 1, 2, 3, 4, 6, 7, 8]).all()
    assert n > 0


def test_flag_attributes_list_every_flag():
    path = SLICES[0]
    out = rc.calibrate(xr.open_zarr(path), store=store_of(path), package=PACKAGE)
    for v in [v for v in out.data_vars if v.endswith("_calibration_flag")]:
        a = out[v].attrs
        assert list(a["flag_values"]) == list(rc.FLAGS) and a["flag_meanings"].split() == list(rc.FLAGS.values())


def test_without_qartod_variable_no_flag_5():
    path = next(p for p in SLICES if "NUTNRA" in p.name)
    ds = xr.open_zarr(path).load()
    out = rc.calibrate(ds.drop_vars("salinity_corrected_nitrate_qartod_results"), store=store_of(path), package=PACKAGE)
    assert 5 not in set(np.unique(out["salinity_corrected_nitrate_calibration_flag"].values).tolist())


def test_segments_cover_time_without_overlap():
    seg = rc.segments(PACKAGE)
    for _, g in seg.groupby(["store", "zarr_variable", "deployment"]):
        g = g.sort_values("start_utc")
        assert (g["start_utc"].to_numpy()[1:] >= g["stop_utc"].to_numpy()[:-1]).all()
        assert (g["stop_utc"] > g["start_utc"]).all()
    assert pd.api.types.is_datetime64_dtype(seg["start_utc"])
