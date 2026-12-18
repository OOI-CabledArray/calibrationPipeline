"""viewer helpers; reads outputs, no calibration."""
from __future__ import annotations

import json
import re
import tomllib
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from rca_sal.deployments import summarize
from rca_sal.pipeline import load_config

OUT = Path(__file__).resolve().parent / "outputs"
CONFIG = Path(__file__).resolve().parent / "config" / "cruises.toml"
C_REF, C_RAW, C_OFF, C_SLOPE, C_BOTTLE, C_UP = "#000000", "#8A5A00", "#C1272D", "#0050B3", "#00796B", "rgba(80,80,80,0.55)"
LEVEL_COLOR = {1: "green", 2: "blue", 3: "orange", 4: "red", None: "gray"}

# fixed white chart background
LAYOUT = dict(template="plotly_white", paper_bgcolor="white", plot_bgcolor="white", font=dict(color="#111111", size=13))
AXIS = dict(gridcolor="#D0D0D0", linecolor="#111111", zerolinecolor="#777777",
            tickfont=dict(color="#111111"), title_font=dict(color="#111111"))


def style(fig, height: int, top: int = 10, legend_y: float | None = None, **kw):
    """fixed chart look and legend."""
    fig.update_layout(**LAYOUT, height=height, **{"margin": dict(l=10, r=10, t=top, b=10), **({} if legend_y is None else {"legend": dict(orientation="h", y=legend_y)}), **kw})
    fig.update_xaxes(**AXIS)
    fig.update_yaxes(**AXIS)
    fig.update_annotations(font=dict(color="#111111"))
    return fig


def show(fig, alt: str, height: int, top: int = 10, legend_y: float | None = None, **kw):
    st.plotly_chart(style(fig, height, top, legend_y, **kw), theme=None, alt=alt)


def line(x, y, color: str, name: str | None = None, dash: str | None = None, width: float = 2, **kw):
    return go.Scatter(x=x, y=y, mode="lines", line=dict(color=color, dash=dash, width=width), name=name, **kw)


def marks(x, y, color: str, name: str | None = None, size: int = 9, symbol: str | None = None, edge: str | None = None, opacity=None, **kw):
    """outlined markers; unnamed ones skip legend."""
    return go.Scatter(x=x, y=y, mode="markers", name=name, **{"showlegend": None if name else False, **kw},
                      marker=dict(size=size, color=color, symbol=symbol, opacity=opacity, line=dict(width=1, color=edge) if edge else None))


def num(**formats: str) -> dict:
    """column formats of a table."""
    return {c: st.column_config.NumberColumn(format=f) for f, cols in formats.items() for c in cols.split()}


def table(df, alt: str, config: dict | None = None):
    st.dataframe(df, hide_index=True, alt=alt, column_config=config)


def _mtime(p: Path) -> float:
    return p.stat().st_mtime if p.exists() else 0.0


# file mtime keys the cache
@st.cache_data(show_spinner=False, max_entries=128)
def _load(path: str, mtime: float):
    p = Path(path)
    return tomllib.loads(p.read_text(encoding="utf8")) if p.suffix == ".toml" else json.loads(p.read_text(encoding="utf8")) if p.suffix == ".json" else pd.read_csv(p)


def load(p: Path):
    """json, toml or csv, else none."""
    return _load(str(p), _mtime(p)) if p.is_file() else None


def _signature(*patterns: str) -> tuple:
    """cache token for config and outputs."""
    return tuple((str(f), f.stat().st_mtime) for f in [CONFIG, *(f for p in patterns for f in sorted(OUT.glob(p)))])


# shipboard() rewords ctd only when shown
_BARE_CTD = re.compile(r"(?<![\w/])(?:(?:[Ss]hip(?:board)?(?:'s)?|[Rr]eference) )?CTD\b(?![-\w]| Data| File)")


