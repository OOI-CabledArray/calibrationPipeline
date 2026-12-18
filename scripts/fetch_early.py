"""request early profiler data near cruises."""
import re

import pandas as pd

from _common import RAW, ROOT, cruise_summaries, github_data, request_missing, stamp
from fetch_seafloor import windows
from rca_sal import instruments

MANIFEST = RAW / "early_requests.json"
VARIABLES = {"salinity": "profiler", "oxygen": "oxygen", "nitrate": "nitrate"}      # variable -> key prefix in [sites.<site>]
SAMPLE_DATA = re.compile(r"(Salinity|Oxygen|Nutrients?)(_Oxygen)?_Sample_Data", re.I)


def site_tables(cfg: dict) -> dict[str, dict]:
    return {s: t for s, t in cfg["sites"].items() if isinstance(t, dict)}


def requests(cfg: dict) -> pd.DataFrame:
    """one row per request."""
    sites = site_tables(cfg)
    w = instruments.merge_windows(windows(cfg, "early", [t["profiler_reference_designator"] for t in sites.values()]), ["rd"], bottles="sum")
    spans = [(r.rd.split("-")[0], tuple(VARIABLES), r.begin, r.end, r.bottles) for r in w.itertuples()]
    spans += [(e["site"], ("salinity", "oxygen"), e["begin"], e["end"], 0) for e in cfg["early"].get("extensions", [])]      # longer ctd and oxygen windows
    rows = []
    for site, variables, begin, end, n in spans:
        for var in variables:
            method, stream = sites[site][f"{VARIABLES[var]}_stream"].split("/", 1)
            rows.append({"variable": var, "rd": sites[site][f"{VARIABLES[var]}_reference_designator"], "method": method, "stream": stream,
                         "begin": stamp(begin), "end": stamp(end), "bottles": n})
    return pd.DataFrame(rows).sort_values(["begin", "rd"], kind="stable").reset_index(drop=True)


def ship_paths(cfg: dict) -> dict[str | None, list[str]]:
    """repository paths per source."""
    sources = github_data.sources_from_config(cfg, ROOT)
    discrete, index = sources[None], sources["profile_indices"]
    tree = list(discrete.tree())
    last = cfg["early"]["last_year"]
    discrete_paths = []
    for summary in cruise_summaries(discrete.tree(), last):
        discrete_paths.append(summary)
        folder = next(d for d in sorted({p.split("/")[1] for p in tree if p.startswith("CruiseData/")})
                      if d.startswith(summary.split("/")[-1].replace("_Discrete_Summary.csv", "")))
        for p in tree:
            if not p.startswith(f"CruiseData/{folder}/"):
                continue
            name, depth = p.split("/")[-1], p.count("/")
            if (depth == 3 and p.split("/")[2] == "CTD Data" and name.lower().endswith((".cnv", ".btl"))) or \
               (depth == 2 and SAMPLE_DATA.search(name) and name.lower().endswith((".xls", ".xlsx", ".xlsm"))):
                discrete_paths.append(p)
    wanted = {f"{s}_profiles_{y}.csv" for s in site_tables(cfg) for y in range(2014, last + 1)}
    return {None: discrete_paths, "profile_indices": sorted(p for p in index.tree() if p in wanted)}


def save_ship_files(cfg: dict) -> int:
    sources, total = github_data.sources_from_config(cfg, ROOT), 0
    for key, paths in ship_paths(cfg).items():
        total += sum(sources[key].fetch(f"github{'[' + key + ']' if key else ''}:{p}")[1].size for p in paths)
        print(f"{sources[key].repo}: {len(paths)} files", flush=True)
    print(f"{total / 1e6:.1f} MB in data/cache/github/ (verified against the repository's git blob hashes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(request_missing(__doc__, None, MANIFEST, requests, ("--ship", save_ship_files)))
