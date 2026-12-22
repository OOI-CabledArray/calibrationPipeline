"""DOFSTA gain: EOS-80 conversion, Winkler reading, and exact reproduction of the notebook T1 (Aug 2025)."""
import numpy as np
import pandas as pd
import pytest
import xarray as xr

from rca_sal import calibrate as cal, correction, eos80, oxygen as ox, profiler, seabird
from tests import notebook_reference_o2 as M
from tests.conftest import CFG, Y25, resolve_spec

O = Y25["oxygen"]


def p(role):
    if role == "dofsta_nc" and role not in O["inputs"]:
        return resolve_spec(O["replaced_ooinet_files"])
    return resolve_spec(O["inputs"][role] if role in O["inputs"] else Y25["inputs"][role])


def need_o2(*roles):
    gone = [str(p(r)) for r in roles if not p(r).is_file()]
    return pytest.mark.skipif(bool(gone), reason=f"input missing: {gone}")


ALL = ("winkler_xls", "dofsta_nc", "reference_cnv")


# --- EOS-80 check values (UNESCO, 1983) ---
@pytest.mark.parametrize("fn,args,expect,tol", [
    (eos80.dens0, (35.0, 5.0), 1027.67547, 1e-4),
    (eos80.adiabatic_gradient, (40.0, 40.0, 10000.0), 3.255976e-4, 1e-9),
    (eos80.ptmp, (40.0, 40.0, 10000.0, 0.0), 36.89073, 1e-4),
    (eos80.depth_from_pressure, (10000.0, 30.0), 9712.653, 1e-3),
])
def test_eos80_unesco_check_values(fn, args, expect, tol):
    assert float(fn(*args)) == pytest.approx(expect, abs=tol)


def test_oxygen_conversion_is_sensible():
    # 5 ml/l ~ 217 umol/kg
    v = float(eos80.oxygen_mll_to_umolkg(5.0, 34.0, 5.0, 0.0))
    assert 215 < v < 220


# --- winkler reader vs notebook ---
@need_o2("winkler_xls")
def test_winkler_rows_equal_notebook_read_excel():
    theirs = pd.read_excel(p("winkler_xls"), sheet_name="Winkler Calculations", usecols="J,AM", skiprows=15, nrows=16,
                           header=None, names=["Depth_wink", "O2_wink"])
    mine = ox.read_winkler(p("winkler_xls"), Y25["cast"])
    np.testing.assert_array_equal(mine["depth_m"].to_numpy(), theirs["Depth_wink"].to_numpy())
    np.testing.assert_allclose(mine["o2_winkler_umolkg"], theirs["O2_wink"], rtol=0, atol=0)


def test_missing_cast_in_winkler_is_an_explicit_error():
    if not p("winkler_xls").is_file():
        pytest.skip("winkler workbook not reachable")
    with pytest.raises(ValueError, match="no Winkler rows"):
        ox.read_winkler(p("winkler_xls"), "CTD-999")


# --- t1 reproduction ---
@need_o2(*ALL)
def test_t1_gains_equal_notebook_functions_on_the_same_inputs(tmp_path):
    ctd, _ = seabird.read_cnv(p("reference_cnv"))
    ctd["o2_ctd_umolkg"] = ox.ctd_o2_umolkg(ctd)
    wink = ox.read_winkler(p("winkler_xls"), Y25["cast"])
    d = ox.read_dofsta_nc(p("dofsta_nc"))
    w0, w1 = (pd.Timestamp(O["notebook_window_utc"][k]) for k in ("start", "end"))

    # --- notebook code on our files ---
    df_ctd = M.read_ctd_cnv(str(p("reference_cnv")))
    df_ctd["sbox0Mm/Kg"] = ctd["o2_ctd_umolkg"].to_numpy()
    df_wink = pd.DataFrame({"Depth_wink": wink["depth_m"], "O2_wink": wink["o2_winkler_umolkg"]})
    gain_ctd, df_cal = M.calibrate_ctd_to_winkler(df_wink, df_ctd)
    with xr.open_dataset(p("dofsta_nc")) as ds:
        t = pd.to_datetime(ds["time"].values).tz_localize("UTC")
        sub = ds.isel({ds["depth"].dims[0]: np.flatnonzero((t >= w0) & (t <= w1))}).load()
    crop = tmp_path / "dofsta_window.nc"
    sub.to_netcdf(crop)
    asc, binned = M.load_dofsta_ascending(str(crop))
    gain_dofsta = M.dofsta_gain(binned, df_cal)

    # --- ours
    win = d[(d.time >= w0) & (d.time <= w1)].reset_index(drop=True)
    sel = win[profiler.ascending_mask(win)]
    g = ox.winkler_gain(wink["depth_m"], wink["o2_winkler_umolkg"], ctd["prDM"], ctd["o2_ctd_umolkg"])
    b = cal.bin_and_smooth(sel["depth_m"], {"o2_umolkg": sel["o2_umolkg"]}, smooth=())
    ref = ctd.assign(c=ctd["o2_ctd_umolkg"] * g.gain)
    r = cal.estimate_correction(b, ref["prDM"], ref["c"], col="o2_umolkg", kind="multiplicative")

    assert g.gain == pytest.approx(gain_ctd, abs=1e-12)
    assert r.value == pytest.approx(gain_dofsta, abs=1e-12)
    t1_mine = profiler.mean_time(sel["time"])
    assert abs((t1_mine - pd.Timestamp(asc["time"].mean().values, tz="UTC")).total_seconds()) < 1e-3

    # --- values printed in the notebook ---
    assert gain_ctd == pytest.approx(1.0324950673418702, abs=2e-5)
    assert gain_dofsta == pytest.approx(1.3087659712051245, abs=2e-5)


