"""list each cruise's github files."""
import re
from collections import Counter

from _common import ROOT, github_data, load_config, parser


def main(argv=None) -> int:
    cfg = load_config(parser(__doc__).parse_args(argv).config)
    src = github_data.sources_from_config(cfg, ROOT)[None]
    paths = list(src.tree())
    print(f"{src.repo} @ {src.commit()[:10]} (ref {src.ref}), {len(paths)} files\n")
    print(f"{'cruise':34} {'cnv':>4} {'btl':>4}  {'autosal data':12} {'cast log':9} {'sample log':10} {'winkler':8}")
    for c in sorted({p.split("/")[1] for p in paths if p.startswith("CruiseData/Cabled-")}):
        fs = [p for p in paths if p.startswith(f"CruiseData/{c}/")]
        ext = Counter(p.rsplit(".", 1)[-1].lower() for p in fs if "/CTD Data/" in p)
        top = [p for p in fs if p.count("/") == 2]
        has = lambda pat, pool=top: "yes" if any(re.search(pat, p, re.I) for p in pool) else "-"  # noqa: E731
        wink = sum(1 for p in fs if re.search(r"Winkler_calculations", p, re.I))
        print(f"{c:34} {ext['cnv']:>4} {ext['btl']:>4}  {has('Salinity_Sample_Data'):12} {has('DiscreteCastLogs'):9} "
              f"{has('Salinity_Sample_Log'):10} {wink or '-':>8}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
