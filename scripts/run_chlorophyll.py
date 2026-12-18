"""compare fluorometers with cruise bottles."""
import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from _common import ROOT, github_data, load_config, read_json, windows, write_run
from fetch_flort import MANIFEST, bottles as read_bottles
from rca_sal import chlorophyll, ooi_qc


def profiles(s: pd.DataFrame) -> pd.DataFrame:
    """hourly medians per depth bin."""
    g = s.assign(hour=s["time"].dt.floor("h"), depth_bin_m=np.floor(s["depth_m"]) + 0.5).dropna(subset=["depth_bin_m"])
    return (g.groupby(["hour", "depth_bin_m", "night", ooi_qc.EXCLUDED], as_index=False)
             .agg(chl_sensor_ug_l=("chl_sensor_ug_l", "median"), n=("chl_sensor_ug_l", "size"), sun_elevation_deg=("sun_elevation_deg", "median")))


def main() -> int:
    started = datetime.now(timezone.utc)
    cfg = load_config(str(ROOT / "config" / "cruises.toml"))
    par = cfg["chlorophyll"]
    b, summary_files, pos = read_bottles(cfg, github_data.sources_from_config(cfg, ROOT))
    manifest = read_json(MANIFEST)
    wins, mats, prof, used = [], [], [], {MANIFEST, *summary_files}
    for i, e in enumerate(manifest):
        casts = [c.split(":")[0] for c in e["casts"]]
        wb = b[(b["cruise"] + "/" + b["cast"]).isin(casts) & (b["ref_des"] == e["ref_des"]) & (b["depth_m"] <= par["max_depth_m"])]
        base, rels = windows.window_row(i, e, wb)
        base["n_bottles"] = int(len(wb))
        if not e.get("request_dir"):
            wins.append({**base, "status": e.get("result", "no request")})
            continue
        lat, lon = pos.loc[e["ref_des"], "lat"], pos.loc[e["ref_des"], "lon"]
        s, ann, files = chlorophyll.read_window(ROOT / e["request_dir"], e["ref_des"], lat, lon, par["night_sun_elevation_deg"])
        used.update(files)
        if s.empty:
            wins.append({**base, "status": windows.no_data_status(ROOT, e)})
            continue
        prof.append(profiles(s).assign(window_id=i))
        dark, n_dark = chlorophyll.in_situ_dark(s, par["deep_dark_min_depth_m"], par["dark_first_profiles"], par["profile_gap_min"])
        m = chlorophyll.match(wb, s, par["depth_tol_m"], dark).merge(wb[["bottle_id", "chl_ug_l", "usable", "depth_m", "flag_text"]], on="bottle_id")
        m["relation"] = m["bottle_id"].map(lambda x: rels.get(x.rsplit("/", 1)[0]))
        mats.append(m.assign(window_id=i))
        wins.append({**base, "status": "compared", "n_samples": len(s), "n_annotation_excluded": int(s[ooi_qc.EXCLUDED].sum()),
                     "pressure_range_dbar": float(s["pressure_dbar"].max() - s["pressure_dbar"].min()),
                     "annotations": json.dumps(ann) if ann else "",
                     **chlorophyll.window_summary(m, s, par["min_chl_ratio_ug_l"], par["deep_dark_min_depth_m"], dark, n_dark)})
    w = pd.DataFrame(wins)
    write_run(ROOT / par["out_dir"], "chlorophyll", {"windows": w, "matchups": pd.concat(mats, ignore_index=True), "bottles": b,
                                                     "sensor_profiles": pd.concat(prof, ignore_index=True)},
              started, ["rca_sal/chlorophyll.py", "rca_sal/windows.py", "scripts/fetch_flort.py", "scripts/run_chlorophyll.py"], used, {
        "name": "RCA shallow-profiler fluorometer chlorophyll against cruise extracted chlorophyll",
        "variableMeasured": "fluorometric_chlorophyll_a", "rca:correctionKind": "multiplicative (reported, not applied)",
        "rca:method": chlorophyll.__doc__.strip(), "rca:parameters": {"chlorophyll": par},
        "rca:references": ["BCO-DMO dataset 1001459 (doi:10.26008/1912/bco-dmo.1001459.1), dataset description and cruise READMEs",
                           "UNESCO (1994) Protocols for the JGOFS core measurements, IOC Manuals and Guides 29",
                           "Roesler et al. (2017) Limnol. Oceanogr. Methods 15:572-585, doi:10.1002/lom3.10185",
                           "Palevsky, Clayton et al. (2023) OOI Biogeochemical Sensor Data: Best Practices & User Guide v1.1.1, doi:10.25607/OBP-1865.2"],
        "rca:counts": {"windows": int(len(w)), "windows_compared": int(w["status"].eq("compared").sum()),
                       "windows_with_gain": int(w.get("gain", pd.Series(dtype=float)).notna().sum()),
                       "bottles": int(len(b)), "bottles_at_sites": int(b["ref_des"].notna().sum()), "bottles_usable": int(b["usable"].sum())}})
    c = w[w["status"].eq("compared")]
    print(f"{len(manifest)} windows: {len(c)} compared; {int(c['gain'].notna().sum()) if 'gain' in c else 0} with a gain; wrote {par['out_dir']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
