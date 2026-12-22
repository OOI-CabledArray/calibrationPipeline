"""nitrate validation of one run."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import nitrate as no3
from . import ooi_qc
from .pipeline import PROJECT_ROOT, MissingInputError, Run, cruise_meta, data_role, deployment_at, qartod_note

NITRATE_REQUIRED = ("discrete_summary_csv",)            # and one data role


def _variant(vid: str, role: str, match_by: str, pid: int, d: pd.DataFrame, prof: pd.DataFrame, bottles: pd.DataFrame, par: dict,
             refdes: str, annotations, n_spikes: dict, n_excl: int) -> tuple[dict, pd.DataFrame, pd.DataFrame]:
    p = d[d["profile_id"] == pid]
    binned = no3.bin_profile(p, par["bin_size_m"])
    col, bcol = match_by, "temperature" if match_by == "temperature" else "depth_m"
    use = bottles[bottles["usable"]]
    info = prof.loc[pid]
    if p["temperature"].nunique() == 1:          # frozen ctd: no position
        sensor = np.full(len(use), np.nan)
    elif info["kind"] == "full":
        sensor = no3.sensor_at(binned, col, use[bcol])
    else:                                        # parked: one interpolated point
        x = float(p[col].median())
        use = pd.DataFrame([{"niskin": f"interpolated at {col} {x:.2f}", "depth_m": float(p["depth"].median()),
                             "temperature": float(p["temperature"].median()), "nitrate_bottle": no3.bottle_at(use, bcol, x),
                             "nitrite_bottle": np.nan, "status": "interpolated", "usable": True}])
        sensor = np.array([float(p["nitrate"].median())])
    bad = no3.outliers(use["nitrate_bottle"], sensor, par["bottle_outlier_um"])
    stats = no3.matchup_stats(use["nitrate_bottle"], sensor, par["accuracy_um"], bad)
    on = ooi_qc.annotations_on_samples(annotations, refdes, p["time"])
    row = {"variant_id": vid, "role": role, "match_by": match_by, "profile_id": int(pid), "deployment": int(info["deployment"]),
           "profile_kind": info["kind"], "depth_span_m": float(info["depth_max_m"] - info["depth_min_m"]),
           "profile_mean_time_utc": info["mean_time_utc"].isoformat(), "hours_from_cast": float(info["hours_from_cast"]),
           "n_sensor_samples": int(len(p)), "n_spikes_removed": int(n_spikes.get(pid, 0)), "n_negative": int((p["nitrate"] < 0).sum()),
           "n_bins": int(len(binned)), "depth_min_m": float(info["depth_min_m"]), "depth_max_m": float(info["depth_max_m"]),
           "temperature_min": float(info["temperature_min"]), "temperature_max": float(info["temperature_max"]),
           "n_bottles_usable": int(bottles["usable"].sum()), "annotations_on_samples": json.dumps(on) if on else None, **stats,
           "mean_profiler_minus_cast_h": float(info["hours_from_cast"]), "n_annotation_excluded": n_excl}
    m = use.assign(variant_id=vid, sensor_nitrate=sensor, diff_um=use["nitrate_bottle"] - sensor, outlier=bad,
                   sensor_corrected=sensor + stats.get("offset_um", np.nan), deployment=int(info["deployment"]))
    return row, m, binned.assign(variant_id=vid, profile_id=int(pid))


def run_year_nitrate(year: int, config_path: str | Path, out_root: str | Path, root: Path = PROJECT_ROOT, site: str | None = None) -> dict:
    run = Run("nitrate", year, config_path, out_root, root, site)
    ycfg, par, cast, refdes = run.ycfg, run.cfg["nitrate"], run.cast, run.refdes
    role = data_role(run.own["inputs"], "nitrate")
    P = run.load({k: v for k, v in ycfg["inputs"].items() if k == "discrete_summary_csv"} | run.own["inputs"], (role, *NITRATE_REQUIRED))

    bottles = no3.read_discrete_nitrate(P("discrete_summary_csv"), cast)
    cast_start, cast_end = bottles["time_utc"].min(), bottles["time_utc"].max()
    cast_time = cast_start + (cast_end - cast_start) / 2
    if run.own.get("cast"):
        run.flag("info", "nitrate_cast", f"Discrete nitrate from cast {cast}, not the salinity reference cast {ycfg['cast']}: {run.own.get('cast_reason', '')}".rstrip(": "))
    if not bottles["usable"].any():
        raise MissingInputError([{"role": "discrete nitrate", "path": f"no usable discrete nitrate on cast {cast} in the discrete summary"}])
    if n := int((bottles["status"] == "unflagged").sum()):
        run.flag("warning", "nitrate_flag_missing", f"{n} discrete nitrate value(s) of cast {cast} have no nutrient flag in the discrete summary; they are used as unflagged.")

    q = run.par["qartod"]
    d, n_qartod = ooi_qc.drop_qartod_fail(no3.read_nutnr_nc(P(role), q["nitrate"], q["fail"]))
    if role == "nitrate_zarr":
        run.flag("info", "nitrate_from_zarr", "Sensor nitrate and its merged CTD values are those of the public Zarr store the package applies to, over the window of the "
                 "OOINet SUNA file; depth is computed from the merged pressure and the store's latitude.")
    if n_qartod:
        run.flags.append(qartod_note(n_qartod, "SUNA", q, "nitrate"))
    if d.attrs.get("units") != "umol L-1":
        raise ValueError(f"unexpected nitrate units {d.attrs.get('units')!r}")
    d, n_excl = ooi_qc.drop_excluded(ooi_qc.mark_exclusions(d, run.annotations, refdes))
    d = no3.label_profiles(d, par["profile_gap_min"], par["min_profile_samples"])
    spikes = no3.spike_mask(d["nitrate"], d["profile_id"], par["spike_window"], par["spike_threshold_um"]) & (d["profile_id"] > 0).to_numpy()
    n_spikes = d.loc[spikes, "profile_id"].value_counts().to_dict()
    d = d[~spikes]
    prof = no3.profile_summary(d, cast_time)
    if prof.empty:
        raise ValueError("no SUNA profile in the nitrate file")
    prof["kind"] = np.where(prof["depth_max_m"] - prof["depth_min_m"] >= par["min_profile_span_m"], "full", "parked")
    fullest = lambda x: x[x["kind"] == "full"] if (x["kind"] == "full").any() else x  # noqa: E731  the full profiles, else all
    nearest_in = lambda x: int(fullest(x)["hours_from_cast"].abs().idxmin())  # noqa: E731
    own = prof[prof["deployment"] == int(ycfg.get("deployment") or fullest(prof)["deployment"].max())]
    if own.empty:
        own = prof
        run.flag("warning", "nitrate_deployment", f"No SUNA profile of deployment {ycfg.get('deployment')} in the request; the nearest profile of any deployment is used.")
    nearest = nearest_in(own)
    z = prof.loc[nearest]
    if z["kind"] == "parked":
        run.flag("warning", "nitrate_parked", f"No full SUNA profile (span >= {par['min_profile_span_m']} m) in the request: the profiler was parked. The primary "
                 f"comparison is one point, the parked record at {z['depth_min_m']:.0f}-{z['depth_max_m']:.0f} m against the bottle "
                 "profile interpolated at its temperature (or depth).")
    if prof["deployment"].nunique() > 1:
        run.flag("info", "nitrate_two_deployments", "The request spans an instrument exchange (deployments "
                 + ", ".join(str(int(x)) for x in sorted(prof["deployment"].unique())) + f"). The primary comparison uses deployment {int(z['deployment'])}; "
                 "the nearest profile of the deployment before it is compared as that deployment's end point.")
    t = d[d["profile_id"] > 0].groupby("profile_id")["temperature"].nunique()
    if len(frozen := t.index[t == 1]):
        run.flag("warning", "nitrate_ctd_constant", f"The CTD values merged into SUNA profile(s) {', '.join(map(str, frozen))} are constant (CTD not sampling); they are not compared with the bottles.")
    if n_excl:
        run.flag("caveat", "ooinet_annotation", f"{n_excl} SUNA sample(s) inside OOI exclusion annotations were dropped.")
    if n := int((d["nitrate"] < 0).sum()):
        run.flag("caveat", "nitrate_negative", f"{n} SUNA sample(s) are negative; kept (guide 3.5.2: evaluate, do not assume).")
    run.flag("caveat", "nitrate_l2", "Sensor values are OOI L2 salinity_corrected_nitrate, computed by OOI with the profiler's own, uncalibrated CTD; "
             "temperature matchups use that CTD temperature and the cast's CTD temperature 1.")

    specs = [("nearest_profile_temperature", "primary", "temperature", nearest), ("nearest_profile_depth", "depth_matchup", "depth", nearest)]
    before = prof[prof["deployment"] < z["deployment"]]
    if len(before):
        specs.append(("recovery_profile_temperature", "recovery", "temperature", nearest_in(before[before["deployment"] == before["deployment"].max()])))
    specs += [(f"profile_{pid}_temperature", "per_profile", "temperature", pid) for pid in prof.index]
    done = [_variant(*s, d, prof, bottles, par, refdes, run.annotations, n_spikes, n_excl) for s in specs]
    if done[0][0].get("n_matchups", 0) == 0 and done[1][0].get("n_matchups", 0) > 0:
        done[0][0]["role"], done[1][0]["role"] = "temperature_matchup", "primary"
        done[:2] = done[1::-1]
        run.flag("warning", "nitrate_depth_primary", "No bottle temperature falls inside the SUNA record's temperature range, so the primary comparison is by depth.")
    rows, mats, bins = ([x[i] for x in done] for i in range(3))
    primary, out = rows[0], mats[0][mats[0]["outlier"]]
    if len(out):
        run.flag("warning", "nitrate_bottle_outlier", f"Discrete nitrate left out as outlier(s) (|difference - median difference| > {par['bottle_outlier_um']} umol/L): "
                 + ", ".join(f"Niskin {r.niskin} at {r.depth_m:.0f} m, bottle {r.nitrate_bottle:.2f}, sensor {r.sensor_nitrate:.2f}" for r in out.itertuples()) + ".")
    if primary.get("n_matchups", 0) == 0:
        run.flag("warning", "nitrate_no_matchups", "No bottle temperature falls inside the temperature range of the nearest SUNA profile.")

    at = {r["role"]: deployment_at(run.cfg, root, refdes, r["profile_mean_time_utc"]) for r in rows if r["role"] in ("primary", "recovery")}
    rid = {"record_id": run.id["record_id"]}
    return run.write(
        "RCA SUNA nitrate validation", "salinity_corrected_nitrate", rows,
        {"calibration_table": pd.DataFrame(rows).assign(**run.id, **{f"{r}_sha256": run.sha(r) for r in (role, *NITRATE_REQUIRED)}),
         "bottle_matchups": pd.concat(mats, ignore_index=True).assign(**rid), "sensor_profiles": pd.concat(bins, ignore_index=True).assign(**rid),
         "sensor_samples": d.drop(columns=ooi_qc.EXCLUDED).assign(**rid), "profiles": prof.reset_index(), "bottles": bottles},
        at["primary"], {"variant": primary["variant_id"], "offset_um": primary.get("offset_um"), "time_cast_utc": cast_time},
        {"rca:method": par["method"],
         "rca:cruise": cruise_meta({**ycfg, "cast": cast}) | {
             "first_bottle_closure_utc": cast_start, "last_bottle_closure_utc": cast_end, "cast_time_utc": cast_time,
             "definition": "cast_time = midpoint of the cast's first and last bottle closure"},
         "rca:parameters": {"nitrate": par},
         "rca:inputChecks": {"qartod_fail_dropped": n_qartod, "sensor_samples_after_cleaning": int(len(d)), "spikes_removed": int(spikes.sum()), "annotation_excluded": int(n_excl),
                             "n_profiles": int(len(prof)), "bottles": int(len(bottles)), "bottles_usable": int(bottles["usable"].sum()),
                             "nitrate_units": "umol L-1"},
         "rca:profiles": prof.reset_index().to_dict("records"), **({"rca:recoveredDeployment": at["recovery"]} if "recovery" in at else {})},
        "the recovery matchup of this deployment (guide 3.5.3) comes from the next cruise's run; see the deployment summary")
