"""build the calibration data package."""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pandas as pd
import xarray as xr

from _common import ROOT, now, parser
from cube_check import package_config
from rca_sal import ledger as ledger_mod
from rca_sal.lineage import sha256_file
from rca_sal.ooi_qc import code_version

NONE, WITHIN, CORRECTED, WITHHELD, OUTSIDE = range(5)
MAX_DIFFERENCE = {"sea_water_practical_salinity": 1e-6, "salinity_corrected_nitrate": 1e-6, "corrected_dissolved_oxygen": 0.05}
MAX_MISSING = 0.01         # store may lack some file samples
VALUE = {"salinity": ("offset_psu", -1.0), "oxygen": ("dofsta_gain", 1.0), "nitrate": ("offset_um", 1.0)}
SPREAD = {"salinity": ("iqr_psu", "rmse_before_psu", "rmse_after_offset_psu"), "oxygen": ("dofsta_gain_iqr", "rmse_before_umolkg", "rmse_after_umolkg"),
          "nitrate": ("offset_iqr_um", "rmse_before_um", "rmse_after_um")}


def utc(t) -> pd.Timestamp:
    t = pd.Timestamp(t)
    return t.tz_convert("UTC").tz_localize(None) if t.tzinfo else t


def iso(t) -> str:
    return utc(t).isoformat(timespec="microseconds") + "Z"


def split(start, stop, base: dict, cuts: list[dict]) -> list[dict]:
    """periods covering start to stop."""
    edges = sorted({start, stop, *(min(max(c[k], start), stop) for c in cuts for k in ("start", "stop"))})
    out = []
    for a, b in zip(edges, edges[1:]):
        on = [c for c in cuts if c["start"] <= a and c["stop"] >= b]
        part = {**base, "flag": max(c["flag"] for c in on), "reason": "; ".join(dict.fromkeys(c["reason"] for c in on))} if on else base
        if out and {k: out[-1][k] for k in ("flag", "reason")} == {k: part[k] for k in ("flag", "reason")}:
            out[-1]["stop"] = b
        else:
            out.append({**part, "start": a, "stop": b})
    return out


def read_runs(out: Path) -> tuple[list[dict], list[str]]:
    """every calibrated run and primary."""
    summary, runs, bad = json.loads((out / "deployments.json").read_text(encoding="utf8")), [], []
    for g in summary["instruments"]:
        for e in g["deployments"]:
            if not e.get("calibrated"):
                continue
            folder = out / e["run"] / ("" if g["variable"] == "salinity" else g["variable"])
            rec = json.loads((folder / "calibration_record.json").read_text(encoding="utf8"))
            bad += [f"{folder.name}/{o['name']} differs from its record" for o in rec["rca:outputs"] if sha256_file(folder / o["name"]) != o["sha256"]]
            if rec["@id"] != e["record_id"]:
                bad.append(f"{folder}: the deployment summary describes another record")
            primary = next(v for v in rec["rca:variants"] if v["variant_id"] == rec["rca:primaryVariant"])
            runs.append({"refdes": g["refdes"], "variable": g["variable"], "site": g["site"], "entry": e, "folder": folder, "record": rec, "primary": primary})
    version = {json.dumps(r["record"]["prov:wasGeneratedBy"]["prov:wasAssociatedWith"]["rca:codeVersion"], sort_keys=True) for r in runs}
    if len(version) != 1 or json.loads(next(iter(version)))["uncommitted_changes_in_code_or_config"] is not False:
        bad.append(f"the records were not all made by one committed version of the code: {sorted(version)}")
    return runs, bad


def check_match(m: pd.DataFrame) -> list[str]:
    bad = []
    for r in m.itertuples():
        few = r.n_file_samples < 100                       # a short piece at an instrument exchange
        if not few and r.n_in_store < (1 - MAX_MISSING) * r.n_file_samples:
            bad.append(f"{r.file}: only {r.n_in_store} of {r.n_file_samples} samples are in {r.store}")
        if r.n_same_deployment != r.n_in_store or r.n_missing_value_mismatch or r.max_abs_difference > MAX_DIFFERENCE[r.variable]:
            bad.append(f"{r.file}: {r.variable} differs from {r.store}")
    return bad