def shipboard(text: str) -> str:
    """stored text, ctd worded as shipboard."""
    return _BARE_CTD.sub(lambda m: "Shipboard CTD" if m.start() == 0 else "shipboard CTD", str(text))


UPLOAD_SUFFIX = " (uploaded)"
RUN_KEY = re.compile(r"^\d{4}(-[A-Z0-9]+)?$")      # run key with optional site suffix
REFDES = {"salinity": "profiler_reference_designator", "oxygen": "oxygen_reference_designator", "nitrate": "nitrate_reference_designator"}


def uploaded_runs() -> dict:
    """uploaded run labels to output roots."""
    return st.session_state.setdefault("uploaded_runs", {})


def folder(year, variable: str = "salinity") -> Path:
    """output folder of a run."""
    root = Path(uploaded_runs()[year]) if year in uploaded_runs() else OUT
    return root / str(year).removesuffix(UPLOAD_SUFFIX) / ("" if variable == "salinity" else variable)


@st.cache_data(show_spinner=False)
def _config(mtime: float) -> dict:
    return load_config(CONFIG)


def site_of(run) -> tuple[str, str, dict] | None:
    """year, site code and site table."""
    if run in uploaded_runs() or not RUN_KEY.match(str(run)):
        return None
    cfg = _config(_mtime(CONFIG))
    year, _, site = str(run).partition("-")
    site = site or cfg["sites"]["default"]
    table = cfg["sites"].get(site)
    return None if table is None else (year, site, table)


def run_site(run) -> str:
    """display label of a run."""
    s = site_of(run)
    return str(run) if s is None else f"{s[0]} · {s[2]['short_name']}"


def years_on_disk() -> list[str]:
    """repository runs, newest first."""
    names = [d.name for d in OUT.iterdir() if d.is_dir() and RUN_KEY.match(d.name)] if OUT.is_dir() else []
    return sorted(names, key=lambda n: (-int(n[:4]), n)) + list(uploaded_runs())


def get(year, name: str, variable: str = "salinity"):
    return load(folder(year, variable) / name)


def tables(year, *names: str, variable: str = "salinity") -> list[pd.DataFrame]:
    """output tables of the run."""
    out = [get(year, f"{n}.csv", variable) for n in names]
    if any(t is None for t in out):
        st.error(f"Missing output file(s): {', '.join(n for n, t in zip(names, out) if t is None)}.", icon=":material/error:")
        st.stop()
    return out


def require_year(variable: str = "salinity") -> tuple[str, dict]:
    """selected year and its record."""
    year = st.session_state.get("year")
    if year is None:
        st.error("outputs/ has no run folders. Run `python scripts/run_year.py --year 2025` first, or upload files on the Run your files page.", icon=":material/error:")
        st.stop()
    miss = get(year, "missing.json", variable)
    if miss:
        st.warning(f"**{run_site(year)}: no {variable} result.** These input files do not exist for this run.", icon=":material/block:")
        table(pd.DataFrame(miss["missing"]), f"Input files missing for {year}")
        st.caption(f"checked {miss['checked_utc']}")
        st.stop()
    rec = get(year, "calibration_record.json", variable)
    if rec is None:
        if why := (deployment(year, variable) or {}).get("reason"):
            st.warning(f"**{run_site(year)}: no {variable} result.** {why[0].upper()}{why[1:]}.", icon=":material/block:")
            st.stop()
        y, _, site = str(year).removesuffix(UPLOAD_SUFFIX).partition("-")
        cmd = f"python scripts/run_year.py --year {y}" + (f" --site {site}" if site else "") + ("" if variable == "salinity" else f" --variable {variable}")
        fix = "Upload its files on the Run your files page." if year in uploaded_runs() else f"Run `{cmd}`."
        st.error(f"{run_site(year)}: no {variable} calibration record. {fix}", icon=":material/error:")
        st.stop()
    return year, rec


