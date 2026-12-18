"""request seafloor ctd data."""
import pandas as pd

from _common import RAW, matched_samples, request_missing, stamp
from rca_sal import instruments

MANIFEST = RAW / "seafloor_requests.json"


def windows(cfg: dict, table: str = "seafloor", rds: list[str] | None = None) -> pd.DataFrame:
    """request windows of the instruments."""
    par = cfg[table]
    m, _ = matched_samples(cfg, par.get("last_year"), rds or par["instruments"])
    return instruments.request_windows(m, par["window_gap_h"], par["pad_h"])


def requests(cfg: dict) -> pd.DataFrame:
    method, stream = cfg["seafloor"]["stream"].split("/", 1)
    return windows(cfg).assign(begin=lambda w: w["begin"].map(stamp), end=lambda w: w["end"].map(stamp), method=method, stream=stream)


if __name__ == "__main__":
    raise SystemExit(request_missing(__doc__, None, MANIFEST, requests))
