"""per-deployment calibration summary with grades."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .pipeline import run_key, site_year

_DEP = re.compile(r"deployment(\d{4})_")
_SPAN = re.compile(r"_(\d{8}T\d{6}(?:\.\d+)?)-(\d{8}T\d{6}(?:\.\d+)?)\.nc$")
CONVENTIONS = """
  salinity  offset_psu = median(profiler - CTD);  S_corrected = S_raw - offset_psu.
            Conductivity: C_corrected = slope * C_raw (AN31), salinity recomputed with PSS-78.
  oxygen    O2_corrected = gain * O2_raw. No flat offset.
  nitrate   offset_um = median(bottle - SUNA);  NO3_corrected = NO3_L2 + offset_um (step function, OOI BGC guide 3.5.3).
""".strip()


def _num(x):
    return None if x is None or (isinstance(x, float) and pd.isna(x)) else float(x)


def _r(x, nd=4):
    return None if x is None else round(float(x), nd)


def _deployment(rec: dict, role: str, configured, p: pd.Series) -> int | None:
    """deployment of the primary variant's samples."""
    if not pd.isna(p.get("deployment")):
        return int(p["deployment"])
    t = None if pd.isna(p.get("t1_mean_profiler_time_utc")) else pd.Timestamp(p["t1_mean_profiler_time_utc"]).tz_convert(None)
    files = [(int(m.group(1)), _SPAN.search(u["name"])) for u in rec["prov:wasGeneratedBy"]["prov:used"]
             if u.get("rca:role") == role and (m := _DEP.search(u.get("name", "")))]
    for n, span in files:
        if len(files) == 1 or (span and t is not None and pd.Timestamp(span.group(1)) <= t <= pd.Timestamp(span.group(2))):
            return n
    return int(configured) if configured is not None else None


# ------------------------------------------------------------------ grading
def grade(value, spec: dict) -> str:
    """pass, marginal or fail against target."""
    if value is None:
        return "fail"
    if spec.get("better") == "higher":
        return "pass" if value >= spec["target"] else "marginal" if value > spec["limit"] else "fail"
    return "pass" if value <= spec["target"] else "marginal" if value <= spec["limit"] else "fail"


def _check(crit: dict, name: str, value, units: str, summary: str, details: dict, outcome: str | None = None) -> dict:
    spec = crit[name]
    hi = spec.get("better") == "higher"
    room = (lambda b: None if value is None else _r((value - b) if hi else (b - value), 6))   # > 0: inside the bound
    return {"criterion": name, "severity": spec["severity"], "outcome": outcome or grade(value, spec), "value": value, "units": units,
            "better": "higher" if hi else "lower", "target_value": spec["target"], "limit_value": spec["limit"],
            "target": f"{'>=' if hi else '<='} {spec['target']}", "limit": f"{'>' if hi else '<='} {spec['limit']}",
            "margin_to_target": room(spec["target"]), "margin_to_limit": room(spec["limit"]), "summary": summary, "details": details}


def status(checks: list[dict], dcfg: dict) -> dict:
    """worst level over checks, with names."""
    for c in checks:
        c["level"] = 1 if c["outcome"] in ("pass", "n/a") else int(dcfg["severity_levels"][c["severity"]][c["outcome"]])
    level = max([1] + [c["level"] for c in checks])
    for c in checks:                           # minor marginal check stays level 1
        ok = c["outcome"] != "n/a"
        c.update(assessed=ok, passed=c["outcome"] == "pass" if ok else None, within_limit=c["outcome"] != "fail" if ok else None,
                 sets_status=c["level"] == level > 1)
    issue = lambda c: f"{c['criterion']} {c['outcome']} ({c['severity']}): {c['summary']}"  # noqa: E731
    count = lambda o: sum(c["outcome"] == o for c in checks)  # noqa: E731
    return {"level": level, "label": dcfg["level_labels"][str(level)], "all_checks_pass": all(c["passed"] for c in checks if c["assessed"]),
            "n_pass": count("pass"), "n_marginal": count("marginal"), "n_fail": count("fail"), "n_not_assessed": count("n/a"),
            "checks_passed": {c["criterion"]: c["passed"] for c in checks},
            "set_by_checks": [c["criterion"] for c in checks if c["sets_status"]],
            "set_by": [issue(c) for c in checks if c["sets_status"]],
            "other_issues": [issue(c) for c in checks if not c["sets_status"] and c["outcome"] in ("marginal", "fail")],
            "not_assessed": [f"{c['criterion']}: {c['summary']}" for c in checks if c["outcome"] == "n/a"]}


