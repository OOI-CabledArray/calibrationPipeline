"""run one year; see --help."""
import json
import sys
from pathlib import Path

from _common import ROOT, load_config, now, parser
from rca_sal.inputs_check import check_year_inputs, format_report
from rca_sal.pipeline import MissingInputError, run_key, run_year
from rca_sal.pipeline_no3 import run_year_nitrate
from rca_sal.pipeline_o2 import run_year_oxygen


def main(argv=None) -> int:
    ap = parser(__doc__, ROOT / "outputs")
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--site", help="site code, e.g. RS01SBPS (default: the config's default site)")
    ap.add_argument("--variable", choices=["salinity", "oxygen", "nitrate"], default="salinity")
    ap.add_argument("--check", action="store_true", help="only check that the year's inputs are configured, reachable and parseable")
    a = ap.parse_args(argv)
    if a.check and a.variable == "nitrate":
        ap.error("--check covers salinity and oxygen inputs only")
    if a.check:
        info = check_year_inputs(a.year, a.config, oxygen=a.variable == "oxygen", site=a.site)
        print(format_report(info))
        return 0 if info["ready"] else 2
    folder = Path(a.out) / run_key(load_config(a.config), a.year, a.site) / ("" if a.variable == "salinity" else a.variable)
    try:
        run = {"salinity": run_year, "oxygen": run_year_oxygen, "nitrate": run_year_nitrate}[a.variable]
        rec = run(a.year, a.config, a.out, site=a.site)
    except MissingInputError as e:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "missing.json").write_text(json.dumps({"year": a.year, "status": "missing", "checked_utc": now(), "missing": e.missing}, indent=2),
                                             encoding="utf8")
        print(f"MISSING inputs for {a.year}; nothing computed.", file=sys.stderr)
        for m in e.missing:
            print(f"  {m['role']}: {m['path']}", file=sys.stderr)
        return 2
    p = next(v for v in rec["rca:variants"] if v["variant_id"] == rec["rca:primaryVariant"])
    off = p.get("offset_um")
    print(f"{a.year}{' ' + a.site if a.site else ''}: wrote {folder}  primary={p['variant_id']} " + {
        "salinity": lambda: f"offset={p['offset_psu']:+.4f} PSU  slope={p['an31_slope']:.6f}",
        "oxygen": lambda: f"ctd_gain={p['ctd_gain']:.5f} dofsta_gain={p['dofsta_gain']:.5f}",
        "nitrate": lambda: f"offset={'n/a' if off is None else f'{off:+.2f} umol/L'} matchups={p.get('n_matchups', 0)}"}[a.variable]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
