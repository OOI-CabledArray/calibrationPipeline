"""request profiler fluorometer data."""
from pathlib import Path

import pandas as pd

from _common import RAW, ROOT, request_windows, windows
from rca_sal import chlorophyll

MANIFEST = RAW / "chlorophyll_flort_requests.json"


def bottles(cfg: dict, sources: dict) -> tuple[pd.DataFrame, list[Path], pd.DataFrame]:
    """chlorophyll bottles per fluorometer."""
    p = cfg["chlorophyll"]
    f = next((ROOT / cfg["carbon"]["out_dir"] / "bco-dmo" / str(p["bco_dmo_dataset"])).glob("*discrete_water_sampling_data.csv"))
    parts, used = [chlorophyll.read_summary(f, f"bco-dmo:{p['bco_dmo_dataset']}")], [f]
    for ref in p.get("summaries_after", []):
        path, _ = sources[None].fetch(ref)
        parts.append(chlorophyll.read_summary(path, ref))
        used.append(Path(path))
    rows = pd.concat(parts, ignore_index=True)
    rows = rows[rows["cast_start_utc"].dt.year <= p["last_year"]]
    pos = windows.site_positions(windows.deployments(sources, p["reference_designators"]))
    return chlorophyll.bottles(windows.assign_site(rows, pos, p["max_distance_km"]), p["detection_limit_ug_l"]), used, pos


if __name__ == "__main__":
    raise SystemExit(request_windows(__doc__, None, MANIFEST, lambda cfg: cfg["chlorophyll"], lambda *a: bottles(*a)[0], "chl_ug_l",
                                     lambda cfg: cfg["chlorophyll"]["last_year"]))