# ------------------------------------------------------------------ shared checks
def _text(p: pd.Series, col: str) -> str | None:
    return p[col] if isinstance(p.get(col), str) else None


def _int(p: pd.Series, col: str) -> int | None:
    return None if pd.isna(p.get(col)) else int(p[col])


def _time_gap(crit: dict, p: pd.Series) -> dict:
    gap, up, ids = float(p["mean_profiler_minus_cast_h"]), _int(p, "upcast_id"), _text(p, "upcast_ids")
    which = f" (upcast #{up})" if up is not None else f" (mean time of upcasts {ids.replace(';', ', ')})" if ids else ""
    return _check(crit, "time_gap_h", _r(abs(gap), 2), "h", f"profiler samples are {abs(gap):.2f} h {'after' if gap >= 0 else 'before'} the CTD cast{which}",
                  {"profiler_minus_cast_h": _r(gap, 2), "cast_time_utc": p["t1_cast_time_utc"], "mean_profiler_time_utc": p["t1_mean_profiler_time_utc"],
                   "samples_from_utc": p["sample_time_start_utc"], "samples_to_utc": p["sample_time_end_utc"], "upcast_id": up, "upcast_ids": ids})


def _rmse(crit: dict, p: pd.Series, before: str, after: str, units: str, nd: int, extra: dict, not_needed: str | None) -> dict:
    """rmse reduction by the correction."""
    before, after = float(p[before]), float(p[after])
    pct = 100 * (before - after) / before if before else None
    verb = "drops" if after < before else "rises" if after > before else "is unchanged"
    shown = {"umolkg": "umol/kg", "um": "umol/L"}.get(units, units)
    return _check(crit, "rmse_reduction_pct", _r(pct, 1), "%",
                  f"RMSE {verb} from {before:.{nd}f} to {after:.{nd}f} {shown} ({after - before:+.{nd}f} {shown}, "
                  f"{-pct if pct is not None else float('nan'):+.1f}%)" + (f": {not_needed}" if not_needed else ""),
                  {f"rmse_before_{units}": _r(before, nd), f"rmse_after_{units}": _r(after, nd),
                   f"change_{units}": _r(after - before, nd), "change_pct": _r(-pct, 1) if pct is not None else None, **extra},
                  outcome="n/a" if not_needed else None)


def _same_match(tab: pd.DataFrame, p: pd.Series) -> pd.Series:
    """rows matched like the primary."""
    return (tab["match_by"] == p["match_by"]) & (tab["layer"] == p["layer"])


def _match_reliable(crit: dict, p: pd.Series) -> dict:
    """whether primary is the temperature match."""
    ok = p["match_by"] == "temperature"
    return _check(crit, "temperature_match_reliable", int(ok), "",
                  ("the profiler was matched to the shipboard CTD by temperature" if ok else
                   "matching by temperature was not reliable; the same water was matched by depth instead") + f" over {int(p['n_bins'])} depth bins",
                  {"match_by": p["match_by"], "layer": p["layer"], "upcast_sd": _r(_num(p.get("upcast_sd")), 5)})


def _far_cast(crit: dict, tab: pd.DataFrame, p: pd.Series, col: str, nd: int, units: str) -> dict:
    """correction staleness beyond the max gap."""
    gap, max_gap, u = abs(float(p["mean_profiler_minus_cast_h"])), crit["far_cast_agreement"]["max_gap_h"], f" {units}" if units else ""
    both = {r["match_by"]: float(r[col]) for _, r in tab[tab["role"].isin(("primary", "temperature_matchup", "depth_matchup"))].iterrows()}
    det = {"gap_h": _r(gap, 1), "max_gap_h": max_gap, **{f"by_{k}": _r(v, nd + 1) for k, v in both.items()}}
    d, outcome = None, None
    if gap <= max_gap:
        text, outcome = f", within {max_gap:g} h", "n/a"
    elif len(both) < 2 or p["match_by"] != "temperature":
        text, outcome = f" (over {max_gap:g} h) and there is no reliable temperature match to confirm the correction", "fail"
    else:
        d = _r(abs(both["temperature"] - both["depth"]), nd)
        text = f" (over {max_gap:g} h); matching by temperature gives {both['temperature']:.{nd}f}{u} and by depth {both['depth']:.{nd}f}{u}"
    return _check(crit, "far_cast_agreement", d, units, f"cast and profiles are {gap:.0f} h apart{text}", det, outcome)