def autosal(run: dict) -> dict:
    """ship ctd minus autosal."""
    c = run["record"].get("rca:bottleCheck", {}).get(run["primary"]["reference_sal_col"])
    if not c:
        return {}
    used = c.get("without_outliers")
    return {"ship_ctd_minus_autosal_psu": (used or c)["median_diff_psu"], "n_autosal_bottles": (used or c)["n"],
            "autosal_note": "" if used else "every bottle is flagged as an outlier; median of all"}


def deep(run: dict, daily: pd.DataFrame, days: float, t, value: float) -> dict:
    """deep salinity anomaly near calibration."""
    d = daily[(daily["site"] == run["site"]) & (daily["deployment"] == run["entry"]["deployment"])]
    a = d.loc[(d["day"] - t).abs() <= pd.Timedelta(days=days), "anomaly_psu"].median()
    return {"deep_water_anomaly_before_psu": a, "deep_water_anomaly_after_psu": a + value}


def limits(run: dict, notes: list[dict], drops: pd.DataFrame, drift: dict, pkg: dict) -> list[dict]:
    """periods where a calibration fails."""
    v, site, dep, rules, cuts = run["variable"], run["site"], run["entry"]["deployment"], pkg["validity"], []
    far = pd.Timestamp.max.floor("D")
    if v in rules["drop_variables"]:
        for d in drops[(drops["site"] == site) & (drops["deployment"] == dep)].itertuples():
            cuts.append({"start": d.start, "stop": d.stop, "flag": OUTSIDE, "reason": f"conductivity drop, {d.median_psu:+.2f} PSU in deep water"})
    for u in pkg.get("valid_until", []):
        if (u["site"], u["deployment"]) == (site, dep) and v in u["variables"]:
            cuts.append({"start": utc(u["stop"]), "stop": far, "flag": OUTSIDE, "reason": u["reason"]})
    for a in notes:
        cuts.append({"start": a["start"], "stop": a["stop"], "flag": OUTSIDE, "reason": f"OOI annotation {a['id']} ({a['flag']}; {a['how']}: mask)"})
    if (x := drift.get((run["refdes"], dep))) and abs(x["change"]) > rules["drift_limit_um"] and v == "nitrate":
        t0, t1 = utc(x["start"]["time_utc"]), utc(x["end"]["time_utc"])
        cuts.append({"start": t0 + (t1 - t0) * (rules["drift_limit_um"] / abs(x["change"])), "stop": far, "flag": OUTSIDE,
                     "reason": f"offset goes from {x['start']['value']:+.2f} to {x['end']['value']:+.2f} umol/L between deployment and recovery"})
    return cuts


def site_annotations(saved: dict, site: str) -> list[dict]:
    """annotations saved for a site."""
    return list({a["id"]: a for rd, notes in saved["annotations"].items() if rd.startswith(site) for a in notes}.values())


def annotations(saved: dict, site: str, spec: dict, variable: str, led: pd.DataFrame, cfg: dict) -> list[dict]:
    """annotations the ledger lets limit variable."""
    out = []
    for a in site_annotations(saved, site):
        d = ledger_mod.decide(a, variable, spec, led, cfg)
        if d["limits"]:
            stop = pd.Timestamp.max.floor("D") if a["endDT"] is None else pd.Timestamp(a["endDT"], unit="ms")
            how = "override" if d["source"] == "override" else "ledger"
            out.append({"id": a["id"], "flag": a["qcFlag"] or "note", "start": pd.Timestamp(a["beginDT"], unit="ms"), "stop": stop,
                        "text": a["annotation"], "how": how})
    return out


