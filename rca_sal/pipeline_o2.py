"""oxygen calibration of one run."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import calibrate as cal
from . import oxygen as ox
from . import ooi_qc, profiler, seabird
from .pipeline import OXYGEN_BOTTLE_ROLES, OXYGEN_DATA_ROLES, OXYGEN_REQUIRED, PROJECT_ROOT, MissingInputError, Run, deployment_at, flag, qartod_note, require_roles


def _summary_flags(wink: pd.DataFrame) -> list[dict]:
    """caveats from discrete summary flags."""
    bits, out = wink["o2_flag"].map(ox.summary_flag_bits), []
    for severity, code, hit, what in (
            ("warning", "winkler_flag_missing", bits.isna(), "have no oxygen flag; they are kept as unflagged"),
            ("caveat", "winkler_flag_bit7", bits.map(lambda b: 7 in (b or ())), "are flagged as processed with an alternative method (see the cruise's notes); they are kept"),
            ("caveat", "winkler_flag_bit0", bits.map(lambda b: 0 in (b or ())), "are flagged as carry a note (see the cruise's notes); they are kept")):
        if hit.any():
            out.append(flag(severity, code, f"{int(hit.sum())} discrete-summary oxygen row(s) (Niskin {sorted({int(n) for n in wink.loc[hit, 'niskin']})}) {what}."))
    return out


def run_year_oxygen(year: int, config_path: str | Path, out_root: str | Path, root: Path = PROJECT_ROOT, site: str | None = None) -> dict:
    run = Run("oxygen", year, config_path, out_root, root, site)
    ocfg, par, opar, cast = run.own, run.par, run.par["oxygen"], run.cast
    shared = ("reference_cnv", "reference_btl", "discrete_summary_csv", "profile_index_csv")
    inputs = {k: run.ycfg["inputs"][k] for k in shared if k in run.ycfg["inputs"]} | ocfg["inputs"]
    require_roles(inputs, OXYGEN_REQUIRED)
    role = next((r for r in OXYGEN_DATA_ROLES if r in inputs), OXYGEN_DATA_ROLES[-1])
    require_roles(inputs, (role,))
    if not any(r in inputs for r in OXYGEN_BOTTLE_ROLES):
        raise MissingInputError([{"role": " or ".join(OXYGEN_BOTTLE_ROLES), "path": "(not configured for this year)"}])
    P = run.load(inputs, [*(("reference_hex", "reference_xmlcon") if ocfg.get("ctd_o2_offset_reference") else ()),
                          *(("winkler_cnv",) if ocfg.get("winkler_cast") else ())])

    ctd, hdr, _ = run.read_cast()
    analog, startups = None, {}
    if ocfg.get("ctd_o2_offset_reference"):
        ctd, analog = ox.remove_analog_offset(ctd, seabird.read_hex_voltages(P("reference_hex")), seabird.read_xmlcon_sensors(P("reference_xmlcon")),
                                              ocfg["ctd_o2_offset_reference"])
        run.flag("warning", "ctd_o2_analog_offset_removed", f"The shipboard CTD's analog channels carry an offset: the {analog['reference_channel_type']} "
                 f"channel (voltage {analog['reference_voltage_channel']}) reads a median {analog['reference_v_median']:.3f} V instead of 0 V. "
                 f"It was subtracted scan by scan from the SBE43 (SN {analog['oxygen_sensor_serial']}) voltage before the Winkler gain, "
                 f"lowering the CTD oxygen by a median {analog['o2_removed_mll_median']:.2f} ml/l.")

    def oxygen_profiles(scans, header, name):
        """cast scans with oxygen in umol/kg."""
        scans, startups[name] = ox.drop_startup(scans, float(header["interval_s"]), opar["startup"])
        if s := startups[name]:
            run.flag("warning", "ctd_o2_startup_removed", f"Shipboard oxygen of {name} above {s['removed_to_pressure_dbar']:.0f} dbar is not used: it rose by "
                     f"{s['rise_mll']:.1f} ml/l at {s['jump_pressure_dbar']:.0f} dbar, {s['seconds_in_water']:.0f} s after the CTD entered the water, as when the pump starts late.")
        scans["o2_ctd_umolkg"] = ox.ctd_o2_umolkg(scans)
        return {"raw": scans, "downcast": run.downcast(scans)}

    refs = at_winkler = oxygen_profiles(ctd, hdr, P("reference_cnv").stem)
    ctd, down = refs["raw"], refs["downcast"]
    if "sbox0Mm/Kg" not in ctd.columns:
        run.flag("caveat", "ctd_o2_converted", "The .cnv has no sbox0Mm/Kg column, so shipboard SBE43 oxygen was converted from ml/l to umol/kg "
                 "with the Sea-Bird formula (ml/l x 44660 / (EOS-80 sigma-theta + 1000)), using sal00, t090C and prDM.")
    run.flag("caveat", "ctd_processing", f"Reference .cnv was processed with {', '.join(hdr.get('processing', [])) or 'unknown steps'} only; "
             "alignctd / celltm / loopedit are not applied, which matters for the SBE43 oxygen sensor.")

    winks, wink_cast, wink_cnv = {}, cast, "reference_cnv"
    if ocfg.get("winkler_cast"):                      # winklers of another cast, own ctd
        wink_cast, wink_cnv = ocfg["winkler_cast"], "winkler_cnv"
        at_winkler = oxygen_profiles(*seabird.read_cnv(P("winkler_cnv")), P("winkler_cnv").stem)
        run.flag("caveat", "winkler_other_cast", f"The shipboard CTD gain comes from the Winkler bottles of {wink_cast}, taken with the same shipboard sensor: "
                 f"{ocfg['winkler_cast_reason']}. The gain is applied to the oxygen profile of {cast}.")
    if "discrete_summary_csv" in inputs:
        winks["summary"] = ox.read_discrete_oxygen(P("discrete_summary_csv"), wink_cast, ctd_file=P(wink_cnv).stem)
        run.flag("caveat", "winkler_from_summary", "Winkler oxygen is the discrete summary's mL/L value converted to umol/kg with the Sea-Bird formula, "
                 "using the CTD salinity 1, temperature 1 and pressure at each bottle closure.")
        run.flags += _summary_flags(winks["summary"])
    if "winkler_xls" in inputs:
        winks["workbook"] = ox.read_winkler(P("winkler_xls"), wink_cast)
    bad = next(iter(winks.values()))["bottle_flag"].isin(opar["winkler_bad_flags"])            # of the summary, else of the workbook
    if bad.any():
        run.flag("warning", "winkler_flagged", f"{int(bad.sum())} Winkler row(s) carry a bad bottle flag; excluded from every variant except the exact reproduction.")

    q = run.par["qartod"]
    read = ox.read_oxygen_zarr if role == "oxygen_zarr" else ox.read_dofsta_nc
    d, n_qartod = ooi_qc.drop_qartod_fail(read(P(role), q["oxygen"], q["fail"]))
    if role == "oxygen_zarr":
        run.flag("info", "oxygen_from_zarr", "Profiler oxygen is corrected_dissolved_oxygen of the public Zarr store the package applies to (the profiler CTD stream, "
                 "where OOI merges the DOFSTA), over the window of the OOINet DOFSTA file; depth is computed from its pressure and the store's latitude.")
    if n_qartod:
        run.flags.append(qartod_note(n_qartod, "DOFSTA", q, "oxygen"))
    units = d.attrs.get("units")
    if units != "umol kg-1":
        raise ValueError(f"unexpected DOFSTA O2 units {units!r}")
    d = ooi_qc.mark_exclusions(d, run.annotations, run.refdes)
    if ocfg.get("winkler_within_profiler_range"):
        deepest = float(d["depth_m"].max())
        for k, v in list(winks.items()):
            winks[k] = ox.within_profiler_range(v, deepest)
            run.flag("caveat", "winkler_depth_limited", f"Winkler bottles deeper than the profiler's deepest sample ({deepest:.0f} m) are not used for the "
                     f"ship-sensor gain: {len(v) - len(winks[k])} of {len(v)} rows from the {k} left out.")
        if all(v.empty for v in winks.values()):
            raise ValueError(f"no Winkler bottle of cast {wink_cast} lies within the profiler's depth range (0-{deepest:.0f} m)")
    labelled = profiler.label_upcasts(d, profiler.UpcastParams(**par["upcast"]))
    summ = profiler.upcast_summary(labelled)
    if summ.empty:
        raise ValueError("no DOFSTA upcasts found")
    pindex = run.index_upcasts(d)

    def one(var, picked):
        dc, wc = var["ctd_depth_col"], var["winkler_depth_col"]
        source = var.get("bottles") or ("summary" if "summary" in winks else "workbook")
        if source not in winks:
            raise ValueError(f"variant {var['id']} wants Winkler bottles from the {source} but none is configured")
        w = winks[source]
        if var.get("use_winkler_flags"):
            w = w[~w["bottle_flag"].isin(opar["winkler_bad_flags"])]
        wr = at_winkler[var["ref"]]                                                    # the cast the bottles were taken on
        g = ox.winkler_gain(w[wc], w["o2_winkler_umolkg"], wr[dc], wr["o2_ctd_umolkg"], bool(var.get("extrapolate_reference", par["extrapolate_reference"])))
        ref = refs[var["ref"]]
        ref = ref.assign(o2_ctd_calibrated=ref["o2_ctd_umolkg"] * g.gain)
        # dofsta gain already includes ctd gain
        row, series, res, _, _, by_depth = run.compare(var, picked, ref, dc, "o2_ctd_calibrated", "o2_umolkg", ["o2_umolkg", "temperature_c"],
                                                       ("o2_umolkg",) if var["smooth"] else ())
        # direct dofsta vs winkler check
        ratio = w["o2_winkler_umolkg"].to_numpy(float) / cal.reference_at(w[wc], by_depth.index, by_depth["o2_umolkg"], row["reference_extrapolated"])
        ratio = ratio[np.isfinite(ratio)]
        wtab = pd.DataFrame({
            "variant_id": var["id"], "bottle_source": source, "niskin": w["niskin"].to_numpy(), "bottle_flag": w["bottle_flag"].to_numpy(),
            "winkler_depth_m": w["depth_m"].to_numpy(), "winkler_pressure_dbar": w["pressure_dbar"].to_numpy(),
            "o2_winkler_umolkg": w["o2_winkler_umolkg"].to_numpy(), "o2_ctd_at_winkler_umolkg": g.ctd_at_winkler, "ratio_winkler_over_ctd": g.ratios})
        ctd_prof = None if var["role"] == "per_upcast" else pd.DataFrame({
            "variant_id": var["id"], "depth_m": ref[dc].to_numpy(), "temperature_c": ref["t090C"].to_numpy(), "o2_ctd_umolkg": ref["o2_ctd_umolkg"].to_numpy(),
            "o2_ctd_calibrated_umolkg": ref["o2_ctd_calibrated"].to_numpy()})
        return row | {
            "bottle_source": source, "smoothed": bool(var["smooth"]) and row["match_by"] != "temperature", "winkler_depth_col": wc, "ctd_depth_col": dc,
            "winkler_flags_applied": bool(var.get("use_winkler_flags")), "n_dofsta_samples": int(len(picked[0])), "n_winkler": g.n,
            "n_winkler_available": int(len(w)), "n_winkler_direct": int(ratio.size), "ctd_gain": g.gain, "ctd_gain_iqr": g.iqr, "dofsta_gain": res.value,
            "dofsta_gain_iqr": res.iqr, "rmse_before_umolkg": res.rmse, "rmse_after_umolkg": res.rmse_after,
            "dofsta_vs_winkler_direct_gain": float(np.median(ratio)) if ratio.size else float("nan"),
        }, series.assign(corrected=series["raw"] * res.value), wtab, ctd_prof

    rows, (profiles, wtab, ctd_profiles) = run.run_variants(d, labelled, summ, pindex, "DOFSTA", "dofsta_gain_iqr", one, workbook="workbook" in winks)
    cols, primary = run.stamp(role, *OXYGEN_BOTTLE_ROLES, "reference_cnv"), next(r for r in rows if r["role"] == "primary")
    return run.write(
        "RCA DOFSTA oxygen gain", "corrected_dissolved_oxygen", rows,
        {"calibration_table": pd.DataFrame(rows).assign(**cols), "binned_profiles": profiles.assign(**cols), "winkler_check": wtab.assign(**run.id),
         "ctd_o2_profiles": ctd_profiles.assign(**run.id), "upcasts": summ.reset_index().assign(record_id=run.id["record_id"])},
        deployment_at(run.cfg, root, run.refdes, primary["t1_mean_profiler_time_utc"]), run.points(rows, ctd_gain="ctd_gain", dofsta_gain="dofsta_gain"),
        run.shared_body(summ, pindex) | {
            **({"rca:ctdO2AnalogOffset": analog} if analog else {}), "rca:ctdO2Startup": startups,
            "rca:inputChecks": {"qartod_fail_dropped": n_qartod, "ctd_header": hdr, "ctd_scans_total": int(len(ctd)), "ctd_scans_downcast_reference": int(len(down)),
                                "winkler_rows": {k: int(len(v)) for k, v in winks.items()}, "winkler_rows_flagged_bad": int(bad.sum()),
                                "dofsta_samples": int(len(d)), "dofsta_o2_units": units, "n_upcasts": int(len(summ)),
                                "dofsta_time_start": d["time"].min(), "dofsta_time_end": d["time"].max()}})
