import pandas as pd
import streamlit as st

import app_lib as L

year, rec = L.require_year()
tab, prof, ref, bt = L.tables(year, "calibration_table", "binned_profiles", "reference_ctd_profile", "bottle_check")

L.header("Profiler vs shipboard CTD", year, rec)
r = L.pick_main(tab, rec, "variant")
where = f", compared below {r.depth_min_m:.0f} m at equal {r.match_by}" if r.layer == "deep" else ""
L.verdict(year, "salinity", f"**Correction: add {L.fmt(-r.offset_psu, signed=True)} PSU to the profiler salinity** (offset = median(profiler − shipboard CTD) = "
          f"{L.fmt(r.offset_psu, signed=True)} PSU{where}), or scale its conductivity by {L.fmt(r.an31_slope, 6)} (AN31) and recompute salinity.",
          f"This is within the ±{L.summary()['criteria']['salinity_resolution_psu']} PSU the comparison resolves: no correction needed.")
rmse_after = lambda m, x, **k: m("RMSE after (PSU)", L.fmt(x), delta=L.fmt(x - r.rmse_before_common_bins_psu, signed=True), delta_color="inverse", **k)  # noqa: E731
with st.container(horizontal=True):
    with L.card("Before correction") as m:
        m("RMSE (PSU)", L.fmt(r.rmse_before_psu),
          help=f"On all {int(r.n_bins)} bins. The deltas compare with {L.fmt(r.rmse_before_common_bins_psu)}, the RMSE on the bins with conductivity.")
    with L.card("Flat offset") as m:
        m("Offset (PSU)", L.fmt(r.offset_psu, signed=True), help="median(profiler - shipboard CTD); corrected = raw - offset")
        m("IQR (PSU)", L.fmt(r.iqr_psu))
        rmse_after(m, r.rmse_after_offset_common_bins_psu,
                   help=f"Same bins as the slope: those with conductivity. On all {int(r.n_bins)} bins: {L.fmt(r.rmse_after_offset_psu)}.")
    with L.card("AN31 conductivity slope") as m:
        m("AN31 slope", L.fmt(r.an31_slope, 6), help="Conductivity slope, offset 0; corrected salinity = S(slope x C, T, P).")
        rmse_after(m, r.rmse_after_slope_common_bins_psu)
st.caption(f"{L.shipboard(r.description)}. Reference: {rec['rca:cruise']['cast']} {r.reference_sal_col} on {r.reference_depth_col}, {r.reference_filter} scans. "
           f"{int(r.n_profiler_samples):,} profiler samples, {int(r.n_bins)} depth bins. Profiler mean time {r.t1_mean_profiler_time_utc[:19]} UTC, "
           f"Shipboard CTD cast {r.t1_cast_time_utc[:19]} UTC ({r.mean_profiler_minus_cast_h:+.1f} h).")
L.show_flags(rec, {"temperature_match_unreliable", "upcast_unsound", "ooinet_annotation", "ooinet_empty_window", "upcasts_not_in_profile_index",
                   "ctd_downcast_only", "ctd_processing"}, L.t2_notes(rec))

rd = ref[ref.in_downcast_reference] if r.reference_filter == "downcast" else ref
bs = bt[bt.sensor == "sal00"]
L.profile_figure(
    r, prof, {"quantity": "Salinity", "residual": "Residual vs reference (PSU)", "axis": "practical salinity (PSU)", "difference": "profiler − ship CTD",
              "cast": f"Shipboard CTD {r.reference_sal_col}", "bottles": "Autosal", "hover": "%{x:.4f} PSU @ %{y:.1f} m",
              "note": "The correction uses only the water below {:.0f} m, where the profiler is compared with the shipboard CTD at the same temperature.",
              "alt": "Salinity against depth for the shipboard CTD, Autosal bottles, raw upcasts and the raw, offset-corrected and slope-corrected "
                     "profiler profile, with the residual against the shipboard CTD alongside"},
    (("raw", "profiler raw", L.C_RAW, "dash"), ("offset_corrected", "offset-corrected", L.C_OFF, None), ("slope_corrected", "slope-corrected", L.C_SLOPE, "dot")),
    pd.DataFrame({"z": rd[r.reference_depth_col], "x": rd[r.reference_sal_col], "t": rd.t190C if r.reference_sal_col == "sal11" else rd.t090C}),
    pd.DataFrame({"z": bs.DepSM, "x": bs.bottle_salinity, "text": [f"Niskin {n} ({s})" for n, s in zip(bs.niskin, bs.sample_id)]}),
    rec["rca:parameters"]["global"]["temperature_match"]["salinity"]["reference_margin_m"])

pix = rec.get("rca:profileIndex")
tabs = st.tabs(["Upcast by upcast", "All variants"] + (["Profile index"] if pix else []))
with tabs[0]:
    L.per_upcast_tab(tab, r, "offset_psu", "iqr_psu", "offset", "+.4f", "offset (PSU)", "differences", " PSU")
with tabs[1]:
    cols = ["variant_id", "role", "match_by", "offset_psu", "iqr_psu", "upcast_sd", "rmse_before_psu", "rmse_after_offset_psu", "an31_slope",
            "rmse_after_slope_common_bins_psu", "n_profiler_samples", "n_bins_outside_reference", "t1_mean_profiler_time_utc"]
    L.table(tab[cols], "Offset, IQR, RMSE and AN31 slope for every variant",
            L.num(**{"%.4f": " ".join(c for c in cols if c.endswith("_psu")), "%.6f": "an31_slope"}))
    st.caption("n_bins_outside_reference: bins the shipboard CTD profile does not reach; left out unless the variant reproduces the notebook "
               "(reference_extrapolated).")
if pix:
    with tabs[2]:
        cc = pix["crosscheck_with_own_upcasts"] or {}
        st.write(f"The OOI profile index (OOI-CabledArray/profileIndices) lists {pix['n_profiles_in_data']} profiles inside this profiler file. "
                 f"{cc.get('n_matched', 0)} of the {cc.get('n_upcasts_found', 0)} upcasts found here from the depth record start and end within "
                 f"{cc.get('tolerance_min', 0):g} min of an index profile; variants named `index_*` use the index's upcast windows directly.")
        if cc.get("upcasts"):
            L.table(pd.DataFrame(cc["upcasts"]), "Each upcast found in the profiler data and its matching index profile")
L.guide_basis("profiler")