def _vs_single(crit: dict, name: str, tab: pd.DataFrame, p: pd.Series, col: str, single_ids: list[str], nd: int, units: str) -> dict:
    like = tab[_same_match(tab, p)]
    v = like.loc[like["role"] == "per_upcast", col].dropna()
    spread = {} if v.empty else {"n_upcasts": int(v.size), "per_upcast_min": _r(v.min(), 5), "per_upcast_max": _r(v.max(), 5),
                                 "per_upcast_range": _r(v.max() - v.min(), 5), "per_upcast_sd": _r(v.std(ddof=1), 5) if v.size > 1 else None}
    single = next((x for x in single_ids if x in like.index), None)
    if single is None:
        return _check(crit, name, None, units, f"no single-upcast variant ({', '.join(single_ids)}) in this run", spread, outcome="n/a")
    mine, other, n = float(p[col]), float(tab.loc[single, col]), _int(p, "n_upcasts")
    d, f = abs(mine - other), f"{'+' if units else ''}.{nd}f"            # offsets carry a sign, gains do not
    text = (f"{f'{n}-upcast mean' if n else 'primary'} {mine:{f}} vs the single upcast nearest the cast {other:{f}} "
            f"({single}): differ by {d:.{nd}f}{f' {units}' if units else ''}")
    if spread:
        text += (f"; {v.size} single upcast{'s' if v.size != 1 else ''} range {spread['per_upcast_min']:{f}} to {spread['per_upcast_max']:{f}}"
                 + (f" (SD {spread['per_upcast_sd']:.{nd}f})" if spread["per_upcast_sd"] else ""))
    return _check(crit, name, _r(d, nd), units, text, {"primary": _r(mine, nd + 1), "single_upcast": _r(other, nd + 1), "single_upcast_variant": single, **spread})


def _entry(rec: dict, p: pd.Series, needed: bool | None, flat: dict | None, function: dict | None, basis: dict, checks: list[dict]) -> dict:
    """summary of one calibrated deployment."""
    on = json.loads(_text(p, "annotations_on_samples") or "[]")
    if "n_upcasts" in p:
        basis |= {"n_upcasts": _int(p, "n_upcasts"), "upcast_ids": _text(p, "upcast_ids"), "reference_extrapolated": bool(p["reference_extrapolated"]),
                  "n_bins_outside_reference": int(p["n_bins_outside_reference"])}
    return {"correction_needed": needed, "flat_offset": flat, "function_offset": function,
            "basis": {"variant": p.name, **basis, "profiler_minus_cast_h": round(float(p["mean_profiler_minus_cast_h"]), 2)},
            "annotations": {"n_in_request": len(rec["rca:ooinet"].get("annotations") or []), "has_annotations_on_samples": bool(on), "n_on_samples": len(on),
                            "has_exclusion_annotation": any(a["exclusion_flag"] for a in on),
                            "n_samples_dropped_by_annotation": int(p["n_annotation_excluded"]), "on_samples": on},
            "checks": checks}


def _range(p: pd.Series) -> dict:
    return {"n_bins": int(p["n_bins"]), "depth_range_m": [_r(p["depth_min_m"], 1), _r(p["depth_max_m"], 1)]}