def fmt(x, nd=4, signed=False):
    return "missing" if x is None or (isinstance(x, float) and not np.isfinite(x)) else (f"{x:+.{nd}f}" if signed else f"{x:.{nd}f}")


# --- shipboard ctd oxygen vs winkler ---

@st.cache_data(show_spinner="Reading the Winkler comparisons", max_entries=4)
def _winkler_bottles(sig: tuple) -> pd.DataFrame:
    cfg = _config(_mtime(CONFIG))
    bad = cfg["parameters"]["oxygen"]["winkler_bad_flags"]
    frames = []
    for path in sorted(OUT.glob("*/oxygen/winkler_check.csv")):
        run = path.parent.parent.name
        rec, d = load(path.parent / "calibration_record.json"), load(path)
        d = d[(d["variant_id"] == rec["rca:primaryVariant"]) & ~d["bottle_flag"].isin(bad)]
        d = d.groupby("niskin", as_index=False).agg(depth_m=("winkler_depth_m", "mean"), winkler=("o2_winkler_umolkg", "mean"),
                                                    ctd=("o2_ctd_at_winkler_umolkg", "mean")).dropna(subset=["winkler", "ctd"])
        year, _, code = run.partition("-")
        frames.append(d.assign(run=run, year=int(year), site=cfg["sites"][code or cfg["sites"]["default"]]["short_name"],
                               **{k: rec["rca:cruise"][k] for k in ("cruise", "ship_cruise_id", "cast")}))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def winkler_bottles() -> pd.DataFrame:
    """niskin rows of every oxygen run."""
    return _winkler_bottles(_signature("*/oxygen/calibration_record.json", "*/oxygen/winkler_check.csv"))


# --- deployment status ------------------------------------------------------------------------------------------------------------------

@st.cache_data(show_spinner="Building the deployment summary", max_entries=4)
def _summary(sig: tuple) -> dict:
    return summarize(load_config(CONFIG), OUT)


def summary() -> dict:
    """deployment summary of repository runs."""
    return _summary(_signature(*(f"{d}/{f}.json" for f in ("calibration_record", "missing") for d in ("*", "*/*"))))


def status_text(s: dict) -> str:
    return s["label"] if s["level"] is None else f"{s['level']} · {s['label']}"


def badge(s: dict) -> str:
    return f":{LEVEL_COLOR[s['level']]}-badge[{status_text(s)}]"


def deployment(run, variable: str) -> dict | None:
    """summary entry of a run's variable."""
    s = site_of(run)
    if s is None:
        return None
    return next((d for g in summary()["instruments"] if g["variable"] == variable and g["site"] == s[1]
                 for d in g["deployments"] if d["run"] == str(run)), None)


# --- page layout ------------------------------------------------------------------------------------------------------------------------

def header(title: str | None, run, rec: dict, variable: str = "salinity", instrument: bool = True):
    """page title and context line."""
    if title:
        st.title(title)
    cr = rec["rca:cruise"]
    parts = [f"**{run_site(run)}**"]
    s = site_of(run)
    refdes = rec.get("rca:ooinet", {}).get("reference_designator") or (s[2].get(REFDES[variable]) if s else None)
    if instrument and refdes:
        parts.append(f"`{refdes}`")
    parts.append(f"{cr['cruise']} {cr['ship_cruise_id']} {cr['cast']}")
    d = deployment(run, variable)
    why = None
    if d:
        parts.append(f"{variable} status {badge(d['status'])}")
        why = "\n".join(f"- {shipboard(x)}" for x in d["status"].get("set_by", []) + d["status"].get("other_issues", [])) or None
    st.markdown(" · ".join(parts), help=why)


def answer(text: str, ok: bool = False):
    """page result in one sentence."""
    (st.success if ok else st.info)(text, icon=":material/check_circle:" if ok else ":material/tune:")


@contextmanager
def card(title: str):
    """bordered metric group with title."""
    with st.container(border=True, width="content"):
        st.markdown(f"**{title}**")
        with st.container(horizontal=True, gap="medium"):
            yield lambda *a, **k: st.metric(*a, width="content", **k)


