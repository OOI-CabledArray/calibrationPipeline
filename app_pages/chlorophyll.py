"""profiler chlorophyll against cruise bottles."""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

import app_lib as L

(_, mat, bot, prof), rec, run, w, site = L.window_outputs("chlorophyll", "chlorophyll", ("windows", "matchups", "bottles", "sensor_profiles"), "chlorophyll_record.json",
                                                          "`python scripts/fetch_flort.py`, then `python scripts/run_chlorophyll.py`")
par = rec["rca:parameters"]["chlorophyll"]


def all_cruises():
    g = site[site.status.eq("compared") & site.gain.notna()]
    if g.empty:
        st.caption("No window at this site has bottles matched to night sensor samples above the ratio threshold.")
        return
    fig = go.Figure()
    fig.add_hline(y=1, line_color="#777777", line_dash="dot")
    fig.add_hline(y=0.5, line_color="#2E7D32", line_dash="dash", annotation_text="0.5: factor-of-two overestimate", annotation_position="top left")
    L.by_relation(fig, g, "gain", dict(array=lambda h: h.gain_q75 - h.gain, arrayminus=lambda h: h.gain - h.gain_q25), lambda h: L.C_SLOPE,
                  ["casts", "deployment", "n_bottles_gain", "sensor_dark_ug_l"],
                  "%{customdata[0]}<br>deployment %{customdata[1]}<br>gain %{y:.2f} from %{customdata[2]} bottles"
                  "<br>in situ dark %{customdata[3]:.3f} µg/L<extra></extra>",
                  "Gain between extracted and sensor chlorophyll for every cruise at this site against the cast time", title="gain, bottle ÷ sensor", rangemode="tozero")
    st.caption(f"Median gain at this site {g.gain.median():.2f} over {len(g)} windows (range {g.gain.min():.2f} to {g.gain.max():.2f}). Error bars: "
               "interquartile range of the bottle ÷ sensor ratios. The dashed line marks the factor-of-two overestimate that Roesler et al. (2017) "
               "found on average for factory-calibrated WET Labs ECO fluorometers.")


L.window_header("Fluorometer vs extracted chlorophyll", "chlorophyll", "chlorophyll cast falls inside a fluorometer", "chlorophyll", rec, run, w, site, all_cruises)
r = L.pick_window(w.reset_index(drop=True), "chl_window")
if pd.isna(r.get("gain")):
    st.warning(f"No bottle pair has both the bottle and the night sensor above {par['min_chl_ratio_ug_l']} µg/L in this window, so there is no gain.",
               icon=":material/warning:")
else:
    L.answer(f"**Gain {r.gain:.2f}: multiply the fluorometer chlorophyll by {r.gain:.2f}** (median of bottle ÷ dark-corrected sensor over {int(r.n_bottles_gain)} bottles). "
             f"The factory calibration reads {'high' if r.gain < 1 else 'low'}. The gain is reported, not applied: it varies with species, light history and nutrient state.")
with st.container(horizontal=True):
    with L.card("Gain") as m:
        m("Gain", L.fmt(r.get("gain"), 2), help="median of bottle ÷ (night sensor median − in situ dark) over usable bottles where both exceed the threshold")
        m("Bottles in gain", f"{int(r.get('n_bottles_gain', 0) or 0)}")
        m("Bottles matched", f"{int(r.get('n_bottles_matched', 0) or 0)} of {int(r.n_bottles)}")
        m("RMSE before (µg/L)", L.fmt(r.get("rmse_before_ug_l"), 3))
        m("RMSE after (µg/L)", L.fmt(r.get("rmse_after_ug_l"), 3))
    with L.card("Sensor") as m:
        m("Samples", f"{int(r.n_samples)}")
        m("Night samples", f"{int(r.n_night_samples)}", help=f"sun below {par['night_sun_elevation_deg']}° and not excluded by an annotation")
        m("In situ dark (µg/L)", L.fmt(r.get("sensor_dark_ug_l"), 3),
          help=f"median of the per-profile minima below {par['deep_dark_min_depth_m']} m over the first {par['dark_first_profiles']} profiles "
               f"of the window ({int(r.get('n_dark_profiles', 0) or 0)} available); subtracted from every sensor value (guide §5.5.4)")
        m("r²", L.fmt(r.get("r2"), 2), help="bottle against sensor, all matched usable bottles")
if r.get("pressure_range_dbar", 99) < 20:
    st.warning("The profiler hardly moved in this window, so the sensor saw only one depth.", icon=":material/warning:")
st.caption(f"OOI chlorophyll from {L.window_source(r)}, against the extracted chlorophyll of {r.casts.replace(':' + r.relation, '')}.")
L.window_annotations(r)

p = prof[(prof.window_id == r.window_id) & ~prof.annotation_excluded.astype(bool)]
mm = mat[mat.window_id == r.window_id]
bw = bot[bot.bottle_id.isin(mm.bottle_id)].merge(mm[["bottle_id", "sensor_median_ug_l", "sensor_dark_corrected_ug_l", "sensor_q25_ug_l",
                                                       "sensor_q75_ug_l", "sensor_day_median_ug_l", "n_samples", "ratio"]], on="bottle_id", how="left")
