import streamlit as st
from plotly.subplots import make_subplots

import app_lib as L

year, rec = L.require_year("oxygen")
tab, wk, cp = L.tables(year, "calibration_table", "winkler_check", "ctd_o2_profiles", variable="oxygen")

L.header("Shipboard CTD vs Winkler", year, rec, "oxygen", instrument=False)
r = L.pick_main(tab, rec, "o2_variant_w")

L.answer(f"**Shipboard CTD oxygen × {L.fmt(r.ctd_gain, 5)} matches the Winkler titrations** (median of Winkler / shipboard CTD over {int(r.n_winkler)} samples). "
         "This calibrated shipboard CTD is the reference for the DOFSTA gain.")
with L.card("Shipboard CTD gain (step 1)") as m:
    m("Shipboard CTD gain", L.fmt(r.ctd_gain, 5), help="corrected shipboard CTD O2 = raw shipboard CTD O2 x gain")
    m("IQR of ratios", L.fmt(r.ctd_gain_iqr))
    m("Winkler samples", f"{int(r.n_winkler)}", help="two titrations per Niskin")
st.caption(f"{L.shipboard(r.description)}. Matching: Winkler {r.winkler_depth_col} against shipboard CTD {r.ctd_depth_col}, {r.reference_filter} scans.")
L.show_flags(rec, {"winkler_other_cast", "winkler_depth_limited", "ctd_o2_startup_removed", "ctd_o2_converted", "ctd_processing", "winkler_flagged",
                   "winkler_flag_missing", "winkler_flag_bit0", "winkler_flag_bit7", "winkler_from_summary"})

w, c = wk[wk.variant_id == r.name], cp[cp.variant_id == r.name].sort_values("depth_m")
wz, niskin = L.winkler_depth(w, r), [f"Niskin {int(n)}" for n in w.niskin]
fig = make_subplots(rows=1, cols=2, column_widths=[0.62, 0.38], shared_yaxes=True, horizontal_spacing=0.04,
                    subplot_titles=("Oxygen (µmol/kg)", "Winkler / shipboard CTD ratio"))
fig.add_trace(L.line(c.o2_ctd_umolkg, c.depth_m, L.C_RAW, "Shipboard CTD SBE43 (raw)", "dash"), 1, 1)
fig.add_trace(L.line(c.o2_ctd_calibrated_umolkg, c.depth_m, L.C_REF, "Shipboard CTD SBE43 x gain", width=2.5), 1, 1)
fig.add_trace(L.marks(w.o2_winkler_umolkg, wz, L.C_BOTTLE, "Winkler", 10, "square", "black", text=niskin,
                      hovertemplate="%{text}<br>%{x:.1f} µmol/kg @ %{y:.0f}<extra></extra>"), 1, 1)
fig.add_trace(L.marks(w.ratio_winkler_over_ctd, wz, L.C_OFF, size=10, text=niskin, hovertemplate="%{text}<br>ratio %{x:.4f}<extra></extra>"), 1, 2)
fig.add_vline(x=r.ctd_gain, line_color=L.C_REF, line_dash="dash", col=2, row=1, annotation_text=f"gain {r.ctd_gain:.4f}")
fig.update_yaxes(autorange="reversed")
fig.update_yaxes(title="depth (m)", col=1, row=1)
fig.update_xaxes(title="O2 (µmol/kg)", col=1, row=1)
fig.update_xaxes(title="Winkler / shipboard CTD", col=2, row=1)
L.show(fig, "Shipboard CTD SBE43 oxygen profile before and after the gain, with Winkler samples, and the Winkler to shipboard CTD ratio at each sample depth",
       560, 40, -0.12)

st.subheader("Winkler titrations")
L.table(w.drop(columns=["variant_id", "record_id", "year"], errors="ignore"), "Winkler titrations against the shipboard CTD oxygen at the same depth",
        L.num(**{"%.4f": "ratio_winkler_over_ctd o2_winkler_umolkg o2_ctd_at_winkler_umolkg"}))
L.guide_basis("oxygen_winkler")