def pick_variant(label: str, options: list, primary: str, key: str, fmt=str) -> str:
    """variant selectbox, record primary default."""
    return st.selectbox(label, options, index=options.index(primary) if primary in options else 0, key=f"{key}:{st.session_state.get('year')}",
                        format_func=fmt, width=520)


def pick_main(tab: pd.DataFrame, rec: dict, key: str) -> pd.Series:
    """row of the chosen variant."""
    main = tab[tab.role != "per_upcast"].set_index("variant_id")
    return main.loc[pick_variant("Variant", list(main.index), rec["rca:primaryVariant"], key, lambda v: f"{v}  [{main.loc[v, 'role']}]")]


def t2_notes(rec) -> list[str]:
    """which deployment end the comparison describes."""
    two = rec["rca:twoPoint"]
    if two["T1"].get("status") == "missing":
        return ["This comparison is from the end of the deployment (T2), so it describes the sensor at recovery, not at deployment."]
    return [f"Drift not corrected (T2 missing): {two['T2']['reason']}."] if two["T2"].get("status") == "missing" else []


def verdict(run, variable: str, text: str, small: str) -> None:
    """page result from deployment summary."""
    d = deployment(run, variable) or {}
    far = next((c for c in d.get("checks", []) if c["criterion"] == "far_cast_agreement"), None)
    if far and far["outcome"] == "fail":
        st.warning(f"{text}\n\n**Not supported, do not apply:** {shipboard(far['summary'])}.", icon=":material/block:")
    elif d.get("correction_needed") is False:
        answer(f"{text} {small}", ok=True)
    else:
        answer(text)


def winkler_depth(w: pd.DataFrame, r: pd.Series) -> pd.Series:
    """depth scale of matched winklers."""
    return w.winkler_depth_m if r.winkler_depth_col == "depth_m" else w.winkler_pressure_dbar


def difference_panel(fig, band: float, offset, col: int, opacity: float = 0.10):
    """bottle minus sensor panel."""
    fig.add_vrect(x0=-band, x1=band, fillcolor="#2E7D32", opacity=opacity, line_width=0, row=1, col=col)
    fig.add_vline(x=0, line_color="#555555", line_dash="dot", row=1, col=col)
    if not pd.isna(offset):
        fig.add_vline(x=offset, line_color=C_OFF, row=1, col=col)