fig = make_subplots(rows=1, cols=2, column_widths=[0.6, 0.4], horizontal_spacing=0.08, subplot_titles=("Chlorophyll against depth", "Bottle against sensor"))
hover = "%{text}<br>%{x:.3f} µg/L @ %{y:.0f} m<extra></extra>"
for night, name, col in ((False, "sensor, day (not used: quenching)", "#C9B27C"), (True, "sensor, night", L.C_RAW)):
    q = p[p.night.astype(bool) == night]
    fig.add_trace(L.marks(q.chl_sensor_ug_l, q.depth_bin_m, col, name, 4, opacity=0.5, text=q.hour, hovertemplate=hover), 1, 1)
u, nu = bw[bw.usable.astype(bool)], bw[~bw.usable.astype(bool)]
fig.add_trace(L.marks(u.chl_ug_l, u.depth_m, L.C_BOTTLE, "bottle, extracted", 10, "square", "black", text=u.bottle_id + " · " + u.flag_text, hovertemplate=hover), 1, 1)
if len(nu):
    fig.add_trace(L.marks(nu.chl_ug_l, nu.depth_m, "#999999", "bottle not used (flag)", 11, "x", text=nu.bottle_id + " · " + nu.flag_text,
                          hovertemplate="%{text}<extra></extra>"), 1, 1)
if pd.notna(r.get("sensor_dark_ug_l")):
    fig.add_vline(x=r.sensor_dark_ug_l, line_color=L.C_RAW, line_dash="dash", annotation_text=f"in situ dark {r.sensor_dark_ug_l:.3f}",
                  annotation_position="bottom right", row=1, col=1)
k = u[u.sensor_dark_corrected_ug_l.notna()]
fig.add_trace(L.marks(k.sensor_dark_corrected_ug_l, k.chl_ug_l, L.C_BOTTLE, symbol="square", text=k.bottle_id, customdata=np.stack([k.depth_m, k.n_samples], axis=-1),
                      error_x=dict(type="data", symmetric=False, array=k.sensor_q75_ug_l - k.sensor_median_ug_l,
                                   arrayminus=k.sensor_median_ug_l - k.sensor_q25_ug_l, color="rgba(80,80,80,0.5)", thickness=1.2, width=3),
                      hovertemplate="%{text} @ %{customdata[0]:.0f} m<br>sensor %{x:.3f}, bottle %{y:.3f} µg/L (%{customdata[1]} samples)<extra></extra>"), 1, 2)
top = float(np.nanmax([k.sensor_dark_corrected_ug_l.max(), k.chl_ug_l.max(), 0.1])) * 1.1 if len(k) else 1.0
fig.add_trace(L.line([0, top], [0, top], "#777777", "1:1", "dot"), 1, 2)
if pd.notna(r.get("gain")):
    fig.add_trace(L.line([0, top], [0, top * r.gain], L.C_OFF, f"gain {r.gain:.2f}"), 1, 2)
zmax = np.nanmax([p.depth_bin_m.max() if len(p) else 0, bw.depth_m.max() if len(bw) else 0]) + 10
fig.update_yaxes(range=[zmax, 0], title="depth (m)", row=1, col=1)
fig.update_xaxes(title="chlorophyll (µg/L)", row=1, col=1)
fig.update_xaxes(title="sensor, night median − dark (µg/L)", range=[0, top], row=1, col=2)
fig.update_yaxes(title="bottle, extracted (µg/L)", range=[0, top], row=1, col=2)
L.show(fig, "Sensor chlorophyll by day and night and bottle chlorophyll against depth, and bottle against sensor with the 1:1 line and the gain", 620, 40, -0.14)
st.caption(f"Sensor points (left) are medians per hour and 1 m depth bin, before the in situ dark is subtracted; the right panel is after. Bottles are matched to night samples within ±{par['depth_tol_m']} m of their depth "
           f"(sun below {par['night_sun_elevation_deg']}°); error bars in the right panel are the interquartile range of those samples.")

cruises, matchups, comparisons = st.tabs(["All cruises", "Bottle matchups", "All comparisons"])
with cruises:
    all_cruises()
with matchups:
    L.table(bw[["bottle_id", "depth_m", "chl_ug_l", "phaeo_ug_l", "n_replicates", "n_samples", "sensor_median_ug_l", "sensor_dark_corrected_ug_l",
                "sensor_day_median_ug_l", "ratio", "usable", "flag_text", "distance_km"]],
            "Each bottle with its extracted chlorophyll, the matched night sensor samples and the ratio",
            L.num(**{"%.3f": "chl_ug_l phaeo_ug_l sensor_median_ug_l sensor_dark_corrected_ug_l sensor_day_median_ug_l ratio", "%.1f": "depth_m", "%.2f": "distance_km"}))
with comparisons:
    L.table(site.sort_values(["t", "ref_des"])[["casts", "ref_des", "deployment", "begin", "end", "status", "n_bottles", "n_bottles_gain", "gain",
                                                "gain_q25", "gain_q75", "sensor_dark_ug_l", "n_dark_profiles", "sensor_deep_median_ug_l",
                                                "rmse_before_ug_l", "rmse_after_ug_l", "r2"]],
            "Every request window at this site, compared or not, with its gain",
            L.num(**{"%.3f": "gain gain_q25 gain_q75 sensor_dark_ug_l sensor_deep_median_ug_l rmse_before_ug_l rmse_after_ug_l r2"}))
L.window_footer(rec, "chlorophyll")