# ------------------------------------------------------------------ salinity
def _reference(crit: dict, rec: dict, sensor: str) -> dict:
    name, bc = "reference_median_abs_psu", rec.get("rca:bottleCheck") or {}
    ref, few = bc.get(sensor), crit["reference_median_abs_psu"]["min_bottles"]
    if not ref:
        return _check(crit, name, None, "PSU", f"no CTD vs Autosal check for {sensor} in the record", {"sensor": sensor}, outcome="fail")
    det = {"sensor": ref.get("sensor", sensor), "n_bottles": ref["n"], "n_flagged": ref["n_outliers_flagged"],
           "median_all_psu": _r(ref["median_diff_psu"]), "rmse_all_psu": _r(ref["rmse_psu"]),
           "other_sensor_median_psu": {k: _r((v.get("without_outliers") or {}).get("median_diff_psu")) for k, v in bc.items() if k != sensor},
           "min_bottles": few, "n_excluded_by_flag": ref.get("n_excluded_by_flag", 0)}
    wo = ref.get("without_outliers")
    if not wo:
        return _check(crit, name, None, "PSU", f"CTD {sensor} vs Autosal: every one of {ref['n']} bottles is flagged as an outlier "
                      f"(median of all {ref['median_diff_psu']:+.4f} PSU), so the reference cannot be confirmed", det, outcome="fail")
    v = _r(abs(wo["median_diff_psu"]))
    text = (f"CTD {sensor} minus Autosal: median {wo['median_diff_psu']:+.4f} PSU, RMSE {wo['rmse_psu']:.4f} PSU over "
            f"{wo['n']} bottles ({ref['n_outliers_flagged']} of {ref['n']} flagged)"
            + (f"; {ref['n_excluded_by_flag']} more left out by the cruise's own bottle flags" if ref.get("n_excluded_by_flag") else ""))
    unsure = wo["n"] < few and grade(v, crit[name]) == "pass"
    return _check(crit, name, v, "PSU", text + (f"; fewer than {few} usable bottles" if unsure else ""),
                  {**det, "n_used": wo["n"], "median_used_psu": _r(wo["median_diff_psu"]), "rmse_used_psu": _r(wo["rmse_psu"])}, "marginal" if unsure else None)


def _sensor_agreement(crit: dict, tab: pd.DataFrame, p: pd.Series) -> dict:
    same = (tab["role"] != "per_upcast") & (tab["selection"] == p["selection"]) & _same_match(tab, p) & \
           (tab["reference_depth_col"] == p["reference_depth_col"]) & (tab["reference_sal_col"] != p["reference_sal_col"])
    if not pd.isna(p["upcast_id"]):
        same &= tab["upcast_id"] == p["upcast_id"]
    if not same.any():
        return _check(crit, "sensor_agreement_psu", None, "PSU", "no variant against the other CTD sensor in this run", {}, outcome="n/a")
    q = tab[same].iloc[0]
    d = abs(float(p["offset_psu"]) - float(q["offset_psu"]))
    return _check(crit, "sensor_agreement_psu", _r(d), "PSU",
                  f"offset against {p['reference_sal_col']} {p['offset_psu']:+.4f} vs against {q['reference_sal_col']} {q['offset_psu']:+.4f}: differ by {d:.4f} PSU",
                  {"variant": q.name, "offset_primary_sensor_psu": _r(p["offset_psu"], 5), "offset_other_sensor_psu": _r(q["offset_psu"], 5)})


