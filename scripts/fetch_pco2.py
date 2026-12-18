"""request pco2 sensor data."""
import pandas as pd

from _common import RAW, ROOT, request_windows, windows
from rca_sal import carbon

MANIFEST = RAW / "carbon_pco2_requests.json"


def bottles(cfg: dict, sources: dict) -> pd.DataFrame:
    c = cfg["carbon"]
    out = ROOT / c["out_dir"]
    parts = [carbon.read_bco_dmo(next((out / "bco-dmo" / str(c["bco_dmo_dataset"])).glob("*discrete_water_sampling_data.csv")))]
    for lc in c.get("lab_cruises", []):
        summary, _ = sources[None].fetch(lc["discrete_summary_csv"])
        parts.append(carbon.read_lab_cruise(out / lc["sample_data"], out / lc["sample_log"], summary, lc["cruise"]))
    p = c["pco2"]
    pos = windows.site_positions(windows.deployments(sources, p["reference_designators"]))
    return windows.assign_site(pd.concat(parts, ignore_index=True), pos, p["max_distance_km"])


if __name__ == "__main__":
    raise SystemExit(request_windows(__doc__, None, MANIFEST, lambda cfg: cfg["carbon"]["pco2"], bottles, "pco2_uatm", lambda cfg: cfg["carbon"]["last_year"]))
