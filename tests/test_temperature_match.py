"""temperature matching and its rules."""
import numpy as np
import pandas as pd
import pytest

from rca_sal import calibrate as cal
from rca_sal import deployments as D
from rca_sal import oxygen, profiler
from rca_sal.pipeline import deployment_at, first_upcasts, load_config, settle_primary, two_point
from tests.conftest import ROOT

CFG = load_config(ROOT / "config" / "cruises.toml")
SAL = CFG["parameters"]["temperature_match"]["salinity"]
REC = {"prov:wasGeneratedBy": {"prov:used": [
    {"rca:role": "nc", "name": f"deployment{n:04d}_X-streamed-s_{a}-{b}.nc"}
    for n, a, b in ((10, "20230805T000000.000000", "20230812T000000.000000"), (11, "20230816T191430.733419", "20230820T000000.000000"))]}}


def _temp(z):
    return 10 - 0.02 * z


def _salt(z):
    return 33 + 0.005 * z


def _upcasts(error, heave=(0.0, 12.0, -9.0)):
    """one upcast per heave value."""
    z = np.arange(5.0, 190.0, 0.25)
    return pd.concat([pd.DataFrame({"upcast_id": k, "depth_m": z, "temperature_c": _temp(z + h), "salinity_psu": _salt(z + h) + error})
                      for k, h in enumerate(heave)], ignore_index=True)


def test_layers_that_moved_do_not_look_like_a_sensor_error():
    z = np.arange(0.0, 240.0, 1.0)
    up = _upcasts(0.03)
    b, per = cal.match_by_temperature(up, ["salinity_psu"], "salinity_psu", z, _temp(z), _salt(z), SAL, "additive")
    diff = (b["salinity_psu"] - b["reference"]).dropna()
    assert diff.median() == pytest.approx(0.03, abs=2e-3) and per.to_numpy() == pytest.approx(0.03, abs=2e-3)
    assert diff.index.min() >= SAL["min_depth_m"]
    one = up[up.upcast_id == 1]                                   # same depth off by the displacement
    assert np.median(one.salinity_psu - _salt(one.depth_m)) == pytest.approx(0.03 + 12 * 0.005, abs=1e-6)


def test_water_without_a_temperature_gradient_is_not_matched():
    z = np.arange(0.0, 240.0, 1.0)
    with pytest.raises(cal.NoMatch):
        cal.match_by_temperature(_upcasts(0.0), ["salinity_psu"], "salinity_psu", z, np.full(len(z), 7.0), _salt(z), SAL, "additive")


def _rows(sd, t_iqr, d_iqr):
    return [{"variant_id": "t", "role": "primary", "iqr": t_iqr, "upcast_sd": sd}, {"variant_id": "d", "role": "depth_matchup", "iqr": d_iqr, "upcast_sd": np.nan}]


@pytest.mark.parametrize("sd,t_iqr,d_iqr,primary", [
    (0.01, 0.01, 0.02, "t"), (0.01, 0.20, 0.02, "d"), (0.20, 0.03, 0.02, "d"),
    (0.01, 0.20, 0.30, "t")])                                     # depth match is worse still
def test_the_depth_match_stands_in_only_when_it_is_tighter(sd, t_iqr, d_iqr, primary):
    variants = [{"id": "t", "role": "primary", "if_unreliable": "d"}, {"id": "d", "role": "depth_matchup"}]
    rows = _rows(sd, t_iqr, d_iqr)
    flags = settle_primary(variants, rows, {}, SAL, "iqr")
    assert [r["variant_id"] for r in rows if r["role"] == "primary"] == [primary] and bool(flags) == (primary == "d")


def test_one_bad_upcast_is_left_out_but_a_lasting_change_is_not():
    spec, z = CFG["parameters"]["upcast_screen"], np.arange(5.0, 190.0)
    make = lambda errs: pd.concat([pd.DataFrame({"upcast_id": k, "depth_m": z, "salinity_psu": _salt(z) + e}) for k, e in enumerate(errs)])  # noqa: E731
    sound = lambda errs: profiler.sound_upcasts(make(errs), SAL["min_depth_m"], spec["max_departure_psu"], spec["window_upcasts"])  # noqa: E731
    assert sound([0, 0, 0, -1.6, 0, 0, 0]).tolist() == [True] * 3 + [False] + [True] * 3
    assert sound([0] * 6 + [-2.0] * 6).all()