def _salinity_entry(rec: dict, tab: pd.DataFrame, p: pd.Series, dcfg: dict) -> dict:
    crit, res = dcfg["salinity"], dcfg["salinity_resolution_psu"]
    off, slope, iqr = float(p["offset_psu"]), _num(p["an31_slope"]), float(p["iqr_psu"])
    sb, so, ss = (_num(p[c]) for c in ("rmse_before_common_bins_psu", "rmse_after_offset_common_bins_psu", "rmse_after_slope_common_bins_psu"))
    checks = [
        _rmse(crit, p, "rmse_before_psu", "rmse_after_offset_psu", "PSU", 4,
              {**_range(p), "an31_rmse_after_slope_psu": _r(ss), "an31_change_vs_offset_psu": _r(ss - so) if None not in (ss, so) else None,
               "an31_common_bins_rmse_before_psu": _r(sb)},
              f"offset within the +/-{res} PSU this comparison resolves, no correction needed" if abs(off) <= res else None),
        _match_reliable(crit, p),
        _far_cast(crit, tab, p, "offset_psu", 4, "PSU"),
        _reference(crit, rec, str(p["reference_sal_col"])),
        _vs_single(crit, "primary_minus_single_upcast_psu", tab, p, "offset_psu", dcfg["single_upcast_variants"], 4, "PSU"),
        _check(crit, "iqr_psu", _r(iqr), "PSU",
               f"per-bin profiler-CTD differences have an IQR of {iqr:.4f} PSU over {int(p['n_bins'])} bins "
               f"({p['depth_min_m']:.0f}-{p['depth_max_m']:.0f} m), {iqr / abs(off) if off else float('inf'):.1f}x the offset",
               {"offset_psu": _r(off, 5), "iqr_over_abs_offset": _r(iqr / abs(off), 2) if off else None,
                "n_bins": int(p["n_bins"]), "n_profiler_samples": int(p["n_profiler_samples"])}),
        _sensor_agreement(crit, tab, p),
        _time_gap(crit, p)]
    return _entry(rec, p, abs(off) > res,
                  {"value": round(-off, 4), "units": "PSU", "apply": f"S_corrected = S_raw {'+' if off <= 0 else '-'} {abs(off):.4f}",
                   "offset_psu_profiler_minus_ctd": round(off, 4)},
                  None if slope is None else {"slope": round(slope, 6), "apply": f"C_corrected = {slope:.6f} * C_raw (AN31), S from PSS-78"},
                  {"n_profiler_samples": int(p["n_profiler_samples"])}, checks)


# ------------------------------------------------------------------ oxygen
def _oxygen_entry(rec: dict, tab: pd.DataFrame, p: pd.Series, dcfg: dict) -> dict:
    crit, res = dcfg["oxygen"], dcfg["oxygen_resolution_gain"]
    g, direct, gi = float(p["dofsta_gain"]), _num(p["dofsta_vs_winkler_direct_gain"]), float(p["dofsta_gain_iqr"])
    dep, nw, nwa, ctd = abs(g - 1), int(p["n_winkler"]), int(p["n_winkler_available"]), _r(p["ctd_gain"], 5)
    checks = [
        _rmse(crit, p, "rmse_before_umolkg", "rmse_after_umolkg", "umolkg", 2, _range(p),
              f"gain within +/-{res} of 1, the SBE43's accuracy, no correction needed" if dep <= res else None),
        _match_reliable(crit, p),
        _far_cast(crit, tab, p, "dofsta_gain", 3, ""),
        _check(crit, "chain_vs_direct_gain", None, "", "no direct DOFSTA vs Winkler gain in this run", {}, outcome="n/a") if direct is None else
        _check(crit, "chain_vs_direct_gain", _r(abs(g - direct), 5), "",
               f"gain via the CTD {g:.5f} vs DOFSTA directly against {nw} Winkler bottles {direct:.5f}: differ by {abs(g - direct):.5f}",
               {"gain_via_ctd": _r(g, 5), "gain_direct": _r(direct, 5), "n_winkler": nw, "ctd_gain": ctd, "ctd_gain_iqr": _r(p["ctd_gain_iqr"], 5)}),
        _vs_single(crit, "primary_minus_single_upcast_gain", tab, p, "dofsta_gain", dcfg["single_upcast_variants_oxygen"], 4, ""),
        _check(crit, "gain_departure_from_one", _r(dep, 5), "",
               f"DOFSTA gain {g:.5f} is {100 * dep:.1f}% from 1 (the OOI BGC guide quotes 5-10% SBE43 drift over a 100-day deployment)",
               {"gain": _r(g, 5), "departure_pct": _r(100 * dep, 2), "ctd_gain": ctd}),
        _check(crit, "winkler_bottles_used", nw, "bottles", f"{nw} of {nwa} Winkler bottles reached the shipboard CTD profile and set the CTD gain",
               {"n_winkler_used": nw, "n_winkler_available": nwa, "n_winkler_direct_gain": int(p["n_winkler_direct"]), "bottle_source": p.get("bottle_source")}),
        _check(crit, "gain_iqr", _r(gi), "", f"per-bin DOFSTA gain has an IQR of {gi:.4f} over {int(p['n_bins'])} bins "
               f"({p['depth_min_m']:.0f}-{p['depth_max_m']:.0f} m)", {"gain": _r(g, 5), "n_bins": int(p["n_bins"])}),
        _time_gap(crit, p)]
    return _entry(rec, p, dep > res, None, {"gain": round(g, 5), "apply": f"O2_corrected = {g:.5f} * O2_raw", "ctd_gain": ctd},
                  {"n_winkler": nw, "n_winkler_available": nwa, "bottle_source": p.get("bottle_source")}, checks)


