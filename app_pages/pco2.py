"""sami pco2 against cruise bottle pco2."""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

import app_lib as L

(_, mat, bot, smp), rec, run, w, site = L.window_outputs("pCO2", "carbon/pco2", ("windows", "matchups", "bottles", "sensor_samples"), "pco2_record.json",
                                                         "`python scripts/fetch_pco2.py`, then `python scripts/run_pco2.py`")
par = rec["rca:parameters"]["pco2"]
acc = par["accuracy_uatm"]


def all_cruises():
    g = site[site.status.eq("compared") & site.match_by.eq(par["primary_match"]) & (site.n_bottles_matched > 0)]
    if g.empty:
        st.caption("No window at this site has bottles matched to stationary sensor samples.")
        return
    fig = go.Figure()
    fig.add_hrect(y0=-acc, y1=acc, fillcolor="#2E7D32", opacity=0.10, line_width=0)
    fig.add_hline(y=0, line_color="#777777", line_dash="dot")
    L.by_relation(fig, g, "offset_uatm", dict(array=lambda h: h.envelope_uatm),
                  lambda h: np.where(h.correction_warranted.fillna(False).astype(bool), L.C_OFF, L.C_SLOPE), ["casts", "ref_des", "n_bottles_matched", "envelope_uatm"],
                  "%{customdata[0]}<br>%{customdata[1]}<br>offset %{y:+.1f} µatm, envelope ±%{customdata[3]:.1f}<br>%{customdata[2]} bottles<extra></extra>",
                  "Offset between bottle and sensor pCO2 for every cruise at this site against the cast time, with the envelope as error bars",
                  title="offset, bottle − sensor (µatm)")
    st.caption(f"Matched by {par['primary_match']}. Error bars: the envelope, the sensor accuracy (±{acc} µatm, guide §4.1) plus the median standard "
               "deviation of the matched sensor samples. Red: offset outside the envelope, so a correction is warranted (guide §4.5.3); blue: inside "
               "it. Green band: the accuracy alone. The lab publishes no bottle uncertainty, so it is not in the envelope.")


L.window_header("pCO2 sensors vs bottles", "pCO2", "cast falls inside a pCO2 sensor", "pco2", rec, run, w, site, all_cruises)
r = L.pick_window(w.reset_index(drop=True), "pco2_window", extra="match_by")
by, off = r.match_by, r.offset_uatm
if pd.isna(off):
    st.warning("No bottle matched a stationary sensor sample in this window, so there is no offset.", icon=":material/warning:")
else:
    warr = pd.notna(r.correction_warranted) and bool(r.correction_warranted)
    L.answer(f"**{'Correction warranted' if warr else 'No correction'}: offset {off:+.1f} µatm** (median of bottle − sensor). "
             f"This is {'outside' if warr else 'inside'} the ±{r.envelope_uatm:.1f} µatm envelope (accuracy plus sensor variability).", not warr)
with st.container(horizontal=True):
    with L.card("Offset") as m:
        m("Offset (µatm)", L.fmt(off, 1, signed=True), help="median of (bottle pCO2 at the sensor temperature − sensor median) over the matched bottles")
        m("Envelope (µatm)", L.fmt(r.envelope_uatm, 1), help="sensor accuracy + median standard deviation of the matched sensor samples")
        m("RMSE before (µatm)", L.fmt(r.get("rmse_before_uatm"), 1))
        m("RMSE after (µatm)", L.fmt(r.get("rmse_after_uatm"), 1))
        m("Bottles matched", f"{int(r.n_bottles_matched)}")
    with L.card("Sensor samples") as m:
        m("In window", f"{int(r.n_samples)}")
        m("Stationary", f"{int(r.n_stationary)}", help=f"moved at most {par['max_motion_dbar']} dbar in the {par['response_time_min']} min before the sample")
        m("Excluded by annotation", f"{int(r.n_annotation_excluded)}")
st.caption(f"OOI L1 pCO2 from {L.window_source(r)}, against the bottle pCO2 of {r.casts.replace(':' + r.relation, '')}, matched by {by}.")
L.window_annotations(r)

s = smp[smp.window_id == r.window_id]
mm = mat[(mat.window_id == r.window_id) & (mat.match_by == by)].merge(bot[["bottle_id", "pco2_uatm", "temperature_c", "cast"]], on="bottle_id", how="left")
good = mm[mm.usable & mm.diff_uatm.notna()]
bw = bot[bot.bottle_id.isin(mm.bottle_id)]
bad = bw[~bw.usable.astype(bool)]
still, exc = s.stationary.fillna(False).astype(bool), s.annotation_excluded.astype(bool)
ok, mov, exc = s[still & ~exc], s[~still & ~exc], s[exc]
hover = "%{text}<br>%{x:.0f} µatm @ %{y:.0f} m<extra></extra>"
fig = make_subplots(rows=1, cols=2, column_widths=[0.65, 0.35], horizontal_spacing=0.06, shared_yaxes=True,
                    subplot_titles=("pCO2 against depth", "Bottle − sensor"))