def decisions(saved: dict, pkg: dict, led: pd.DataFrame) -> pd.DataFrame:
    """every annotation with its decision per variable."""
    rows = []
    for site in pkg["cube"]["stores"]["ctd"]:
        for a in sorted(site_annotations(saved, site), key=lambda x: x["id"]):
            row = led.loc[a["id"]] if a["id"] in led.index else None
            base = {"annotation_id": a["id"], "subsite": site, "node": a.get("node"), "sensor": a.get("sensor"), "qc_flag": a["qcFlag"],
                    "begin_utc": iso(pd.Timestamp(a["beginDT"], unit="ms")), "end_utc": None if a["endDT"] is None else iso(pd.Timestamp(a["endDT"], unit="ms"))}
            per = {v: ledger_mod.decide(a, v, spec, led, pkg["ledger"]) for v, spec in pkg["variables"].items()}
            rows.append({**base, **{f"limits_{v}": d["limits"] for v, d in per.items()},
                         "ledger_decision": row["decision"], "ledger_parameters": row["parameters_affected"], "ledger_parameters_source": row["parameters_source"],
                         "ledger_decided_by": row["decided_by"], "ledger_reviewed_by": row["reviewed_by"], "ledger_rationale": row["rationale"],
                         "edited_by_ooi_since": any(d["edited_by_ooi"] for d in per.values()),
                         "override": "; ".join(dict.fromkeys(f"{v}: {d['note']}" for v, d in per.items() if d["source"] == "override")),
                         "note": "; ".join(f"{v}: {d['note']}" for v, d in per.items() if d["note"] and d["source"] != "override")})
    return pd.DataFrame(rows)


