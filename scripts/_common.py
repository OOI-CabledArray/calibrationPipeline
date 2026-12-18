"""shared paths and helpers for scripts."""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rca_sal import github_data, instruments, ooinet, windows  # noqa: E402
from rca_sal.lineage import sha256_file  # noqa: E402
from rca_sal.pipeline import load_config  # noqa: E402

RAW = ROOT / "data" / "raw" / "ooinet"


def parser(doc: str, out: Path | None = None) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(ROOT / "config" / "cruises.toml"))
    if out:
        ap.add_argument("--out", default=str(out))
    return ap


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def stamp(t) -> str:
    """time as ooinet takes it."""
    return pd.Timestamp(t).strftime(windows.FMT)


def read_json(path: Path) -> list:
    return json.loads(path.read_text(encoding="utf8")) if path.is_file() else []


def cruise_summaries(paths, last_year: int) -> list[str]:
    """discrete summary path per cruise."""
    out = []
    for folder in sorted({p.split("/")[1] for p in paths if p.startswith("CruiseData/Cabled-")}):
        stem = folder.rsplit("_", 1)[0]
        if int(re.search(r"_(\d{4})-\d{1,2}-\d{1,2}$", folder).group(1)) <= last_year:
            out += [p for p in (f"FinalSummaries/{stem}_Discrete_Summary.csv", f"CruiseData/{folder}/{stem}_Discrete_Summary.csv") if p in paths][:1]
    return out


def matched_samples(cfg: dict, last_year: int | None = None, rds: list[str] | None = None) -> tuple[pd.DataFrame, list]:
    """bottles paired with deployments."""
    par, sources = cfg["inventory"], github_data.sources_from_config(cfg, ROOT)
    summaries = [sources[None].fetch("github:" + p) for p in cruise_summaries(sources[None].tree(), last_year or par["last_year"])]
    tables = [sources["asset_management"].fetch(f"github[asset_management]:deployment/{s}_Deploy.csv") for s in par["sites"]]
    dep = instruments.read_deployments([pd.read_csv(f, low_memory=False) for f, _ in tables])
    bottles = pd.concat([pd.read_csv(f, low_memory=False, encoding_errors="replace") for f, _ in summaries], ignore_index=True)
    return instruments.match_samples(bottles, dep if rds is None else dep[dep["rd"].isin(rds)], par["max_distance_km"], par["max_distance_rov_km"],
                                     par["max_depth_difference_m"], par["max_gap_hours"]), summaries + tables


def request_missing(doc: str, argv, manifest: Path, plan, extra=None) -> int:
    """command line of plan scripts."""
    ap = parser(doc)
    ap.add_argument("--list", action="store_true", help="print the requests and whether each is already saved")
    ap.add_argument("--max", type=int, default=1, help="number of missing requests to make")
    ap.add_argument("--wait-min", type=float, default=30)
    if extra:
        ap.add_argument(extra[0], action="store_true")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    if extra and getattr(a, extra[0].strip("-")):
        return extra[1](cfg)
    w, done = plan(cfg), read_json(manifest)
    have = {(d["ref_des"], d["begin"], d["end"]) for d in done}
    w["saved"] = [(x.rd, x.begin, x.end) in have for x in w.itertuples()]
    if a.list:
        print(w.drop(columns=["method", "stream"]).to_string())
        print(f"{int(w['saved'].sum())} of {len(w)} saved")
        return 0
    for x in w[~w["saved"]].head(a.max).itertuples():
        got = ooinet.fetch(x.rd, x.method, x.stream, x.begin, x.end, RAW, a.wait_min * 60)
        entry = {"ref_des": x.rd, "method": x.method, "stream": x.stream, "begin": x.begin, "end": x.end, "stamp": got and got[0],
                 "folder": got and got[1].relative_to(ROOT).as_posix(), "saved_utc": now()}
        done.append(entry if got else {**entry, "result": "no data (HTTP 404)"})
        if got:
            print(f"  saved {got[1].relative_to(ROOT)}: " + ", ".join(f"{f.name[:40]} {f.stat().st_size:,} B" for f in sorted(got[1].glob("*.nc"))), flush=True)
        manifest.write_text(json.dumps(done, indent=2) + "\n", encoding="utf8")
    return 0


def request_windows(doc: str, argv, manifest: Path, section, bottles, value: str, last_year) -> int:
    """command line of window scripts."""
    ap = parser(doc)
    ap.add_argument("--list", action="store_true", help="print the windows; send nothing")
    ap.add_argument("--wait-min", type=float, default=60, help="how long to wait for each request")
    ap.add_argument("--limit", type=int, default=None, help="request at most this many windows")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    p, sources = section(cfg), github_data.sources_from_config(cfg, ROOT)
    casts = windows.casts(bottles(cfg, sources), p["max_depth_m"], value)
    win = windows.sensor_windows(casts[casts["cast_start_utc"].dt.year <= last_year(cfg)], windows.deployments(sources, p["reference_designators"]),
                                 p["half_window_h"], p["max_gap_days"])
    return windows.request(windows.merge_windows(win), manifest, p["stream"], RAW, ROOT, a.list, a.wait_min, a.limit)


def write_run(out: Path, name: str, tables: dict[str, pd.DataFrame], started: datetime, code: list[str], used, record: dict, **runtime) -> None:
    """write comparison tables and record."""
    out.mkdir(parents=True, exist_ok=True)
    for table, df in tables.items():
        df.to_csv(out / f"{table}.csv", index=False)
    record = {"dateCreated": now(), **record, "prov:wasGeneratedBy": windows.provenance(started, ROOT, [ROOT / c for c in code], used, **runtime),
              "rca:outputs": [{"name": f.name, "sha256": sha256_file(f)} for f in sorted(out.glob("*.csv"))]}
    (out / f"{name}_record.json").write_text(json.dumps(record, indent=2, default=str), encoding="utf8")