@need_o2(*ALL)
def test_multiplicative_kind_used_and_gain_applies_as_raw_times_gain():
    assert CFG["parameters"]["oxygen"]["correction_kind"] == "multiplicative"
    assert correction.apply("multiplicative", 100.0, 1.3) == pytest.approx(130.0)


@pytest.mark.parametrize("flag,bits", [("*0000000000000100", {2}), ("*0000000010000001", {0, 7}), ("-9999999", None), (-9999999, None)])
def test_summary_flag_bits(flag, bits):
    assert ox.summary_flag_bits(flag) == bits


@pytest.mark.parametrize("o2,niskin,code", [({2}, {2}, 2.0), ({4}, {2}, 4.0), ({3}, {2}, 3.0), ({2}, {3}, 3.0), ({2, 7}, {2}, 2.0)])
def test_bottle_flag_from_summary_flags(o2, niskin, code):
    assert ox._bottle_flag(o2, niskin) == code
    assert np.isnan(ox._bottle_flag(None, {2}))


def test_discrete_summary_oxygen_is_converted_with_the_bottle_ctd_values(tmp_path):
    cols = list(ox.SUMMARY_COLS.values())
    row = dict(zip(cols, ["CTD-001", 3, "*0000000000000100", 100.0, 99.0, 33.0, 8.0, 5.0, "*0000000000000100", "*0000000000001000"]))
    miss = {**row, ox.SUMMARY_COLS["o2_ml_l"]: -9999999.0}
    other = {**row, ox.SUMMARY_COLS["cast"]: "CTD-002"}
    p = tmp_path / "s.csv"
    pd.DataFrame([row, miss, other]).to_csv(p, index=False)
    w = ox.read_discrete_oxygen(p, "CTD-001")
    assert len(w) == 1 and w.loc[0, "bottle_flag"] == 2.0 and w.loc[0, "depth_m"] == 99.0
    assert w.loc[0, "o2_winkler_umolkg"] == pytest.approx(float(eos80.oxygen_mll_to_umolkg(5.0, 33.0, 8.0, 100.0)), rel=1e-12)
    with pytest.raises(ValueError, match="no discrete oxygen"):
        ox.read_discrete_oxygen(p, "CTD-009")


def test_remove_analog_offset_subtracts_the_reference_channel():
    """constant notinuse offset is removed."""
    import numpy as np
    import pandas as pd
    c = {"Soc": 0.5, "offset": -0.5, "A": 0.0, "B": 0.0, "C": 0.0, "E": 0.0}
    sensors = [{"type": "OxygenSensor", "serial": "1", "voltage_channel": 0, "coefficients": c},
               {"type": "NotInUse", "serial": "", "voltage_channel": 1}]
    v_true, off = np.array([2.0, 2.5, 3.0]), 1.5
    oxsol = np.array([6.0, 6.0, 6.0])
    ctd = pd.DataFrame({"sbeox0V": v_true + off, "sbeox0ML/L": c["Soc"] * (v_true + off + c["offset"]) * oxsol,
                        "oxsolML/L": oxsol, "t090C": 5.0, "prDM": [10.0, 20.0, 30.0]})
    out, info = ox.remove_analog_offset(ctd, np.vstack([v_true + off, np.full(3, off), np.zeros(3)]), sensors)
    assert np.allclose(out["sbeox0ML/L"], c["Soc"] * (v_true + c["offset"]) * oxsol)
    assert info["reference_v_median"] == off and info["reference_voltage_channel"] == 1


def test_remove_analog_offset_refuses_misaligned_scans():
    import numpy as np
    import pandas as pd
    import pytest
    sensors = [{"type": "OxygenSensor", "serial": "1", "voltage_channel": 0, "coefficients": {"Soc": 1, "offset": 0, "A": 0, "B": 0, "C": 0, "E": 0}},
               {"type": "NotInUse", "serial": "", "voltage_channel": 1}]
    ctd = pd.DataFrame({"sbeox0V": [1.0, 2.0], "sbeox0ML/L": [1.0, 2.0], "oxsolML/L": 1.0, "t090C": 5.0, "prDM": 1.0})
    with pytest.raises(ValueError, match="does not match"):
        ox.remove_analog_offset(ctd, np.array([[2.0, 1.0], [0.1, 0.1]]), sensors)