def profile_figure(r: pd.Series, prof: pd.DataFrame, names: dict, lines, cast: pd.DataFrame, bottles: pd.DataFrame, margin_m: float):
    """profiler against shipboard ctd plots."""
    v, by_t = prof[prof.variant_id == r.name], r.match_by == "temperature"
    zmax, last = v.depth_bin_m.max() + 10, 3 if by_t else 2                      # last: the residual panel
    fig = (make_subplots(rows=1, cols=3, column_widths=[0.42, 0.33, 0.25], horizontal_spacing=0.06, subplot_titles=(
               f"{names['quantity']} against depth", f"{names['quantity']} against temperature", names["residual"])) if by_t else
           make_subplots(rows=1, cols=2, column_widths=[0.68, 0.32], shared_yaxes=True, horizontal_spacing=0.03,
                         subplot_titles=(names["quantity"], names["residual"])))
    up = prof[prof.variant_id.str.fullmatch(r"upcast_\d+_depSM")]                 # the depth-matched ones cover the whole profile
    for i, (vid, u) in enumerate(up.groupby("variant_id")):
        fig.add_trace(line(u.raw, u.depth_bin_m, C_UP, "raw upcasts", width=1, legendgroup="up", showlegend=i == 0,
                           hovertemplate=f"{vid}<br>{names['hover']}<extra></extra>"), 1, 1)
    ref, bt = cast[cast.z <= zmax], bottles[bottles.z <= zmax]
    fig.add_trace(line(ref.x, ref.z, C_REF, names["cast"], width=2.5), 1, 1)
    fig.add_trace(marks(bt.x, bt.z, C_BOTTLE, names["bottles"], 10, "square", "black", text=bt.text, hovertemplate=f"%{{text}}<br>{names['hover']}<extra></extra>"), 1, 1)
    for col, name, color, dash in lines:
        fig.add_trace(line(v[col], v.depth_bin_m, color, name, dash), 1, 1)
        fig.add_trace(line(v[col] - v.reference, v.depth_bin_m, color, name, dash, 1.5, showlegend=False), 1, last)
    if by_t:                                                                     # compared depths; cast cropped to their temperatures
        d = v[v.depth_bin_m >= r.depth_min_m]
        pad = 0.1 * (d.temperature_c.max() - d.temperature_c.min())
        near = cast[cast.z.between(r.depth_min_m - margin_m, zmax + margin_m) & cast.t.between(d.temperature_c.min() - pad, d.temperature_c.max() + pad)]
        fig.add_trace(marks(near.x, near.t, C_REF, "Shipboard CTD", 3, showlegend=False), 1, 2)
        for (col, _, color, _), symbol in zip(lines, ("circle-open", "circle")):
            fig.add_trace(marks(d[col], d.temperature_c, color, size=5, symbol=symbol, customdata=d.depth_bin_m,
                                hovertemplate="%{x:.3f} @ %{y:.2f} °C, %{customdata} m<extra></extra>"), 1, 2)
        fig.update_yaxes(title="temperature (°C)", col=2, row=1)
        fig.update_xaxes(title=names["axis"], col=2, row=1)
    fig.add_vline(x=0, line_color="#555555", line_dash="dot", col=last, row=1)
    fig.update_yaxes(range=[zmax, 0], title="depth (m)", col=1, row=1)
    fig.update_yaxes(range=[zmax, 0], col=last, row=1)
    fig.update_xaxes(title=names["axis"], col=1, row=1)
    fig.update_xaxes(title=names["difference"], col=last, row=1)
    show(fig, names["alt"], 650, 40, -0.1)
    if by_t:
        st.caption(f"{names['note'].format(r.depth_min_m)} "
                   "A gap that shows against depth but not against temperature is a layer that moved between the cast and the profile, not a sensor error.")


def per_upcast_tab(tab: pd.DataFrame, r: pd.Series, col: str, iqr: str, what: str, spec: str, ytitle: str, per_bin: str, units: str = ""):
    """single upcast estimates like the variant."""
    pu = tab[(tab.role == "per_upcast") & (tab.match_by == r.match_by)]
    per_cast_chart(pu.t1_mean_profiler_time_utc, pu[col], pu[iqr], pu.upcast_id, "upcast", f"{what} %{{y:{spec}}}{units}", ytitle, "mean time of upcast (UTC)",
                   r.t1_cast_time_utc, f"{ytitle} estimated from each upcast against its mean time, with the shipboard CTD cast time and "
                   f"the selected variant's {what} marked", ref=r[col])
    st.caption(f"Error bars are plus or minus half the IQR of that upcast's per-bin {per_bin}. Dashed line: {r.name} ({r[col]:{spec}}{units}).")


def flag_list(rec, codes=None, notes=()):
    for f in [f for f in rec["rca:flags"] if not codes or f["code"] in codes] + [{"severity": "caveat", "text": n} for n in notes]:
        {"warning": st.warning, "caveat": st.info, "info": st.caption}.get(f["severity"], st.info)(shipboard(f["text"]))


def show_flags(rec, codes=None, notes=()):
    """record flags and extra notes."""
    fl = [f for f in rec["rca:flags"] if not codes or f["code"] in codes]
    nw, nn = sum(f["severity"] == "warning" for f in fl), sum(f["severity"] != "warning" for f in fl) + len(notes)
    if nw + nn == 0:
        return
    label = " · ".join(([f":orange[**{nw} warning{'s' * (nw != 1)}**]"] if nw else []) + ([f"{nn} note{'s' * (nn != 1)}"] if nn else []))
    with st.expander(f"Flags and caveats: {label}", icon=":material/flag:"):
        flag_list(rec, codes, notes)


