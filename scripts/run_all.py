"""run every configured run."""
import sys

import deployments as summary_script
import run_year
from _common import ROOT, load_config, parser
from rca_sal.deployments import runs


def main(argv=None) -> int:
    a = parser(__doc__, ROOT / "outputs").parse_args(argv)
    failed = []
    for year, site, variable in runs(load_config(a.config)):
        args = ["--year", year, "--variable", variable, "--config", a.config, "--out", a.out] + (["--site", site] if site else [])
        try:
            code = run_year.main(args)
        except Exception as e:                       # noqa: BLE001 - reported, the remaining runs continue
            print(f"{year} {site or ''} {variable}: {type(e).__name__}: {e}", file=sys.stderr)
            code = 1
        if code:
            failed.append((year, site, variable, code))
    summary_script.main(["--config", a.config, "--out", a.out])
    for year, site, variable, code in failed:
        print(f"FAILED ({code}): {year} {site or 'default site'} {variable}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