fig.add_trace(L.marks(mov.pco2_sensor_uatm, mov.depth_m, "#BBBBBB", "sensor, moving (not used)", 6, "x-thin", "#BBBBBB"), 1, 1)
fig.add_trace(L.marks(ok.pco2_sensor_uatm, ok.depth_m, L.C_RAW, "sensor, stationary", 7, opacity=0.75, text=ok.time, hovertemplate=hover), 1, 1)
if len(exc):
    fig.add_trace(L.marks(exc.pco2_sensor_uatm, exc.depth_m, "#999999", "sensor, excluded by annotation", 7, "x"), 1, 1)
fig.add_trace(L.marks(bw.pco2_uatm, bw.depth_m, "white", "bottle, at its in situ temperature", 9, "square", L.C_BOTTLE, text=bw.bottle_id + " · " + bw.flag_text,
                      hovertemplate=hover), 1, 1)
fig.add_trace(L.marks(good.bottle_pco2_at_sensor_t_uatm, good.depth_m, L.C_BOTTLE, "bottle, at the sensor temperature (compared)", 9, "square", "black",
                      text=good.bottle_id, hovertemplate=hover), 1, 1)
if len(bad):
    fig.add_trace(L.marks(bad.pco2_uatm, bad.depth_m, "#999999", "bottle not used (flag or comment)", 11, "x", text=bad.bottle_id + " · " + bad.flag_text,
                          hovertemplate="%{text}<extra></extra>"), 1, 1)
fig.add_trace(L.marks(good.diff_uatm, good.depth_m, L.C_BOTTLE, symbol="square", text=good.bottle_id, customdata=good.n_samples,
                      error_x=dict(type="data", array=good.sensor_std_uatm.fillna(0), color="rgba(80,80,80,0.5)", thickness=1.2, width=3),
                      hovertemplate="%{text}<br>%{x:+.1f} µatm @ %{y:.0f} m (%{customdata} samples)<extra></extra>"), 1, 2)
L.difference_panel(fig, acc, off, 2)
fig.update_yaxes(range=[np.nanmax([s.depth_m.max(), bw.depth_m.max()]) + 10, 0], title="depth (m)", row=1, col=1)
fig.update_xaxes(title="pCO2 (µatm)", row=1, col=1)
fig.update_xaxes(title="µatm", row=1, col=2)
L.show(fig, "Sensor pCO2 samples and bottle pCO2 against depth, and bottle minus sensor against depth with the accuracy band", 620, 40, -0.14)
st.caption(f"Bottles matched by {by}: stationary samples within ±{par['depth_tol_m'] if by == 'depth' else par['temperature_tol_c']} "
           f"{'m' if by == 'depth' else '°C'}. The bottle pCO2 is recomputed at the SAMI thermistor temperature with PyCO2SYS from DIC + pCO2 "
           f"(guide §4.5.3 constants). Error bars in the right panel: standard deviation of the matched sensor samples; green band: sensor accuracy (±{acc} µatm).")

cruises, matchups, comparisons = st.tabs(["All cruises", "Bottle matchups", "All comparisons"])
with cruises:
    all_cruises()
with matchups:
    L.table(mm[["bottle_id", "depth_m", "temperature_c", "pco2_uatm", "sensor_temperature_c", "bottle_pco2_at_sensor_t_uatm", "n_samples",
                "sensor_median_uatm", "sensor_std_uatm", "diff_uatm", "hours_from_cast_min", "hours_from_cast_max", "usable", "flag_text"]],
            "Each bottle with its pCO2, the matched sensor samples and the difference",
            L.num(**{"%.1f": "depth_m pco2_uatm bottle_pco2_at_sensor_t_uatm sensor_median_uatm sensor_std_uatm diff_uatm hours_from_cast_min hours_from_cast_max"}))
with comparisons:
    L.table(site.sort_values(["t", "ref_des"])[["casts", "ref_des", "deployment", "begin", "end", "match_by", "status", "n_bottles_matched", "offset_uatm",
                                                "envelope_uatm", "correction_warranted", "rmse_before_uatm", "rmse_after_uatm"]],
            "Every request window at this site, compared or not, with its offset", L.num(**{"%.1f": "offset_uatm envelope_uatm rmse_before_uatm rmse_after_uatm"}))
L.window_footer(rec, "pco2")
