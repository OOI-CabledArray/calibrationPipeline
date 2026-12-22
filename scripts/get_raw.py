"""pull raw data from ooi zarr stores."""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rca_sal import zarr_raw as Z  # noqa: E402

USAGE = """Pulls the raw sensor data each run used from the public OOI Zarr stores into data/raw/zarr/,
one NetCDF per OOINet file a run names, and compares each window with outputs/raw_index.json
(sample count and minimum, maximum and mean of every variable). Results go to data/raw/zarr/checks.json,
which the viewer's "Raw data from OOI" page reads.

DOFSTA oxygen has no Zarr store: its windows are read from the profiler CTD stream of the same site,
where OOI merges the DOFSTA oxygen as corrected_dissolved_oxygen.

    python scripts/get_raw.py --list --all                 # what there is, nothing downloaded
    python scripts/get_raw.py --run 2021-RS01SBPS          # one run, every variable
    python scripts/get_raw.py --run 2021-RS01SBPS/oxygen   # one variable of a run
    python scripts/get_raw.py --site RS03AXPS --instrument NUTNRA --year 2024
    python scripts/get_raw.py --all                        # everything (several GB)"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=USAGE, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--all", action="store_true", help="every file in the index")
    ap.add_argument("--site", action="append", default=[], help="site code, e.g. RS03AXPS (repeatable)")
    ap.add_argument("--instrument", action="append", default=[], help="instrument class, e.g. CTDPFA, DOFSTA, NUTNRA, FLORTD, PCO2WA, CTDPFB")
    ap.add_argument("--year", action="append", default=[], help="year of the data (repeatable)")
    ap.add_argument("--run", action="append", default=[], help="run key or run/variable, e.g. 2021-RS01SBPS/oxygen, chlorophyll, carbon/pco2")
    ap.add_argument("--list", action="store_true", help="show the selection, download nothing")
    ap.add_argument("--all-variables", action="store_true", help="every variable of the stream, not only the compared ones")
    ap.add_argument("--force", action="store_true", help="pull again files already pulled")
    ap.add_argument("--recheck", action="store_true", help="grade pulled files again, download nothing")
    a = ap.parse_args(argv)
    cfg = Z.load_config(ROOT)
    rows = Z.load_index(ROOT, cfg)
    if not rows:
        print(f"no index at {cfg['index']}")
        return 2
    if not (a.all or a.site or a.instrument or a.year or a.run):
        ap.error("choose --all or at least one of --site, --instrument, --year, --run")
    rows = Z.select(rows, a.site, a.instrument, a.year, a.run)
    if not rows:
        print("nothing in the index matches")
        return 1
    by = Counter((r["site"], r["instrument"], r["store"]) for r in rows)
    print(f"{len(rows)} file(s), {sum(r['n_samples'] for r in rows):,} samples:")
    for (site, inst, store), n in sorted(by.items()):
        print(f"  {n:4d}  {site} {inst:<7} from {store}")
    if a.list:
        return 0
    res = Z.recheck(ROOT, cfg, rows) if a.recheck else Z.pull_many(ROOT, cfg, rows, a.all_variables, a.force)
    tally = Counter(r["outcome"] for r in res)
    print(", ".join(f"{n} {k}" for k, n in sorted(tally.items())) + f" -> {cfg['out_dir']}/ (checks in {cfg['out_dir']}/checks.json)")
    return 0 if not tally.get("not pulled") else 1


if __name__ == "__main__":
    raise SystemExit(main())
