"""index the raw files the runs used."""
from __future__ import annotations

import json
import re
import tomllib
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

from _common import ROOT, parser, sha256_file

USAGE = """Writes outputs/raw_index.json: one entry per raw OOINet file a record names, with its
Zarr store, deployment, time window, sample count and value statistics. scripts/get_raw.py
pulls the same window from the store and compares against these numbers.
Run it where the raw files are (they are not in the public repository)."""

EPOCH = pd.Timestamp("1900-01-01")
NAME = re.compile(r"^deployment(\d{4})_(([A-Z0-9]{8})-([A-Z0-9]{5})-([0-9A-Z]{2})-([A-Z0-9]{6})(\d{3}))-streamed-(\w+?)_[\dT.]+-[\dT.]+\.nc$")


def load_raw_config() -> dict:
    return tomllib.loads((ROOT / "config" / "raw.toml").read_text(encoding="utf8"))


def iso(seconds: float) -> str:
    return (EPOCH + pd.Timedelta(seconds=float(seconds))).isoformat(timespec="milliseconds")


def clean(x, fill_below: float) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    return np.where(np.isfinite(x) & (x > fill_below), x, np.nan)


def stats(x: np.ndarray) -> dict:
    ok = x[np.isfinite(x)]
    return {"n": int(ok.size), **({"min": float(ok.min()), "max": float(ok.max()), "mean": float(ok.mean())} if ok.size else {})}


def walk(obj):
    """every dict in a record."""
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v)


def used_files(out: Path) -> dict:
    """raw files per record use."""
    found: dict = {}
    for p in sorted(out.rglob("*record.json")):
        if p.name == "cube_check_record.json":
            continue
        rel = p.parent.relative_to(out).as_posix()
        use = f"{rel}/salinity" if p.name == "calibration_record.json" and "/" not in rel else rel
        text = p.read_text(encoding="utf8")
        shas = {d["contentUrl"]: d.get("sha256") for d in walk(json.loads(text)) if isinstance(d.get("contentUrl"), str)}
        for url in set(re.findall(r'"(data/raw/ooinet/[^"]+\.nc)"', text)):
            e = found.setdefault(url, {"used_by": set(), "sha256": None})
            e["used_by"].add(use)
            e["sha256"] = e["sha256"] or shas.get(url)
    return {u: {**e, "used_by": sorted(e["used_by"])} for u, e in found.items()}


def zarr_windows(config: Path) -> dict:
    """ooinet files whose windows runs read."""
    from rca_sal.pipeline import load_config
    cfg, found = load_config(config), {}
    default = cfg["sites"]["default"]
    for year, base in cfg["years"].items():
        for site, run in ((default, base), *base.get("sites", {}).items()):
            for var, own in (("salinity", run), ("oxygen", run.get("oxygen", {})), ("nitrate", run.get("nitrate", {}))):
                nc = own.get("replaced_ooinet_files")
                for url in ([nc] if isinstance(nc, str) else nc or []):
                    found.setdefault(url, {"used_by": set(), "sha256": None})["used_by"].add(f"{year if site == default else f'{year}-{site}'}/{var}")
    return found


def entry(url: str, use: dict, cfg: dict) -> dict:
    m = NAME.match(url.rsplit("/", 1)[1])
    if not m:
        raise ValueError(f"not an OOINet file name: {url}")
    dep, ref, site, node, port, inst, num, kind = m.groups()
    stream = f"{ref}-streamed-{kind}"
    store, note = stream, None
    if kind in cfg.get("replace", {}):
        r = cfg["replace"][kind]
        store, note = f"{site}-{node}-{port}-{r['instrument']}{num}-streamed-{r['stream']}", r["why"]
    path = ROOT / url
    with xr.open_dataset(path, decode_times=False) as d:
        t, deps = d["time"].values.astype(float), d["deployment"].values
        variables = {v: stats(clean(d[v].values, cfg["fill_below"])) for v in cfg["variables"][kind] if v in d.variables}
    return {"file": path.name, "path": url, "sha256": use["sha256"] or sha256_file(path), "bytes": path.stat().st_size,
            "used_by": use["used_by"], "run_keys": sorted({u.split("/")[0] for u in use["used_by"] if re.match(r"^\d{4}", u)}),
            "site": site, "ref_des": ref, "instrument": inst, "stream": stream, "store": store, "store_note": note,
            "deployment": int(dep), "deployments_in_file": sorted(int(x) for x in np.unique(deps)),
            "t_first": float(t.min()), "t_last": float(t.max()), "first": iso(t.min()), "last": iso(t.max()), "year": int(iso(t.min())[:4]),
            "n_samples": int(t.size), "variables": variables}


def main(argv=None) -> int:
    ap = parser(USAGE)
    ap.add_argument("--outputs", default=str(ROOT / "outputs"))
    a = ap.parse_args(argv)
    cfg = load_raw_config()
    files = used_files(Path(a.outputs))
    for url, use in zarr_windows(Path(a.config)).items():
        e = files.setdefault(url, {"used_by": [], "sha256": None})
        e["used_by"] = sorted(set(e["used_by"]) | use["used_by"])
    missing = [u for u in files if not (ROOT / u).is_file()]
    if missing:
        print(f"{len(missing)} raw file(s) are not on this computer, e.g. {missing[0]}; run this where the raw data is.")
        return 2
    rows = []
    for i, (url, use) in enumerate(sorted(files.items()), 1):
        rows.append(entry(url, use, cfg))
        print(f"{i}/{len(files)} {rows[-1]['file'][:90]}", flush=True)
    out = ROOT / cfg["index"]
    doc = {"dateCreated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "description": "Raw OOINet files the runs name, with what is needed to pull and compare the same data from the OOI Zarr stores.",
           "store_url": f"https://{cfg['bucket']}.s3.us-west-2.amazonaws.com", "files": rows}
    out.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf8", newline="\n")
    print(f"{len(rows)} files -> {out.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