def test_zarr_source_replaces_the_ooinet_files():
    from rca_sal.pipeline import zarr_source
    f = "data/raw/ooinet/r/deployment0004_CE04OSPS-SF01B-2A-DOFSTA107-streamed-do_fast_sample_20170804T2-20170807T2.nc"
    par = {"source": "zarr", "zarr_dir": "data/raw/zarr"}
    assert zarr_source({"dofsta_nc": f}, "oxygen", par)["oxygen_zarr"] == "data/raw/zarr/CE04OSPS/DOFSTA/" + f.rsplit("/", 1)[1]
    assert zarr_source({"dofsta_nc": [f]}, "oxygen", par)["oxygen_zarr"] == ["data/raw/zarr/CE04OSPS/DOFSTA/" + f.rsplit("/", 1)[1]]
    assert "oxygen_zarr" not in zarr_source({"dofsta_nc": f}, "oxygen", {"source": "ooinet"})
    c = "data/raw/ooinet/r/deployment0002_RS03AXPS-SF03A-2A-CTDPFA302-streamed-ctdpf_sbe43_sample_20150713T1-20150723T1.nc"
    assert zarr_source({"profiler_nc": c}, "salinity", par)["salinity_zarr"] == "data/raw/zarr/RS03AXPS/CTDPFA/" + c.rsplit("/", 1)[1]
    n = "data/raw/ooinet/r/deployment0002_RS03AXPS-SF03A-4A-NUTNRA301-streamed-nutnr_a_sample_20150712T1-20150715T1.nc"
    assert zarr_source({"nutnr_nc": n}, "nitrate", par)["nitrate_zarr"] == "data/raw/zarr/RS03AXPS/NUTNRA/" + n.rsplit("/", 1)[1]


def test_zarr_window_gets_depth_position_and_conductivity(tmp_path):
    import numpy as np
    import pytest
    import xarray as xr
    from rca_sal import eos80, profiler, pss78
    t = np.array(["2020-01-01T00:00", "2020-01-01T00:01"], dtype="datetime64[ns]")
    ds = xr.Dataset({"sea_water_practical_salinity": ("time", [33.5, -9999999.0]), "sea_water_pressure": ("time", [100.0, 150.0]), "sea_water_temperature": ("time", [8.0, 7.5])},
                    coords={"time": t}, attrs={"geospatial_lat_min": 45.0, "geospatial_lon_min": -125.0, "replaces_file": "f.nc"})
    ds.to_netcdf(tmp_path / "w.nc")
    d = profiler.read_profiler(tmp_path / "w.nc")
    assert d["depth_m"].tolist() == eos80.depth_from_pressure(np.array([100.0, 150.0]), 45.0).tolist() and np.isnan(d["salinity_psu"][1])
    assert pss78.salinity_from_conductivity(d["conductivity_sm"][0], 8.0, 100.0) == pytest.approx(33.5, abs=1e-9)
    ds.attrs.pop("geospatial_lat_min")
    ds.to_netcdf(tmp_path / "x.nc")
    with pytest.raises(KeyError, match="get_raw"):
        profiler.read_profiler(tmp_path / "x.nc")


def test_zarr_oxygen_reader_computes_depth_and_drops_nothing(tmp_path):
    import numpy as np
    import xarray as xr
    from rca_sal import eos80, oxygen
    t = np.array(["2020-01-01T00:00", "2020-01-01T00:01"], dtype="datetime64[ns]")
    ds = xr.Dataset({"corrected_dissolved_oxygen": ("time", [200.0, 210.0], {"units": "umol kg-1"}), "sea_water_pressure": ("time", [100.0, 150.0]),
                     "sea_water_temperature": ("time", [8.0, 7.5]), "corrected_dissolved_oxygen_qartod_results": ("time", np.array([1, 4], "uint8"))},
                    coords={"time": t}, attrs={"geospatial_lat_min": 45.0})
    ds.to_netcdf(tmp_path / "w.nc")
    d = oxygen.read_oxygen_zarr(tmp_path / "w.nc", ["corrected_dissolved_oxygen"], 4)
    assert d["depth_m"].tolist() == eos80.depth_from_pressure(np.array([100.0, 150.0]), 45.0).tolist()
    assert d["qartod_fail"].tolist() == [False, True] and d.attrs["units"] == "umol kg-1"
    ds.attrs = {}
    ds.to_netcdf(tmp_path / "x.nc")
    with pytest.raises(KeyError):
        oxygen.read_oxygen_zarr(tmp_path / "x.nc")