# ------------------------------------------------------------------ nitrate
def _nitrate_entry(rec: dict, tab: pd.DataFrame, p: pd.Series, dcfg: dict) -> dict:
    crit, acc = dcfg["nitrate"], rec["rca:parameters"]["nitrate"]["accuracy_um"]
    n, n_out, off, gap = _int(p, "n_matchups") or 0, _int(p, "n_outliers") or 0, _num(p.get("offset_um")), float(p["hours_from_cast"])
    checks = [_check(crit, "matchups_used", n, "bottles",
                     f"{n} of {int(p['n_bottles_usable'])} usable bottles matched the SUNA profile by {p['match_by']} ({n_out} left out as outliers)",
                     {"n_matchups": n, "n_bottles_usable": int(p["n_bottles_usable"]), "n_outliers": n_out})]
    if off is None:
        checks.append(_check(crit, "offset_abs_um", None, "umol/L", "no matchups, no offset", {}, outcome="fail"))
    else:
        slope, r2, icpt = (_num(p.get(c)) for c in ("fit_slope", "fit_r2", "fit_intercept_um"))
        other = tab[tab["role"].isin(("depth_matchup", "temperature_matchup")) & tab["offset_um"].notna()]
        pp = tab[tab["role"] == "per_profile"]["offset_um"].dropna()
        checks += [
            # one point fits any offset exactly
            _rmse(crit, p, "rmse_before_um", "rmse_after_um", "um", 2, {"n_matchups": n}, "fewer than 3 matchups" if n < 3 else
                  f"offset within the +/-{acc} umol/L accuracy, no correction needed" if abs(off) <= acc else None),
            _check(crit, "offset_abs_um", _r(abs(off), 3), "umol/L", f"bottle - SUNA median {off:+.2f} umol/L (sensor accuracy +/-{acc} umol/L, guide 3.1)",
                   {"offset_um": _r(off, 3), "offset_iqr_um": _r(p["offset_iqr_um"], 3), "accuracy_um": acc}),
            _check(crit, "fit_r2", _r(r2), "", "no fit (fewer than 3 matchups)" if r2 is None else f"SUNA = {icpt:+.2f} + {slope:.3f} x bottle, R^2 {r2:.3f}",
                   {"slope": _r(slope), "intercept_um": _r(icpt, 3)}, outcome="n/a" if r2 is None else None),
            _check(crit, "fit_slope_departure", None, "", "no fit", {"slope": None}, outcome="n/a") if slope is None else
            _check(crit, "fit_slope_departure", _r(abs(slope - 1)), "", f"fit slope {slope:.3f} is {100 * abs(slope - 1):.1f}% from 1", {"slope": _r(slope)})]
        if len(other):
            od, by = float(other.iloc[0]["offset_um"]), other.iloc[0]["match_by"]
            checks.append(_check(crit, "temperature_vs_depth_offset_um", _r(abs(off - od), 3), "umol/L",
                                 f"offset matched by {p['match_by']} {off:+.2f} vs by {by} {od:+.2f} umol/L", {f"offset_{by}_um": _r(od, 3)}))
        else:
            checks.append(_check(crit, "temperature_vs_depth_offset_um", None, "umol/L", "only one of the temperature and depth matchups has bottles", {}, outcome="n/a"))
        if p.get("profile_kind") == "parked":
            checks.append(_check(crit, "full_profile", None, "", "the SUNA record nearest the cast was taken with the profiler "
                                 f"parked ({p['depth_span_m']:.0f} m span): one-point comparison", {"depth_span_m": _r(p["depth_span_m"], 1)}, outcome="fail"))
        if len(pp) > 1:
            checks.append(_check(crit, "profile_offset_range_um", _r(pp.max() - pp.min(), 3), "umol/L",
                                 f"{len(pp)} SUNA profiles in the request give offsets {pp.min():+.2f} to {pp.max():+.2f} umol/L",
                                 {"n_profiles": int(len(pp)), "min_um": _r(pp.min(), 3), "max_um": _r(pp.max(), 3)}))
    checks.append(_check(crit, "time_gap_h", _r(abs(gap), 2), "h",
                         f"SUNA profile {abs(gap):.2f} h {'after' if gap >= 0 else 'before'} the CTD cast (profile #{int(p['profile_id'])})",
                         {"profiler_minus_cast_h": _r(gap, 2), "profile_mean_time_utc": p["profile_mean_time_utc"]}))
    return _entry(rec, p, None if off is None else abs(off) > acc,
                  None if off is None else {"value": round(off, 3), "units": "umol/L", "apply": f"NO3_corrected = NO3_L2 {'+' if off >= 0 else '-'} {abs(off):.3f}"},
                  None, {"match_by": p["match_by"], "profile_id": int(p["profile_id"]), "n_matchups": n,
                         "within_accuracy": None if pd.isna(p.get("within_accuracy")) else bool(p["within_accuracy"])}, checks)


