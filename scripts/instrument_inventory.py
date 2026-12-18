"""list instruments with bottle samples."""
import json
from pathlib import Path

import pandas as pd

from _common import ROOT, load_config, matched_samples, now, parser, sha256_file
from rca_sal import instruments, ooi_qc, ooinet


def main(argv=None) -> int:
    ap = parser(__doc__, ROOT / "outputs")
    ap.add_argument("--streams", action="store_true", help="also list the OOINet streams and time coverage of each instrument")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    matches, files = matched_samples(cfg)
    inv = instruments.inventory(matches)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    inv.to_csv(out / "instrument_inventory.csv", index=False, float_format="%.3f")
    record = {"generated": now(), "codeVersion": ooi_qc.code_version(ROOT),
              "parameters": cfg["inventory"], "rows": len(inv),
              "inputs": [{"url": i.url, "repo": i.repo, "commit": i.commit, "gitBlob": i.blob_sha, "bytes": i.size,
                          "sha256": sha256_file(p)} for p, i in files]}
    (out / "instrument_inventory.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf8")

    show = inv.groupby(["reference_designator", "placement", "timing"]).agg(
        cruises=("cruise", "nunique"), bottles=("bottles_niskin_ok", "sum"),
        sal_accepted=("salinity_accepted", "sum"), sal_unflagged=("salinity_unflagged", "sum"),
        o2_accepted=("oxygen_accepted", "sum"), o2_unflagged=("oxygen_unflagged", "sum"),
        first=("year", "min"), last=("year", "max")).reset_index()
    print(show.to_string(index=False))
    print(f"\n{len(inv)} instrument-cruise rows -> {out / 'instrument_inventory.csv'}")
    if a.streams:
        queried = now()
        found = {rd: ooinet.stream_times(rd) for rd in sorted(inv["reference_designator"].unique())}
        names = {rd: ooinet.stream_parameters(rd) for rd in found}
        pick = lambda rd, stream, word: ";".join(k for k in names[rd].get(stream, []) if word in k)  # noqa: E731
        rows = [{"reference_designator": rd, "method": s["method"], "stream": s["stream"], "records": s["count"], "first_record": s["beginTime"],
                 "last_record": s["endTime"], "salinity_parameters": pick(rd, s["stream"], "salinity"),
                 "oxygen_parameters": pick(rd, s["stream"], "oxygen"), "queried": queried} for rd, streams in found.items() for s in streams]
        rows += [{"reference_designator": rd, "queried": queried} for rd, streams in found.items() if not streams]
        pd.DataFrame(rows).to_csv(out / "instrument_streams.csv", index=False)
        print(f"{sum(bool(v) for v in found.values())} instruments with streams, {sum(not v for v in found.values())} not in OOINet "
              f"-> {out / 'instrument_streams.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