def test_upcasts_of_another_week_are_not_averaged_in():
    start = pd.to_datetime(["2022-08-12", "2022-08-13", "2022-08-14", "2022-08-25"], utc=True)
    summ = pd.DataFrame({"start": start, "depth_min": 5.0, "depth_max": 190.0, "sound": True})
    assert first_upcasts(summ, start[0], 4, 100) == [0, 1, 2, 3] and first_upcasts(summ, start[0], 4, 100, 72) == [0, 1, 2]


def test_ship_oxygen_before_the_pump_started_is_removed():
    spec, dt = CFG["parameters"]["oxygen"]["startup"], 0.25
    n = int(400 / dt)
    t = np.arange(n) * dt
    ctd = pd.DataFrame({"prDM": np.minimum(t * 0.5, 180), oxygen.CTD_O2_MLL: np.where(t < 60, 3.0, 6.0)})
    out, info = oxygen.drop_startup(ctd, dt, spec)
    gone = out[oxygen.CTD_O2_MLL].isna().to_numpy()
    assert info["rise_mll"] == pytest.approx(3.0) and gone[t < 60].all() and not gone[t > 60 + 2 * spec["settle_s"]].any()
    clean = ctd.assign(**{oxygen.CTD_O2_MLL: 6.0})
    assert oxygen.drop_startup(clean, dt, spec)[1] is None


def test_start_and_end_of_a_deployment_are_told_apart():
    end = deployment_at(CFG, ROOT, "RS03AXPS-SF03A-4A-NUTNRA301", "2018-07-01T00:00Z")
    assert (end["deployment"], end["point"]) == (4, "end")
    assert two_point(end, {"v": 1}, "x")["T1"]["status"] == "missing" and two_point(end, {"v": 1}, "x")["T2"] == {"v": 1}
    assert two_point({"point": "start"}, {"v": 1}, "x")["T2"] == {"status": "missing", "reason": "x"}
    assert deployment_at(CFG, ROOT, None, "2018-07-01T00:00Z")["point"] is None


@pytest.mark.parametrize("t,dep", [("2023-08-10T00:00:00Z", 10), ("2023-08-17T00:00:00Z", 11), ("2023-09-30T00:00:00Z", 7)])
def test_deployment_number_is_that_of_the_file_holding_the_samples(t, dep):
    assert D._deployment(REC, "nc", 7, pd.Series({"t1_mean_profiler_time_utc": t})) == dep


def test_drift_needs_both_ends_of_one_deployment_and_enough_bottles():
    pt = lambda n, where, day, v, m: {"deployment": n, "point": where, "value": v, "time_utc": f"2020-{day}T00:00:00Z", "units": "umol/L", "n_matchups": m}  # noqa: E731
    d = D._drift([pt(6, "start", "01-01", 0.4, 9), pt(6, "end", "04-10", -4.3, 10), pt(7, "start", "04-12", 1.0, 9), pt(8, "start", "01-01", 0.0, 9),
                  pt(8, "end", "04-10", 9.0, 1)], 3)
    assert [(x["deployment"], x["change"], x["days"], x["change_per_100_days"]) for x in d] == [(6, -4.7, 100.0, -4.7)]


def test_a_far_cast_needs_both_matches_to_agree():
    crit = CFG["deployments"]["salinity"]
    def grade(gap, t, d, by="temperature"):
        tab = pd.DataFrame({"role": ["primary", "depth_matchup"], "match_by": ["temperature", "depth"], "offset_psu": [t, d]})
        return D._far_cast(crit, tab, pd.Series({"mean_profiler_minus_cast_h": gap, "match_by": by}), "offset_psu", 4, "PSU")["outcome"]
    assert [grade(10, 0, 1), grade(100, 0.01, 0.015), grade(100, 0.01, 0.2), grade(100, 0.01, 0.015, "depth")] == ["n/a", "pass", "fail", "fail"]