# --- window comparisons: pco2, chlorophyll ---

RELATION = {"concurrent": ("sensor in the water at the cast", "circle"), "previous_end": ("end of the deployment before the cast", "triangle-left"),
            "next_start": ("start of the deployment after the cast", "triangle-right")}
NODE = {"SF": "profiler", "PC": "200 m platform"}


def window_outputs(what: str, sub: str, names: tuple[str, ...], record: str, how: str) -> tuple:
    """window comparison for the sidebar run."""
    *tabs, rec = [load(OUT / sub / f) for f in (*(f"{n}.csv" for n in names), record)]
    if rec is None or any(t is None for t in tabs):
        st.error(f"No comparison in outputs/{sub}. Run {how}.", icon=":material/error:")
        st.stop()
    run = st.session_state.get("year")
    if (s := site_of(run)) is None:
        st.info(f"The {what} comparison covers the repository cruises only; pick a repository run in the sidebar.", icon=":material/info:")
        st.stop()
    win = tabs[0]
    site = win[win.ref_des.str[:8] == s[1]].assign(t=lambda d: pd.to_datetime(d.cast_start_utc, utc=True, format="ISO8601"))
    return tabs, rec, run, site[site.status.eq("compared") & (site.t.dt.year == int(s[0]))], site


def sensor_kind(ref: str) -> str:
    """profiler or 200 m platform."""
    node = ref.split("-")[1][:2]
    return NODE.get(node, node)


def pick_window(rows: pd.DataFrame, key: str, extra: str = "") -> pd.Series:
    """comparison selectbox of run windows."""
    order = rows.assign(_p=rows.ref_des.map(sensor_kind) != "profiler", _r=~rows.relation.str.contains("concurrent"),
                        _n=-rows.groupby("window_id").n_bottles_matched.transform("max").fillna(0),
                        _m=~rows["primary"].astype(bool) if "primary" in rows else False).sort_values(["_p", "_r", "_n", "window_id", "_m"])
    opts = list(order.index)
    lab = lambda i: " · ".join([sensor_kind(rows.loc[i, "ref_des"]).capitalize(), RELATION.get(rows.loc[i, "relation"].split("; ")[0], ("",))[0],  # noqa: E731
                                rows.loc[i, "casts"].replace(":" + rows.loc[i, "relation"], "")]
                               + ([f"by {rows.loc[i, extra]}"] if extra else [])) + (" (primary)" if i == opts[0] else "")
    return rows.loc[pick_variant("Comparison", opts, opts[0], key, lab)]


def window_header(title: str, what: str, sensor: str, page: str, rec: dict, run, w: pd.DataFrame, site: pd.DataFrame, all_cruises):
    """title and context of window pages."""
    st.title(title)
    if w.empty:
        yr = site[site.t.dt.year == int(str(run)[:4])]
        st.warning(f"**{run_site(run)}: no {what} comparison for this cruise.** "
                   + ("; ".join(sorted(set(yr.casts + ": " + yr.status))) if len(yr) else f"No cruise {sensor} deployment."), icon=":material/block:")
        all_cruises()
        window_footer(rec, page)
        st.stop()
    refs = " ".join(f"`{x}`" for x in sorted(set(w.ref_des), key=lambda x: sensor_kind(x) != "profiler"))
    st.markdown(f"**{run_site(run)}** · {refs} · {' '.join(sorted(set(w.cruise)))}")


def window_source(r: pd.Series) -> str:
    return (f"`{r.ref_des}`, deployment {r.deployment} ({RELATION[r.relation.split('; ')[0]][0]}), request window {r.begin[:16]} to {r.end[:16]} UTC")