def build(a) -> int:
    pkg, outputs = package_config(), Path(a.out)
    rules, check = pkg["validity"], ROOT / pkg["check_dir"]
    saved = json.loads((ROOT / pkg["annotations"]).read_text(encoding="utf8"))
    led = ledger_mod.load(pkg["ledger"], ROOT / pkg["ledger"]["file"])
    try:
        notes_table = decisions(saved, pkg, led)
    except (KeyError, ValueError) as e:
        print(f"not built: {e}", file=sys.stderr)
        return 1
    if n := int(notes_table["edited_by_ooi_since"].sum()):
        print(f"note: OOI edited {n} annotation(s) after the ledger decision: "
              f"{notes_table.loc[notes_table['edited_by_ooi_since'], 'annotation_id'].tolist()}", file=sys.stderr)
    match, cube_dep, daily, drops = (pd.read_csv(check / f"{n}.csv") for n in ("sample_match", "deployments", "deep_daily", "conductivity_drops"))
    for t, cols in ((cube_dep, ("first", "last")), (daily, ("day",)), (drops, ("start", "stop"))):
        for c in cols:
            t[c] = pd.to_datetime(t[c], format="ISO8601")
    runs, bad = read_runs(outputs)
    bad += check_match(match)
    holds, windows = ({(x["variable"], x["run"]): x for x in pkg[k]} for k in ("holds", "windows"))
    known = {(r["variable"], r["entry"]["run"]) for r in runs}
    bad += [f"config/package.toml names {k}, which is not a calibration" for k in [*holds, *windows] if k not in known]
    if (n := len(set(match["runs"].str.split().explode()))) != len(runs):
        bad.append(f"the cube check covers {n} runs, the outputs hold {len(runs)}")
    if bad and not a.trial:
        print("not built:\n  " + "\n  ".join(bad), file=sys.stderr)
        return 1
    commit = code_version(ROOT)
    drift = {(g["refdes"], x["deployment"]): x for g in json.loads((outputs / "deployments.json").read_text(encoding="utf8"))["instruments"] for x in g["drift"]}

    package, table, periods, by_dep = f"{pkg['name']} {pkg['version']}", [], [], {}
    for r in runs:
        v, e, p = r["variable"], r["entry"], r["primary"]
        column, sign = VALUE[v]
        key, value, level = (v, e["run"]), sign * p[column], e["status"]["level"]
        t = utc(p.get("t1_mean_profiler_time_utc") or p["profile_mean_time_utc"])
        why = "; ".join(e["status"]["set_by"]) if level in rules["hold_levels"] else holds.get(key, {}).get("reason", "")
        notes = annotations(saved, r["site"], pkg["variables"][v], v, led, pkg["ledger"])
        row = {"run": e["run"], "variable": v, "reference_designator": r["refdes"], "store": pkg["cube"]["stores"][pkg["variables"][v]["store"]][r["site"]],
               "zarr_variable": pkg["variables"][v]["zarr_variable"], "deployment": e["deployment"], "point": e["point"], "method": pkg["variables"][v]["method"],
               "value": value, "value_units": "1" if v == "oxygen" else pkg["variables"][v]["units"], "correction_needed": e["correction_needed"],
               "decision": "withheld" if why else "valid in a window" if key in windows else "end point, listed only" if e["point"] == "end" else "valid",
               "reason": why or windows.get(key, {}).get("reason", ""), "level": level, "level_label": e["status"]["label"],
               "level_set_by": "; ".join(e["status"]["set_by"]), "other_issues": "; ".join(e["status"]["other_issues"]),
               "record_flags": " ".join(dict.fromkeys(f["code"] for f in r["record"]["rca:flags"] if f["severity"] != "info")),
               "cruise": e["cruise"], "ship_cruise_id": e["ship_cruise_id"], "cast": r["record"]["rca:cruise"]["cast"],
               "cast_time_utc": iso(r["record"]["rca:cruise"]["cast_time_utc"]), "sensor_time_utc": iso(t), "variant": p["variant_id"], "match_by": p["match_by"],
               **dict(zip(("value_iqr", "rmse_before", "rmse_after"), (p.get(c) for c in SPREAD[v]))), "n_compared": p.get("n_matchups", p["n_bins"])}
        if v == "salinity":
            row |= {"conductivity_slope_an31": p["an31_slope"], **autosal(r), **deep(r, daily, pkg["deep_check"]["calibration_window_d"], t, value)}
        checks = {f"check_{c['criterion']}": c["outcome"] for c in e["checks"]}
        table.append({**row, "record_id": r["record"]["@id"], "record_sha256": sha256_file(r["folder"] / "calibration_record.json"), **checks})
        if e["point"] == "start":
            by_dep[(v, r["site"], e["deployment"])] = (r, table[-1], limits(r, notes, drops, drift, pkg), windows.get(key))

    for v, spec in pkg["variables"].items():
        for site, store in pkg["cube"]["stores"][spec["store"]].items():
            for d in cube_dep[cube_dep["store"] == store].sort_values("deployment").itertuples():
                start, stop = d.first, d.last + pd.Timedelta(seconds=1)
                common = {"package": package, "store": store, "zarr_variable": spec["zarr_variable"], "deployment": d.deployment, "method": spec["method"],
                          "data_units": spec.get("data_units", spec["units"]), "stream_engine_min": pkg["cube"]["nitrate_engine_min"] if v == "nitrate" else None}
                found = by_dep.get((v, site, d.deployment))
                if not found:
                    part = [{"start": start, "stop": stop, "flag": NONE, "reason": "no ship comparison of this deployment"}]
                else:
                    r, row, cuts, window = found
                    base = {"flag": CORRECTED if row["correction_needed"] else WITHIN, "reason": ""}
                    if row["decision"] == "withheld":
                        base, cuts = {"flag": WITHHELD, "reason": row["reason"]}, []
                    if window:
                        a0, a1 = utc(window["start"]), utc(window["stop"])
                        cuts = [{"start": start, "stop": a0, "flag": WITHHELD, "reason": window["reason"]}, {"start": a1, "stop": stop, "flag": WITHHELD, "reason": window["reason"]}]
                    part = split(start, stop, base, cuts)
                    common |= {"run": row["run"], "level": row["level"], "record_id": row["record_id"],
                               "level_set_by_checks": " ".join(r["entry"]["status"]["set_by_checks"]), **{k: x for k, x in row.items() if k.startswith("check_")}}
                for x in part:
                    periods.append({**common, "start_utc": iso(x["start"]), "stop_utc": iso(x["stop"]), "flag": x["flag"],
                                    "value": table_value(x["flag"], found), "reason": x["reason"], "used": x["flag"] in (WITHIN, CORRECTED)})
    seg = pd.DataFrame(periods)
    seg["level"] = seg["level"].fillna(0).astype(int)
    seg = seg[["package", "store", "zarr_variable", "deployment", "start_utc", "stop_utc", "flag", "method", "value", "level", "data_units",
               "stream_engine_min", "run", "record_id", "reason", "used", "level_set_by_checks", *sorted(c for c in seg if c.startswith("check_"))]]
    write(Path(a.package_dir or ROOT / pkg["out_dir"]), pkg, package, commit, pd.DataFrame(table), seg, runs, saved, check, a.trial, notes_table)
    print(pd.DataFrame(table).groupby(["variable", "decision"]).size().to_string())
    print(seg.groupby(["zarr_variable", "flag"]).size().to_string())
    return 0


