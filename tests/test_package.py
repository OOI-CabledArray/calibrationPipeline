"""data package periods and application."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "package")]

import build_package as bp  # noqa: E402
import cube_check  # noqa: E402
import rca_calibration as rc  # noqa: E402

T = pd.Timestamp
STORE = "RS03AXPS-SF03A-2A-CTDPFA302-streamed-ctdpf_sbe43_sample"
BUILT = ROOT / "data_package"


def test_split_covers_the_deployment_once_and_joins_reasons():
    cut = lambda a, b, why: {"start": T(a), "stop": T(b), "flag": 4, "reason": why}  # noqa: E731
    p = bp.split(T("2020-01-01"), T("2020-02-01"), {"flag": 2, "reason": ""},
                 [cut("2020-01-05", "2020-01-10", "a"), cut("2020-01-08", "2020-01-12", "b"), cut("2020-01-30", "2021-01-01", "c"), cut("2019-01-01", "2019-02-01", "d")])
    assert [(x["flag"], x["reason"]) for x in p] == [(2, ""), (4, "a"), (4, "a; b"), (4, "b"), (2, ""), (4, "c")]
    assert p[0]["start"] == T("2020-01-01") and p[-1]["stop"] == T("2020-02-01")
    assert all(a["stop"] == b["start"] for a, b in zip(p, p[1:]))


def test_our_flags_win_over_annotation_and_shows_without_calibration():
    a, b = T("2020-01-01"), T("2020-02-01")
    drop = {"start": T("2020-01-05"), "stop": T("2020-01-10"), "flag": bp.DROP, "reason": "drop"}
    failed = {"start": T("2020-01-09"), "stop": T("2020-01-20"), "flag": bp.CUTOFF, "reason": "failed"}
    note = {"start": T("2020-01-08"), "stop": T("2020-01-12"), "flag": bp.ANNOTATED, "reason": "note"}
    flags = lambda p: [(x["flag"], x["reason"]) for x in p]  # noqa: E731
    assert flags(bp.split(a, b, {"flag": 1, "reason": ""}, [drop, note])) == [(1, ""), (6, "drop"), (6, "drop; note"), (4, "note"), (1, "")]
    assert flags(bp.split(a, b, {"flag": 1, "reason": ""}, [drop, failed])) == [(1, ""), (6, "drop"), (6, "drop; failed"), (8, "failed"), (1, "")]
    held = {"flag": bp.WITHHELD, "reason": "held"}
    assert flags(bp.split(a, b, held, bp.uncalibrated([drop], a, b, held))) == [(3, "held"), (6, "drop; held"), (3, "held")]
    # a corrected window keeps its flag
    w0, w1 = T("2020-01-06"), T("2020-01-10")
    cuts = bp.uncalibrated([drop], a, w0, held) + bp.uncalibrated([drop], w1, b, held)
    assert flags(bp.split(a, b, {"flag": 2, "reason": ""}, cuts)) == [(3, "held"), (6, "drop; held"), (2, ""), (3, "held")]


def test_conductivity_drops_need_length_depth_and_the_low_side():
    deep = cube_check.package_config()["deep_check"]
    day = pd.date_range("2020-01-01", periods=60)
    a = pd.Series(0.0, index=range(60))
    a[10:15], a[30:32], a[40:50] = -0.5, -0.5, 0.5        # long and low; too short; high
    d = cube_check.drops(pd.DataFrame({"deployment": 1, "day": day, "anomaly_psu": a}), deep)
    assert len(d) == 1 and d.iloc[0]["start"] == day[10] and d.iloc[0]["stop"] == day[15]


def test_annotations_follow_the_ledger_with_overrides():
    from rca_sal import ledger
    note = lambda i, sensor, par: {"id": i, "subsite": "RS03AXPS", "node": "SF03A", "sensor": sensor, "qcFlag": "suspect", "parameters": par,  # noqa: E731
                                   "beginDT": 0, "endDT": None, "annotation": f"note {i}"}
    notes = [note(1, "2A-CTDPFA302", [3777]), note(2, "2A-CTDPFA302", [13]), note(3, "2A-CTDPFA302", []),
             note(4, "2A-DOFSTA302", []), note(5, "2A-CTDPFA302", []), note(6, "4A-NUTNRA301", [])]
    sal = "['sea_water_practical_salinity', 'corrected_dissolved_oxygen', 'salinity_corrected_nitrate']"
    rows = [(1, "mask", "['corrected_dissolved_oxygen']", "official"), (2, "mask", sal, "official+inherited"), (3, "mask", sal, "llm+inherited"),
            (4, "ignore", "", ""), (5, "ignore", "", ""), (6, "mask", "['nitrate_concentration']", "llm")]
    led = pd.DataFrame([{"id": i, "subsite": "RS03AXPS", "decision": d, "parameters_affected": p, "parameters_source": src, "rationale": "",
                         "decided_by": "human", "status": "applied", "reviewed_by": "", "content_hash": ledger.content_hash(notes[i - 1])}
                        for i, d, p, src in rows]).set_index("id")
    cfg = {"commit": "0" * 40, "inherit_from_salinity": ["nitrate"], "overrides": [{"ids": [4], "variables": ["oxygen"], "decision": "mask", "reason": "r"}]}
    spec = cube_check.package_config()["variables"]
    saved = {"annotations": {"RS03AXPS-SF03A-2A-CTDPFA302": notes, "RS01SBPS-SF01A-2A-CTDPFA102": [note(9, "x", [])]}}
    ids = lambda v: sorted(a["id"] for a in bp.annotations(saved, "RS03AXPS", spec[v], v, led, cfg))  # noqa: E731
    # nitrate inherits salinity masks, oxygen not
    assert ids("salinity") == [2, 3] and ids("oxygen") == [1, 3, 4] and ids("nitrate") == [2, 3]
    led.loc[5, "status"] = "proposed"
    with pytest.raises(ValueError):
        bp.annotations(saved, "RS03AXPS", spec["oxygen"], "oxygen", led, cfg)
    with pytest.raises(KeyError):
        bp.annotations(saved, "RS03AXPS", spec["oxygen"], "oxygen", led.drop(index=5), cfg)
    assert ledger.decide({**notes[0], "annotation": "edited"}, "oxygen", spec["oxygen"], led, cfg)["edited_by_ooi"]


@pytest.fixture
def package(tmp_path):
    rows = [("sea_water_practical_salinity", 1, "2020-01-01", "2020-01-03", 2, "add", 0.5, 2, "1", None),
            ("sea_water_practical_salinity", 1, "2020-01-03", "2020-01-05", 4, "add", None, 2, "1", None),
            ("sea_water_practical_salinity", 2, "2020-01-05", "2020-01-07", 1, "add", None, 1, "1", None),
            ("corrected_dissolved_oxygen", 1, "2020-01-01", "2020-01-05", 2, "multiply", 2.0, 3, "umol kg-1", None),
            ("salinity_corrected_nitrate", 1, "2020-01-01", "2020-01-05", 3, "add", None, 4, "umol L-1", "1.20.22")]
    pd.DataFrame(rows, columns="zarr_variable deployment start_utc stop_utc flag method value level data_units stream_engine_min".split()).assign(
        store=STORE, package="test").to_csv(tmp_path / "segments.csv", index=False)
    return tmp_path


def data(version="1.20.22"):
    n = 8                                                   # one sample a day
    return xr.Dataset({"sea_water_practical_salinity": ("time", np.full(n, 33.0), {"units": "1"}), "corrected_dissolved_oxygen": ("time", np.full(n, 100.0), {"units": "umol kg-1"}),
                       "deployment": ("time", [1, 1, 1, 1, 2, 2, 2, 2])}, coords={"time": pd.date_range("2020-01-01T12:00", periods=n)},
                      attrs={"source": STORE, "title": f"Data produced by Stream Engine version {version} for x"})


@pytest.mark.parametrize("chunks", [None, {"time": 3}])
def test_calibrate_applies_by_deployment_and_time(package, chunks):
    ds = data()
    if chunks:
        pytest.importorskip("dask")
        ds = ds.chunk(chunks)
        ds["deployment"] = ds["deployment"].chunk({"time": 5})
    out = rc.calibrate(ds, package=package).compute()
    s = "sea_water_practical_salinity"
    assert out[f"{s}_calibration_flag"].values.tolist() == [2, 2, 4, 4, 1, 1, 0, 0]
    np.testing.assert_allclose(out[f"{s}_calibrated"], [33.5, 33.5, np.nan, np.nan, 33, 33, np.nan, np.nan])
    np.testing.assert_allclose(out["corrected_dissolved_oxygen_calibrated"], [200] * 4 + [np.nan] * 4)
    assert out[f"{s}_calibration_level"].values.tolist() == [2, 2, 2, 2, 1, 1, 0, 0]
    xr.testing.assert_identical(out[s], ds[s].compute())


def test_calibrate_refuses_other_units_stores_and_nitrate_versions(package):
    ds = data()
    ds["corrected_dissolved_oxygen"].attrs["units"] = "ml/l"
    with pytest.raises(ValueError, match="calibration is for"):
        rc.calibrate(ds, package=package)
    with pytest.raises(ValueError, match="no calibrations"):
        rc.calibrate(data(), store="other", package=package)
    nitrate = data("1.20.21").rename(corrected_dissolved_oxygen="salinity_corrected_nitrate")
    nitrate["salinity_corrected_nitrate"].attrs["units"] = "umol L-1"
    with pytest.raises(ValueError, match="1.20.22"):
        rc.calibrate(nitrate, package=package)


@pytest.mark.skipif(not (BUILT / "manifest.json").is_file(), reason="no package built")
class TestBuilt:
    seg = property(lambda self: rc.segments(BUILT))
    cal = property(lambda self: pd.read_csv(BUILT / "calibrations.csv"))

    def test_manifest_lists_every_file_with_its_hash(self):
        m = json.loads((BUILT / "manifest.json").read_text(encoding="utf8"))
        on_disk = {f.relative_to(BUILT).as_posix() for f in BUILT.rglob("*") if f.is_file() and "__pycache__" not in f.parts} - {"manifest.json"}
        assert on_disk == {f["path"] for f in m["files"]}
        assert all(bp.sha256_file(BUILT / f["path"]) == f["sha256"] for f in m["files"])
        assert m["code"]["uncommitted_changes_in_code_or_config"] is False

    def test_periods_do_not_overlap_and_only_corrected_ones_have_a_value(self):
        for _, g in self.seg.groupby(["store", "zarr_variable"]):
            g = g.sort_values("start_utc")
            assert (g["start_utc"] < g["stop_utc"]).all() and (g["stop_utc"].iloc[:-1].values <= g["start_utc"].iloc[1:].values).all()
        assert (self.seg["value"].notna() == (self.seg["flag"] == 2)).all()
        assert self.seg.loc[self.seg["flag"].isin([0, 3, 4, 6, 7, 8]), "reason"].notna().all()

    def test_each_cause_has_its_flag(self):
        seg = self.seg
        ours = pd.Series(0, index=seg.index)
        for flag, text in ((8, "conductivity drops and then"), (7, "offset goes from"), (6, "conductivity drop, ")):
            ours[seg["reason"].fillna("").str.contains(text)] = flag
        assert (ours == seg["flag"].where(seg["flag"] >= 6, 0)).all()
        assert seg.loc[seg["flag"] == 4, "reason"].str.startswith("OOI annotation").all()
        drops = pd.read_csv(BUILT / "cube_check" / "conductivity_drops.csv", parse_dates=["start", "stop"])
        for v in ("sea_water_practical_salinity", "salinity_corrected_nitrate"):
            for d in drops.itertuples():
                s = seg[seg["store"].str.startswith(d.site) & (seg["zarr_variable"] == v) & (seg["deployment"] == d.deployment)
                        & (seg["start_utc"] < d.stop) & (seg["stop_utc"] > d.start)]
                assert set(s["flag"]) <= {2, 6}

    def test_checks_carry_the_values_of_the_summary(self):
        s = json.loads((ROOT / "outputs" / "deployments.json").read_text(encoding="utf8"))
        checks = {e["record_id"]: e["checks"] for g in s["instruments"] for e in g["deployments"] if e.get("calibrated")}
        for table in (self.cal, self.seg):
            t = pd.read_csv(BUILT / ("segments.csv" if table.equals(self.seg) else "calibrations.csv"), keep_default_na=False, dtype=str)
            names = [c for c in t if c.startswith("check_") and not c.endswith("_value")]
            assert names and [c for c in t if c.startswith("check_")] == [x for c in names for x in (c, f"{c}_value")] or table is not self.seg
            for r in t[t["record_id"] != ""].to_dict("records"):
                have = {c["criterion"]: c for c in checks[r["record_id"]]}
                for c in names:
                    x = have.get(c[6:])
                    assert r[c] == (x["outcome"] if x else "")
                    assert r[f"{c}_value"] == "" if x is None or x["value"] is None else float(r[f"{c}_value"]) == x["value"]

    def test_the_manual_explains_every_column(self):
        text = (ROOT / "manual" / "segments.md").read_text(encoding="utf8") + (ROOT / "manual" / "generated" / "segment_checks.md").read_text(encoding="utf8")
        assert [c for c in self.seg if f"`{c.removesuffix('_value') if c.startswith('check_') else c}`" not in text] == []

    def test_values_are_those_of_the_records(self):
        cal, seg = self.cal, self.seg
        for r in cal.itertuples():
            rec = json.loads((BUILT / "calibration_files" / r.run / r.variable / "calibration_record.json").read_text(encoding="utf8"))
            p = next(v for v in rec["rca:variants"] if v["variant_id"] == rec["rca:primaryVariant"])
            column, sign = bp.VALUE[r.variable]
            assert rec["@id"] == r.record_id and r.value == pytest.approx(sign * p[column], abs=1e-12)
        used = seg[seg["flag"] == 2].merge(cal, on=["record_id", "store", "zarr_variable", "deployment"], suffixes=("", "_cal"))
        assert len(used) == (seg["flag"] == 2).sum() and np.allclose(used["value"], used["value_cal"], rtol=0, atol=1e-12)
        assert used["decision"].isin(["valid", "valid in a window"]).all() and (used["level"] < 4).all()


def test_calibrate_can_ignore_stores_without_calibrations(package):
    ds = data()
    assert rc.calibrate(ds, store="other", package=package, if_missing="ignore") is ds
    with pytest.raises(ValueError, match="if_missing"):
        rc.calibrate(ds, package=package, if_missing="skip")


def test_calibrated_variables_list_the_periods_they_used(package):
    out = rc.calibrate(data().isel(time=slice(0, 3)), package=package)
    seg = json.loads(out["sea_water_practical_salinity_calibrated"].attrs["calibration_segments"])
    assert [(x["deployment"], x["flag"], x["value"]) for x in seg] == [(1, 2, 0.5), (1, 4, None)]
    assert seg[0]["start_utc"] == "2020-01-01T00:00:00.000000Z"


def test_version_comes_from_the_manifest(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps({"version": "9.9.9"}), encoding="utf8")
    assert rc.version(tmp_path) == "9.9.9" and rc.version(tmp_path / "none") is None


@pytest.mark.skipif(not (BUILT / "segments.csv").is_file(), reason="no built package")
def test_release_is_the_committed_table(tmp_path):
    import release_package as rp
    if rp.main(["--out", str(tmp_path)]) == 2:
        pytest.skip("package not committed")
    folder = next(tmp_path.iterdir())
    assert [f.name for f in folder.iterdir()] == ["segments.csv"]
    assert (folder / "segments.csv").read_bytes() == (BUILT / "segments.csv").read_bytes()
    assert rp.main(["--out", str(tmp_path)]) == 2
