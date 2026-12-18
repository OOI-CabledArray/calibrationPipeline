import pandas as pd
import streamlit as st

import app_lib as L

year, rec = L.require_year("oxygen")
tab, prof, wk, cp = L.tables(year, "calibration_table", "binned_profiles", "winkler_check", "ctd_o2_profiles", variable="oxygen")

L.header("DOFSTA vs calibrated shipboard CTD", year, rec, "oxygen")
r = L.pick_main(tab, rec, "o2_variant_d")
where = f", below {r.depth_min_m:.0f} m at equal {r.match_by}" if r.layer == "deep" else ""
L.verdict(year, "oxygen", f"**Correction: multiply the DOFSTA oxygen by {L.fmt(r.dofsta_gain, 5)}** (median of Winkler-calibrated shipboard CTD / DOFSTA over "
          f"{int(r.n_bins)} depth bins{where}). The gain already includes the shipboard CTD gain, so do not multiply by that again.",
          f"This is within {L.summary()['criteria']['oxygen_resolution_gain']:.0%} of 1, the SBE43's own accuracy: no correction needed.")
with st.container(horizontal=True):
    with L.card("DOFSTA gain") as m:
        m("DOFSTA gain", L.fmt(r.dofsta_gain, 5),
          help="median(Winkler-calibrated shipboard CTD / DOFSTA) over depth bins; corrected = raw x gain. It already includes the shipboard CTD gain.")
        m("IQR of ratios", L.fmt(r.dofsta_gain_iqr))
        m("RMSE before (µmol/kg)", L.fmt(r.rmse_before_umolkg, 2))
        m("RMSE after (µmol/kg)", L.fmt(r.rmse_after_umolkg, 2), delta=L.fmt(r.rmse_after_umolkg - r.rmse_before_umolkg, 2, signed=True),
          delta_color="inverse")
    with L.card("Cross-checks") as m:
        m("Shipboard CTD gain (step 1)", L.fmt(r.ctd_gain, 5), help="median(Winkler / shipboard CTD): the gain of the shipboard CTD's SBE43")
        m("Direct vs Winkler", L.fmt(r.dofsta_vs_winkler_direct_gain, 5),
          help="median(Winkler / DOFSTA at the Winkler depths), skipping the shipboard CTD: a cross-check on the two-step gain")
st.caption(f"{L.shipboard(r.description)}. {int(r.n_dofsta_samples):,} DOFSTA samples, {int(r.n_bins)} depth bins{', 5-bin smoothed' if r.smoothed else ', unsmoothed'}. "
           f"DOFSTA mean time {r.t1_mean_profiler_time_utc[:19]} UTC, shipboard CTD cast {r.t1_cast_time_utc[:19]} UTC ({r.mean_profiler_minus_cast_h:+.1f} h).")
L.show_flags(rec, {"temperature_match_unreliable", "ctd_o2_startup_removed", "winkler_other_cast", "ooinet_annotation", "ctd_o2_converted"}, L.t2_notes(rec))

c, b = cp[cp.variant_id == r.name].sort_values("depth_m"), wk[wk.variant_id == r.name]
L.profile_figure(
    r, prof, {"quantity": "Oxygen", "residual": "Residual (µmol/kg)", "axis": "O2 (µmol/kg)", "difference": "DOFSTA − ship CTD",
              "cast": "Shipboard CTD x gain", "bottles": "Winkler", "hover": "%{x:.1f} @ %{y:.1f} m",
              "note": "The gain uses only the water below {:.0f} m, where DOFSTA is compared with the shipboard CTD at the same temperature.",
              "alt": "Oxygen against depth for the Winkler-calibrated shipboard CTD, Winkler samples, raw DOFSTA upcasts and the raw and gain-corrected DOFSTA "
                     "profile, with the residual against the calibrated shipboard CTD alongside"},
    (("raw", "DOFSTA raw", L.C_RAW, "dash"), ("corrected", "DOFSTA x gain", L.C_OFF, None)),
    pd.DataFrame({"z": c.depth_m, "x": c.o2_ctd_calibrated_umolkg, "t": c.temperature_c}),
    pd.DataFrame({"z": L.winkler_depth(b, r), "x": b.o2_winkler_umolkg, "text": [f"Niskin {int(n)}" for n in b.niskin]}),
    rec["rca:parameters"]["global"]["temperature_match"]["oxygen"]["reference_margin_m"])

per_upcast, variants = st.tabs(["Upcast by upcast", "All variants"])
with per_upcast:
    L.per_upcast_tab(tab, r, "dofsta_gain", "dofsta_gain_iqr", "gain", ".4f", "DOFSTA gain", "ratios")
with variants:
    cols = ["variant_id", "role", "match_by", "upcast_sd", "ctd_gain", "dofsta_gain", "dofsta_gain_iqr", "rmse_before_umolkg", "rmse_after_umolkg",
            "dofsta_vs_winkler_direct_gain", "n_dofsta_samples", "n_winkler", "t1_mean_profiler_time_utc"]
    L.table(tab[cols], "Gains and RMSE for every oxygen variant", L.num(**{"%.4f": " ".join(c for c in cols if "gain" in c or "rmse" in c)}))
L.guide_basis("oxygen_dofsta")
