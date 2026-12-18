"""list cruise casts at each site."""
import warnings

from _common import ROOT, github_data, load_config, parser
from rca_sal.discrete import read_sample_list


def cast_list(path) -> list[dict]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        d = read_sample_list(path, "CastList")
    return d[d["Cast"].notna()].to_dict("records")


def salinity_sample_counts(path) -> dict[str, int]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        d = read_sample_list(path)
    return d[d["Salinity Bottle Number"].notna()]["Cast"].dropna().astype(str).value_counts().to_dict()


def main(argv=None) -> int:
    ap = parser(__doc__)
    ap.add_argument("--site")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    srcs = github_data.sources_from_config(cfg, ROOT)
    for year, y in sorted(cfg["years"].items()):
        spec = y.get("inputs", {}).get("cast_log_xlsm")
        if not spec:
            continue
        res, _ = github_data.resolve_inputs(srcs, {"cast_log_xlsm": spec})
        counts = salinity_sample_counts(res["cast_log_xlsm"])
        print(f"{year}  {y.get('cruise')} {y.get('ship_cruise_id')}")
        for r in cast_list(res["cast_log_xlsm"]):
            site = r.get("Target Asset")
            if str(r["Cast"]).startswith("CTD") and (not a.site or site == a.site):
                print(f"   {r['Cast']:8s} {str(site):12s} {str(r.get('Station')):36s} salinity samples {counts.get(str(r['Cast']), 0)}  [{r.get('Cast Flag')}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
