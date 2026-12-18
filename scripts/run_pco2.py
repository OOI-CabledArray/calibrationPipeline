"""compare sami pco2 with bottles."""
import json
from datetime import datetime, timezone

import pandas as pd
import PyCO2SYS

from _common import ROOT, github_data, load_config, read_json, windows, write_run
from fetch_pco2 import MANIFEST, bottles as read_bottles
from rca_sal import ooi_qc, pco2


def main() -> int:
    started = datetime.now(timezone.utc)
    cfg = load_config(str(ROOT / "config" / "cruises.toml"))
    par = cfg["carbon"]["pco2"]
    out = ROOT / par["out_dir"]
    b = read_bottles(cfg, github_data.sources_from_config(cfg, ROOT))
    b = b[b["site"].notna() & (b["depth_m"] <= par["max_depth_m"])].copy()
    b["bottle_id"] = b["cruise"] + "/" + b["cast"].astype(str) + "/" + b["niskin"].astype(str)
    b = pco2.merge_replicates(pco2.bottle_usable(b))
    manifest = read_json(MANIFEST)
    tol = {"depth": par["depth_tol_m"], "temperature": par["temperature_tol_c"]}
    wins, mats, samples, used = [], [], [], {MANIFEST}
    for i, e in enumerate(manifest):
        wb = b[(b["cruise"] + "/" + b["cast"].astype(str)).isin([c.split(":")[0] for c in e["casts"]])]
        base, rels = windows.window_row(i, e, wb)
        if not e.get("request_dir"):
            wins.append({**base, "status": e.get("result", "no request")})
            continue
        if wb.empty:
            wins.append({**base, "status": f"no bottles: the cast started more than {par['max_distance_km']} km from the sensor"})
            continue
        s, ann, files = pco2.read_window(ROOT / e["request_dir"], e["ref_des"], par["response_time_min"], par["max_motion_dbar"],
                                         float(wb["latitude"].median()) if len(wb) else 45.0)
        used.update(files)
        if s.empty:
            wins.append({**base, "status": windows.no_data_status(ROOT, e)})
            continue
        samples.append(s.assign(window_id=i))
        counts = {"n_samples": len(s), "n_stationary": int(s["stationary"].sum()), "n_annotation_excluded": int(s[ooi_qc.EXCLUDED].sum()),
                  "annotations": json.dumps(ann) if ann else "", "has_ctd": bool(s["temperature_c"].notna().any())}
        for by in ("temperature", "depth"):
            m = pco2.match(wb, s, by, tol[by]).merge(wb[["bottle_id", "usable", "depth_m", "flag_text"]], on="bottle_id")
            m["relation"] = m["bottle_id"].map(lambda x: rels.get(x.rsplit("/", 1)[0]))
            mats.append(m.assign(window_id=i))
            wins.append({**base, **counts, "match_by": by, "primary": by == par["primary_match"], "status": "compared",
                         **pco2.window_summary(m, par["accuracy_uatm"])})
    w = pd.DataFrame(wins)
    used.update(ROOT / f["path"] for f in json.loads((ROOT / cfg["carbon"]["out_dir"] / "manifest.json").read_text(encoding="utf8"))["files"]
                if f["path"].endswith((".csv", ".xlsx")))
    write_run(out, "pco2", {"windows": w, "matchups": pd.concat(mats, ignore_index=True), "bottles": b, "sensor_samples": pd.concat(samples, ignore_index=True)},
              started, ["rca_sal/pco2.py", "rca_sal/carbon.py", "rca_sal/windows.py", "scripts/run_pco2.py"], used, {
        "name": "RCA SAMI-CO2 pCO2 against cruise bottle pCO2", "variableMeasured": "pco2_seawater", "rca:correctionKind": "additive",
        "rca:method": pco2.__doc__.strip(), "rca:parameters": {"pco2": par, "co2sys": {**pco2.CO2SYS_OPTIONS, "references": pco2.CO2SYS_REFERENCES}},
        "rca:guide": "OOI Biogeochemical Sensor Data: Best Practices & User Guide v1.1.1, §4.1, §4.5.3, §1.5.4",
        "rca:counts": {"windows": int(w["window_id"].nunique()), "windows_compared": int(w.loc[w["status"].eq("compared"), "window_id"].nunique()),
                       "bottles": int(len(b)), "bottles_usable": int(b["usable"].sum())}}, PyCO2SYS=PyCO2SYS.__version__)
    c = w[w["status"].eq("compared") & w["primary"].fillna(False)]
    print(f"{len(manifest)} windows: {c['window_id'].nunique()} compared; {int((c['n_bottles_matched'] > 0).sum())} with matched bottles; "
          f"wrote {par['out_dir']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