def table_value(flag: int, found):
    """value a period is corrected with."""
    return found[1]["value"] if flag == CORRECTED else None


def write(out: Path, pkg: dict, package: str, commit: dict, table: pd.DataFrame, seg: pd.DataFrame, runs: list[dict], saved: dict, check: Path, trial: bool,
          notes_table: pd.DataFrame) -> None:
    author = subprocess.run(["git", "config", "user.name"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    new = out.with_name(out.name + ".new")
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir(parents=True)
    table.to_csv(new / "calibrations.csv", index=False)
    seg.to_csv(new / "segments.csv", index=False)
    z = {c: ("segment", seg[c].fillna("").astype(str).to_numpy(dtype="U") if seg[c].dtype.kind not in "fiub" else seg[c].to_numpy())
         for c in seg if c not in ("package", "start_utc", "stop_utc")}
    z |= {c[:-4]: ("segment", pd.to_datetime(seg[c], utc=True, format="ISO8601").dt.tz_convert(None).to_numpy().astype("datetime64[ns]")) for c in ("start_utc", "stop_utc")}
    time = {"units": "seconds since 1900-01-01", "dtype": "float64"}
    sys.path.insert(0, str(ROOT / "package"))
    from rca_calibration import FLAGS
    ds = xr.Dataset(z, attrs={"title": package, "creator_name": author, "date_created": now(), "code_commit": commit["git_commit"], "Conventions": "CF-1.6",
                              "comment": "The rows of segments.csv. Samples match by deployment number and start <= time < stop."})
    ds["flag"] = ds["flag"].astype("uint8").assign_attrs(flag_values=list(FLAGS), flag_meanings=" ".join(FLAGS.values()))
    ds.to_zarr(new / "calibrations.zarr", mode="w", zarr_format=2, consolidated=True, encoding={"start": time, "stop": time})
    for r in runs:
        to = new / "calibration_files" / r["entry"]["run"] / r["variable"]
        to.mkdir(parents=True)
        for name in ("calibration_record.json", "calibration_table.csv"):
            shutil.copyfile(r["folder"] / name, to / name)
    shutil.copytree(check, new / "cube_check")
    (new / "ooi_annotations.json").write_text(json.dumps(saved, indent=1), encoding="utf8")
    notes_table.to_csv(new / "annotation_decisions.csv", index=False)
    for f in ("package/rca_calibration.py", "package/README.md", "config/package.toml", "config/cruises.toml"):
        shutil.copyfile(ROOT / f, new / Path(f).name)
    files = [{"path": f.relative_to(new).as_posix(), "bytes": f.stat().st_size, "sha256": sha256_file(f)} for f in sorted(new.rglob("*")) if f.is_file()]
    text = re.compile(rb"(?<![\w.+-])(?!help@oceanobservatories)[\w.+-]+@[\w-]+\.\w+|[A-Za-z]:[\\/]Users")
    if (leak := [f["path"] for f in files if not f["path"].startswith("calibrations.zarr") and text.search((new / f["path"]).read_bytes())]) and not trial:
        raise SystemExit(f"e-mail address or local path in {leak}")
    (new / "manifest.json").write_text(json.dumps(
        {"name": pkg["name"], "version": pkg["version"], "creator": author, "created_utc": now(), "repository": "https://github.com/OOI-CabledArray/calibrationPipeline",
         "code": commit, "annotation_ledger": {k: pkg["ledger"][k] for k in ("repository", "commit", "path", "sha256")} | {"url": ledger_mod.url(pkg["ledger"])},
         "n_calibrations": len(table), "n_segments": len(seg), "files": files}, indent=1), encoding="utf8")
    if out.exists():
        shutil.rmtree(out)
    new.rename(out)
    print(f"wrote {out.name}: {len(files) + 1} files, {sum(f['bytes'] for f in files) / 1e6:.1f} MB")


def main(argv=None) -> int:
    ap = parser(__doc__, ROOT / "outputs")
    ap.add_argument("--package-dir")
    ap.add_argument("--trial", action="store_true", help="build although a check failed (use another --package-dir)")
    a = ap.parse_args(argv)
    if a.trial and not a.package_dir:
        ap.error("--trial needs --package-dir")
    return build(a)


if __name__ == "__main__":
    raise SystemExit(main())