# ------------------------------------------------------------------ summary
def runs(cfg: dict):
    """every configured run's year, site, variable."""
    for year, y in sorted(cfg["years"].items()):
        for site, t in ((None, y), *sorted(y.get("sites", {}).items())):
            yield from ((year, site, v) for v in VARIABLES if v == "salinity" or v in t)


# variable to summary entry, role, column
VARIABLES = {"salinity": (_salinity_entry, "profiler_nc", "offset_psu", "PSU"), "oxygen": (_oxygen_entry, "dofsta_nc", "dofsta_gain", ""),
             "nitrate": (_nitrate_entry, "nutnr_nc", "offset_um", "umol/L")}


def _points(rec: dict, tab: pd.DataFrame, var: str, run: str) -> list[dict]:
    """comparisons that locate a deployment end."""
    (_, _, col, units), nitrate = VARIABLES[var], var == "nitrate"
    out = []
    for role, at in (("primary", rec["rca:deployment"]), ("recovery", rec.get("rca:recoveredDeployment"))):
        r = tab[tab["role"] == role]
        if at and at.get("point") and len(r) and not pd.isna(r.iloc[0][col]):
            r = r.iloc[0]
            out.append({"deployment": at["deployment"], "point": at["point"], "run": run, "variant": r.name, "value": float(r[col]), "units": units,
                        "time_utc": str(r["profile_mean_time_utc" if nitrate else "t1_mean_profiler_time_utc"]),
                        "days_since_start": _r(at["days_since_start"], 1), "n_matchups": int(r["n_matchups"]) if nitrate else None})
    return out


def _drift(points: list[dict], min_matchups: int) -> list[dict]:
    """correction change between t1 and t2."""
    use, out = [p for p in points if p["n_matchups"] is None or p["n_matchups"] >= min_matchups], []
    for n in sorted({p["deployment"] for p in use}):
        a, b = (next((p for p in use if p["deployment"] == n and p["point"] == w), None) for w in ("start", "end"))
        if a and b:
            days, change = (pd.Timestamp(b["time_utc"]) - pd.Timestamp(a["time_utc"])).total_seconds() / 86400, b["value"] - a["value"]
            out.append({"deployment": n, "start": a, "end": b, "change": _r(change, 5), "days": _r(days, 1),
                        "change_per_100_days": _r(100 * change / days, 5), "units": a["units"]})
    return out


