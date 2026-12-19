import json

import numpy as np
import xarray as xr
import zarr

from rca_sal import zarr_raw as Z

CFG = {"out_dir": "pulled", "index": "raw_index.json", "bucket": "b", "fill_below": -9e6,
       "variables": {"ctdpf_sbe43_sample": ["sea_water_practical_salinity"], "do_fast_sample": ["corrected_dissolved_oxygen"]},
       "replace": {"do_fast_sample": {"tolerance": 0.001, "samples_tolerance": 0.01}}}


def group(n=1000, chunk=128):
    g = zarr.open_group(zarr.storage.MemoryStore(), mode="w")
    t = 3.6e9 + np.arange(n, dtype=float)
    dep = np.where(np.arange(n) < 600, 4, 5)
    sal = 33 + np.arange(n) / 1000
    sal[10] = -9999999.0
    for name, x in (("time", t), ("deployment", dep), ("sea_water_practical_salinity", sal),
                    ("sea_water_practical_salinity_qartod_results", np.ones(n, "u1")), ("corrected_dissolved_oxygen", 200 + 0 * t)):
        a = g.create_array(name, shape=(n,), chunks=(chunk,), dtype=x.dtype)
        a[:] = x
    return g, t, sal


def row(t, sal, i0, i1, dep=4, kind="ctdpf_sbe43_sample", note=None):
    x = np.where(sal[i0:i1] > -9e6, sal[i0:i1], np.nan)
    v = "corrected_dissolved_oxygen" if kind == "do_fast_sample" else "sea_water_practical_salinity"
    x = 200 + 0 * x if kind == "do_fast_sample" else x
    ok = x[np.isfinite(x)]
    return {"file": f"deployment{dep:04d}_X_{i0}.nc", "site": "RS03AXPS", "instrument": "CTDPFA", "stream": f"A-streamed-{kind}",
            "store": "A-streamed-ctdpf_sbe43_sample", "store_note": note, "deployment": dep, "sha256": "0" * 64, "used_by": ["2015/salinity"],
            "year": 2084, "t_first": t[i0], "t_last": t[i1 - 1], "n_samples": i1 - i0,
            "variables": {v: {"n": int(ok.size), "min": float(ok.min()), "max": float(ok.max()), "mean": float(ok.mean())}}}


def test_locate_finds_window_across_chunks():
    g, t, _ = group()
    s = Z.Store("b", "A", g)
    assert s.locate(t[100] - 1e-6, t[400] + 1e-6) == (100, 401)
    assert s.locate(t[0] - 50, t[3]) == (0, 4)
    assert s.locate(t[-1] + 5, t[-1] + 9) == (1000, 1000)


def test_pull_writes_netcdf_and_matches_the_index(tmp_path):
    g, t, sal = group()
    r = row(t, sal, 5, 300)
    res = Z.pull(tmp_path, CFG, r, Z.Store("b", "A", g))
    assert res["outcome"] == "same" and res["n_samples"] == 295
    with xr.open_dataset(tmp_path / res["path"]) as d:
        assert d.sizes["time"] == 295 and "sea_water_practical_salinity_qartod_results" in d and d.attrs["replaces_file"] == r["file"]
    assert json.loads((tmp_path / "pulled" / "checks.json").read_text())[r["file"]]["outcome"] == "same"


def test_pull_keeps_only_the_files_deployment(tmp_path):
    g, t, sal = group()
    r = row(t, sal, 550, 650)                                # crosses into deployment 5
    res = Z.pull(tmp_path, CFG, r, Z.Store("b", "A", g))
    assert res["n_samples"] == 50 and res["outcome"] == "differs" and "samples 50" in res["detail"]


def test_replaced_stream_is_close_within_tolerance():
    r = row(np.arange(1000.0), np.full(1000, 1.0), 0, 1000, kind="do_fast_sample", note="other stream")
    got = {"n_samples": 1004, "variables": {"corrected_dissolved_oxygen": {"n": 1004, "min": 200.0, "max": 200.0, "mean": 200.01}}}
    assert Z.compare(r, got, CFG["replace"]["do_fast_sample"])[0] == "close"
    assert Z.compare(r, got)[0] == "differs"
    got["variables"]["corrected_dissolved_oxygen"]["mean"] = 201.0
    assert Z.compare(r, got, CFG["replace"]["do_fast_sample"])[0] == "differs"


def test_select_filters():
    rows = [{"site": "RS03AXPS", "instrument": "CTDPFA", "year": 2015, "used_by": ["2015/salinity"]},
            {"site": "RS01SBPS", "instrument": "NUTNRA", "year": 2021, "used_by": ["2021-RS01SBPS/nitrate"]},
            {"site": "RS01SBPS", "instrument": "FLORTD", "year": 2021, "used_by": ["chlorophyll"]}]
    assert len(Z.select(rows, sites=["rs01sbps"])) == 2
    assert Z.select(rows, runs=["2021-RS01SBPS"]) == [rows[1]]
    assert Z.select(rows, runs=["2021-RS01SBPS/oxygen"]) == []
    assert Z.select(rows, instruments=["flortd"], years=["2021"]) == [rows[2]]


def test_last_digit_changes_are_close_not_same():
    r = row(np.arange(1000.0), 33 + np.arange(1000.0) / 1000, 0, 1000)
    v = dict(r["variables"]["sea_water_practical_salinity"])
    got = {"n_samples": 1000, "variables": {"sea_water_practical_salinity": {**v, "mean": v["mean"] * (1 + 4e-8)}}}
    assert Z.compare(r, got, {"tolerance": 1e-6, "samples_tolerance": 0.0})[0] == "close"
    got["n_samples"] = 999
    assert Z.compare(r, got, {"tolerance": 1e-6, "samples_tolerance": 0.0})[0] == "differs"


def test_pulled_time_is_seconds_since_1900(tmp_path):
    g, t, sal = group()
    res = Z.pull(tmp_path, CFG, row(t, sal, 5, 300), Z.Store("b", "A", g))
    with xr.open_dataset(tmp_path / res["path"], decode_times=False) as d:
        assert d["time"].attrs["units"].startswith("seconds since 1900-01-01")
        np.testing.assert_allclose(d["time"].values, t[5:300])
