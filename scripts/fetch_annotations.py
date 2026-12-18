"""save annotations of package instruments."""
import json
import tomllib
import urllib.parse

import pandas as pd

from _common import ROOT, load_config, now, parser
from rca_sal import ooinet

URL = "https://ooinet.oceanobservatories.org/api/m2m/12580/anno/find?"


def main(argv=None) -> int:
    cfg = load_config(parser(__doc__).parse_args(argv).config)
    pkg = tomllib.loads((ROOT / "config" / "package.toml").read_text(encoding="utf8"))
    begin, end = (int(t.timestamp() * 1000) for t in (pd.Timestamp("2014-01-01", tz="UTC"), pd.Timestamp.now(tz="UTC")))
    out = {}
    for site in (s for s in cfg["sites"].values() if isinstance(s, dict)):
        for key in ("profiler", "oxygen", "nitrate"):
            rd = site[f"{key}_reference_designator"]
            query = urllib.parse.urlencode({"refdes": rd, "beginDT": begin, "endDT": end})
            found = json.loads(ooinet._get(URL + query, auth=True, timeout=120))
            out[rd] = [{k: v for k, v in a.items() if k != "source"} for a in found]
            print(f"{rd}: {len(out[rd])} annotations", flush=True)
    path = ROOT / pkg["annotations"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"source": URL.split("?")[0], "retrieved_utc": now(), "annotations": out}, indent=1), encoding="utf8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
