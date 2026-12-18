"""streamlit viewer of calibration outputs."""
from pathlib import Path

import streamlit as st

import app_lib

st.set_page_config(page_title="RCA calibration", page_icon=str(Path(__file__).parent / "assets" / "icons" / "icon-192.png"), layout="wide")

# upload page run is selected first
if (pending := st.session_state.pop("_select_run", None)) is not None:
    st.session_state["year"] = pending

runs = app_lib.years_on_disk()
if runs:
    # url carries the run key
    if "year" not in st.session_state and st.query_params.get("year") in runs:
        st.session_state["year"] = st.query_params["year"]
    st.sidebar.selectbox("Run", runs, key="year", format_func=app_lib.run_site, help="Cruise year and profiler site")
    st.query_params["year"] = st.session_state["year"]
    site = app_lib.site_of(st.session_state["year"])
    st.sidebar.caption("Run made from uploaded files." if site is None else site[2]["name"] + "".join(
        f"  \n{v.capitalize()}: `{site[2][k]}`" for v, k in app_lib.REFDES.items() if k in site[2]))

PAGES = {
    "Summary": [("deployments", "Deployments", "fact_check")],
    "Salinity": [("bottles", "Shipboard CTD vs Autosal", "science"),
                 ("profiler", "Profiler vs shipboard CTD", "vertical_align_bottom")],
    "Oxygen": [("oxygen_winkler", "Shipboard CTD vs Winkler", "biotech"),
               ("oxygen_dofsta", "DOFSTA vs shipboard CTD", "air"),
               ("oxygen_cruises", "Shipboard CTD vs Winkler by cruise", "scatter_plot")],
    "Nitrate": [("nitrate", "SUNA vs bottles", "water_drop")],
    "Carbon": [("pco2", "pCO2 sensors vs bottles", "bubble_chart")],
    "Chlorophyll": [("chlorophyll", "Fluorometer vs extracted chlorophyll", "eco")],
    "Your data": [("upload", "Run your files", "upload_file")],
    "Provenance": [("provenance", "Provenance and export", "fingerprint"),
                   ("raw_data", "Raw data from OOI", "cloud_download")],
}
st.navigation({group: [st.Page(f"app_pages/{name}.py", title=title, icon=f":material/{icon}:", default=name == "bottles") for name, title, icon in pages]
               for group, pages in PAGES.items()}).run()
