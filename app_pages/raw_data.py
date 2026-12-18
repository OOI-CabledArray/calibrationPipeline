from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st
import xarray as xr
from plotly.subplots import make_subplots

import app_lib as L
from rca_sal import zarr_raw as Z

ROOT = Path(L.__file__).resolve().parent
MAX_POINTS = 150_000
GROUPS = {"chlorophyll": "Chlorophyll", "carbon/pco2": "pCO2", "seafloor": "Seafloor CTDs"}

st.title("Raw data from OOI")
st.caption("The repository holds the calibration outputs, not the raw sensor files. Pull the data a run used from the public "
           "OOI Zarr stores to look at it here. Each pulled window is compared with the file the run read: the sample count "
           "and the minimum, maximum and mean of every variable, as recorded in `outputs/raw_index.json`.")

cfg = Z.load_config(ROOT)
index = Z.load_index(ROOT, cfg)
if not index:
    st.info(f"No raw-data index at `{cfg['index']}`.")
    st.stop()

run = st.session_state.get("year")
scopes = ([f"Run {run}"] if run else []) + list(GROUPS.values())
scope = st.segmented_control("Files of", scopes, default=scopes[0], key="raw_scope", required=True)
query = run if scope == f"Run {run}" else next(k for k, v in GROUPS.items() if v == scope)
rows = Z.select(index, runs=[query])
if not rows:
    st.info("No raw OOINet files are recorded for this selection.")
    st.stop()

checks = Z.read_checks(ROOT, cfg)
pulled = {r["file"] for r in rows if r["file"] in checks and Z.out_path(ROOT, cfg, r).is_file()}
STATUS = {"same": "same as the file", "close": "close to the file", "differs": "differs from the file", "not pulled": "could not pull"}
tab = pd.DataFrame([{"instrument": r["instrument"], "used by": " ".join(r["used_by"]), "deployment": r["deployment"],
                     "first": r["first"][:19], "last": r["last"][:19], "samples in file": r["n_samples"],
                     "pulled": STATUS.get(checks.get(r["file"], {}).get("outcome"), "not yet") if r["file"] in pulled or r["file"] in checks else "not yet",
                     "difference": checks.get(r["file"], {}).get("detail", ""), "Zarr store": r["store"], "file the run read": r["file"]}
                    for r in rows])
L.table(tab, "Raw files of the selection with deployment, time window, sample count and pull status",
        {"samples in file": st.column_config.NumberColumn(format="localized")})
for note in sorted({r["store_note"] for r in rows if r.get("store_note")}):
    st.caption(note)

todo = [r for r in rows if r["file"] not in pulled]
flag = f"--run {query}"
with st.container(horizontal=True, vertical_alignment="center"):
    go_pull = st.button(f"Pull {len(todo)} file(s) from the OOI Zarr store" if todo else "All pulled", type="primary",
                        disabled=not todo, icon=":material/cloud_download:")
    st.caption(f"Same from a terminal: `python scripts/get_raw.py {flag}`. Files go to `{cfg['out_dir']}/`.")
if go_pull:
    with st.status(f"Pulling {len(todo)} file(s)", expanded=True) as box:
        res = Z.pull_many(ROOT, cfg, todo, report=st.write)
        bad = sum(r["outcome"] == "not pulled" for r in res)
        box.update(label=f"Pulled {len(res) - bad} of {len(res)} file(s)", state="error" if bad else "complete")
    st.rerun()

have = [r for r in rows if r["file"] in pulled]
if not have:
    st.stop()


@st.cache_data(show_spinner=False, max_entries=4)
def load(path: str, mtime: float) -> pd.DataFrame:
    with xr.open_dataset(path) as d:
        return d.to_dataframe().reset_index()


st.subheader("Look at a pulled window")
r = st.selectbox("Window", have, key="raw_window",
                 format_func=lambda x: f"{x['instrument']} · deployment {x['deployment']} · {x['first'][:16]} to {x['last'][:16]}")
p = Z.out_path(ROOT, cfg, r)
df = load(str(p), p.stat().st_mtime)
c = checks[r["file"]]
L.answer(f"{c['n_samples']:,} samples in the store window, {r['n_samples']:,} in the file the run read: "
         + ("the same values." if c["outcome"] == "same" else c["detail"] + "."), ok=c["outcome"] == "same")
var = st.selectbox("Variable", [v for v in r["variables"] if v in df], key="raw_var")
depth = next((v for v in ("sea_water_pressure", "int_ctd_pressure") if v in df and v != var), None)
x = Z.clean(df[var].to_numpy(), cfg["fill_below"])
step = max(1, len(df) // MAX_POINTS)
fig = make_subplots(rows=1, cols=2 if depth else 1, column_widths=[0.62, 0.38] if depth else None, horizontal_spacing=0.08)
fig.add_trace(L.marks(df["time"][::step], x[::step], L.C_RAW, size=3, hovertemplate="%{x}<br>%{y:.4f}<extra></extra>"), 1, 1)
fig.update_yaxes(title_text=var, row=1, col=1)
if depth:
    fig.add_trace(L.marks(x[::step], Z.clean(df[depth].to_numpy(), cfg["fill_below"])[::step], L.C_RAW, size=3,
                          hovertemplate="%{x:.4f}<br>%{y:.1f} dbar<extra></extra>"), 1, 2)
    fig.update_xaxes(title_text=var, row=1, col=2)
    fig.update_yaxes(title_text=f"{depth} (dbar)", autorange="reversed", row=1, col=2)
L.show(fig, f"{var} of the pulled window against time" + (" and against pressure" if depth else ""), 420)
if step > 1:
    st.caption(f"Every {step}th sample is drawn.")

comp = pd.DataFrame([{"variable": v, "statistic": s, "file the run read": want.get(s), "OOI Zarr store": c["variables"].get(v, {}).get(s)}
                     for v, want in r["variables"].items() for s in ("n", "min", "max", "mean")])
comp["difference"] = pd.to_numeric(comp["OOI Zarr store"], errors="coerce") - pd.to_numeric(comp["file the run read"], errors="coerce")
L.table(comp, "Statistics of each variable in the file the run read and in the pulled window")
st.caption(f"Store: {c['store']} · {c['store_history']} · pulled {c['pulled_utc']} · `{c['path']}`"
           + (f" · replaces the run's file {r['file']} (SHA-256 {r['sha256'][:12]}…)" if r["sha256"] else ""))