def by_relation(fig, g: pd.DataFrame, y: str, error_y: dict, color, customdata, hover: str, alt: str, **yaxis):
    """every cruise of a site."""
    for rel, (name, sym) in RELATION.items():
        h = g[g.relation.str.split("; ").map(lambda r: rel in r)]
        if len(h):
            fig.add_trace(marks(h.t, h[y], color(h), name, 10, sym, "white", customdata=np.stack([h[c] for c in customdata], axis=-1), hovertemplate=hover,
                                error_y=dict(type="data", color="rgba(80,80,80,0.5)", thickness=1.5, width=4, **{k: v(h) for k, v in error_y.items()})))
    fig.update_yaxes(**yaxis)
    fig.update_xaxes(title="cast start (UTC)")
    show(fig, alt, 380, legend_y=-0.2)


def window_annotations(r: pd.Series):
    if isinstance(r.get("annotations"), str) and r.annotations:
        with st.expander("OOI annotations on these samples"):
            st.json(json.loads(r.annotations))


def window_footer(rec: dict, page: str):
    with st.expander("Method and provenance"):
        st.markdown(rec["rca:method"].replace("\n", "  \n"))
        if refs := rec.get("rca:references") or ([rec["rca:guide"]] if rec.get("rca:guide") else []):
            st.markdown("**References**  \n" + "  \n".join(refs))
        st.caption(f"code {rec['prov:wasGeneratedBy']['rca:codeVersion']} · created {rec['dateCreated']}")
    guide_basis(page)


STATUS_BADGE = {"follows": ":green-badge[follows the guide]", "partly": ":orange-badge[partly]", "differs": ":red-badge[differs]"}


def guide_basis(page: str):
    """guide passages this page answers."""
    b = load(CONFIG.parent / "guide_basis.toml")
    cites = [c for c in b["cite"] if page in c["pages"]]
    if not cites:
        return
    g, n = b["guide"], pd.Series([c["status"] for c in cites]).value_counts()
    tally = " · ".join(f"{n[k]} {k}" for k in STATUS_BADGE if k in n)
    with st.expander(f"Against the OOI BGC guide ({tally})", icon=":material/menu_book:"):
        st.caption(f"{g['authors']} *{g['title']}*, v{g['version']}, doi:[{g['doi']}](https://doi.org/{g['doi']}). "
                   "PDF page numbers count from the first page of the file; every quote is checked word for word against that page by the tests.")
        for c in cites:
            st.markdown(f"**§{c['section']}** · PDF p. {'–'.join(map(str, c['pdf_page']))} &nbsp; {STATUS_BADGE[c['status']]}\n\n> “{c['quote']}”\n\n{c['direction']}")


def per_cast_chart(times, y, iqr, ids, what: str, hover: str, ytitle: str, xtitle: str, cast_time: str, alt: str, ref=None, band=None):
    """one estimate per upcast over time."""
    fig = go.Figure()
    if band is not None:
        fig.add_hrect(y0=-band, y1=band, fillcolor="#2E7D32", opacity=0.08, line_width=0)
    fig.add_trace(marks(pd.to_datetime(times, utc=True), y, C_OFF, size=10, customdata=[int(k) for k in ids], hovertemplate=f"{what} #%{{customdata}}<br>{hover}<extra></extra>",
                        error_y=dict(type="data", array=iqr / 2, color="#444444", thickness=1.5)))
    if ref is not None:
        fig.add_hline(y=ref, line_color=C_REF, line_dash="dash")
    fig.add_vline(x=pd.Timestamp(cast_time).to_pydatetime(), line_color=C_BOTTLE, line_dash="dot", annotation_text="Shipboard CTD cast",
                  annotation_position="top right")
    fig.update_yaxes(title=ytitle)
    fig.update_xaxes(title=xtitle)
    show(fig, alt, 340, 30, showlegend=False)