def summarize(cfg: dict, outputs: str | Path) -> dict:
    dcfg, sites = cfg["deployments"], cfg.get("sites", {})
    groups, points = {}, {}
    for year, site, var in runs(cfg):
        ycfg, key = site_year(cfg, year, site), run_key(cfg, year, site)
        own, table = ycfg if var == "salinity" else ycfg[var], sites.get(ycfg.get("site"), {})
        folder = Path(outputs) / key / ("" if var == "salinity" else var)
        recp, missp = folder / "calibration_record.json", folder / "missing.json"
        rec = json.loads(recp.read_text(encoding="utf8")) if recp.is_file() else None
        refdes = table.get("profiler_reference_designator" if var == "salinity" else f"{var}_reference_designator")
        g = groups.setdefault((var, refdes), {"refdes": refdes, "variable": var, "site": ycfg.get("site"), "site_name": table.get("name"), "deployments": []})
        d = {"year": int(year), "run": key, "cruise": ycfg.get("cruise"), "ship_cruise_id": ycfg.get("ship_cruise_id"),
             "cast": own.get("cast") or ycfg.get("cast"), "deployment": ycfg.get("deployment")}
        g["deployments"].append(d)
        if missp.is_file() or rec is None:                   # optional reason the run cannot be made
            miss = [m["role"] for m in json.loads(missp.read_text(encoding="utf8"))["missing"]] if missp.is_file() else None
            reason = own.get("reason") or (f"missing input: {', '.join(miss)}" if miss is not None else
                                           "pipeline not run" if "profiler_nc" in ycfg.get("inputs", {}) else "profiler data not requested yet")
            d |= {"calibrated": False, **({"calibration": "not run", "reason": reason} if miss is None else {"calibration": "missing input", "missing": miss}),
                  "status": {"level": None, "label": "not assessed", "reason": reason}}
            continue
        tab = pd.read_csv(folder / "calibration_table.csv").set_index("variant_id")
        entry, role, *_ = VARIABLES[var]
        p = tab.loc[rec["rca:primaryVariant"]]
        body = entry(rec, tab, p, dcfg)
        d |= {"deployment": _deployment(rec, role, ycfg.get("deployment"), p), "point": rec["rca:deployment"]["point"], "calibrated": True,
              "calibration": "calibrated", "record_id": rec["@id"], "status": status(body["checks"], dcfg), **body}
        points.setdefault((var, refdes), []).extend(_points(rec, tab, var, key))
    for k, g in groups.items():
        g["drift"] = _drift(points.get(k, []), dcfg["drift_min_matchups"])
        g["deployments"].sort(key=lambda d: (d["deployment"] is None, d["deployment"] or 0, d["year"]))
    return {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "conventions": CONVENTIONS, "criteria": dcfg,
            "instruments": sorted(groups.values(), key=lambda g: (list(VARIABLES).index(g["variable"]), g["site"] != sites.get("default"),
                                                                   g["site"] or "", g["refdes"] or ""))}


# --- yaml without extra dependency ---
_PLAIN = re.compile(r"[A-Za-z0-9_./()+=~][A-Za-z0-9_./()+*=<>~ -]*(?<! )")
_RESERVED = re.compile(r"na|true|false|null|~|yes|no|on|off|y|n|=.*|[-+]?(\d[\d_]*\.?\d*|\.\d+)(e[-+]?\d+)?|[-+]?\.?(inf|infinity|nan)", re.I)     # not read back as text


def _scalar(v) -> str:
    if v is None or isinstance(v, bool):
        return json.dumps(v)
    if isinstance(v, (int, float)):
        s = repr(v)
        return s.replace("e", ".0e") if "e" in s and "." not in s else s     # yaml 1.1 needs the 3.0e-05 form
    s = str(v)
    return s if _PLAIN.fullmatch(s) and not _RESERVED.fullmatch(s) else json.dumps(s)


def to_yaml(obj, indent: int = 0) -> str:
    """block-style yaml for plain data."""
    pad, lines = "  " * indent, []
    if not isinstance(obj, (dict, list)):
        return pad + _scalar(obj)
    for k, v in obj.items() if isinstance(obj, dict) else enumerate(obj):
        head, deep = f"{pad}{k}:" if isinstance(obj, dict) else f"{pad}-", isinstance(v, (dict, list))
        if not (deep and v):
            lines.append(f"{head} {json.dumps(v) if deep else _scalar(v)}")
        elif isinstance(obj, dict):
            lines += [head, to_yaml(v, indent + 1)]
        else:
            lines.append(f"{head} {to_yaml(v, indent + 1).lstrip()}")
    return "\n".join(lines)
