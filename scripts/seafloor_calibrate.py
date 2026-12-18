"""seafloor ctd salinity and oxygen calibration."""
import json
from pathlib import Path

import pandas as pd

from _common import ROOT, load_config, matched_samples, now, parser, read_json, sha256_file, windows
from fetch_seafloor import MANIFEST
from rca_sal import ooi_qc, seafloor


def main(argv=None) -> int:
    a = parser(__doc__, ROOT / "outputs" / "seafloor").parse_args(argv)
    cfg = load_config(a.config)
    sf = cfg["seafloor"]
    matches, read = matched_samples(cfg, rds=sf["instruments"])
    files = [{"url": info.url, "commit": info.commit, "sha256": sha256_file(local)} for local, info in read]
    bottles = seafloor.bottle_table(matches)
    half = pd.Timedelta(minutes=sf["half_window_min"])
    parts = []
    for r in read_json(MANIFEST):
        if not r["folder"]:
            continue
        folder = ROOT / r["folder"]
        nc = next(f for f in sorted(folder.glob("*.nc")) if r["ref_des"] in f.name)
        ann, _ = windows.read_annotations(folder, r["ref_des"])
        b = bottles[(bottles["rd"] == r["ref_des"]) & (bottles["time"] >= pd.Timestamp(r["begin"])) & (bottles["time"] <= pd.Timestamp(r["end"]))]
        if b.empty:
            continue
        values = seafloor.window_values(seafloor.read_instrument(nc), b["time"], half, ann, r["ref_des"])
        parts.append(seafloor.compare(b, values).assign(request=r["stamp"]))
        files.append({"url": r["folder"] + "/" + nc.name, "sha256": sha256_file(nc)})
    table = pd.concat(parts, ignore_index=True)
    used = table[table["n_samples"] > 0]
    summary = seafloor.deployment_summary(used)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    table.to_csv(out / "bottle_comparison.csv", index=False, float_format="%.6g")
    summary.to_csv(out / "deployment_summary.csv", index=False, float_format="%.6g")
    record = {"generated": now(), "codeVersion": ooi_qc.code_version(ROOT),
              "parameters": {**cfg["inventory"], **sf}, "inputs": files}
    (out / "record.json").write_text(json.dumps(record, indent=2, default=str) + "\n", encoding="utf8")
    pd.set_option("display.width", 250)
    print(summary.drop(columns=["first_bottle", "last_bottle"]).to_string(index=False))
    print(f"\n{len(used)} bottle comparisons with instrument data, {len(table) - len(used)} without, {len(bottles)} bottles in total -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
