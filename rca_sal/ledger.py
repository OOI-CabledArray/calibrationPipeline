"""reviewed annotation decisions of rca-cicoes-cresst."""
from __future__ import annotations

import ast
import hashlib
import urllib.request
from pathlib import Path

import pandas as pd

from rca_sal.lineage import sha256_file

SALINITY = "sea_water_practical_salinity"
COLUMNS = ["id", "subsite", "decision", "parameters_affected", "parameters_source", "rationale", "decided_by", "status", "reviewed_by", "content_hash"]


def url(spec: dict) -> str:
    """raw file address at the pinned commit."""
    repo = spec["repository"].removeprefix("https://github.com/")
    return f"https://raw.githubusercontent.com/{repo}/{spec['commit']}/{spec['path']}"


def fetch(spec: dict, to: Path) -> str:
    """download the pinned ledger, check its hash."""
    with urllib.request.urlopen(url(spec), timeout=60) as r:
        data = r.read()
    got = hashlib.sha256(data).hexdigest()
    if got != spec["sha256"]:
        raise ValueError(f"ledger at {spec['commit'][:7]} has SHA-256 {got}, config/package.toml expects {spec['sha256']}")
    to.parent.mkdir(parents=True, exist_ok=True)
    to.write_bytes(data)
    return got


def load(spec: dict, path: Path) -> pd.DataFrame:
    """ledger rows by annotation id."""
    if not path.is_file():
        raise FileNotFoundError(f"{path.name} is missing: run scripts/fetch_annotations.py --only-ledger")
    if (got := sha256_file(path)) != spec["sha256"]:
        raise ValueError(f"{path.name} has SHA-256 {got}, config/package.toml expects {spec['sha256']}")
    led = pd.read_csv(path, dtype=str, keep_default_na=False)[COLUMNS]
    led["id"] = led["id"].astype(int)
    return led.set_index("id")


def content_hash(a: dict) -> str:
    """fingerprint as the ledger computes it."""
    # same fields and format as rca_cicoes_cresst.common.content_hash
    text = lambda x: "nan" if x is None else str(x)  # noqa: E731
    key = "|".join(text(a.get(c)) for c in ("subsite", "node", "sensor", "annotation", "qcFlag")) + f"|{sorted(a.get('parameters') or [])}"
    return hashlib.sha1(key.encode()).hexdigest()[:10]


def decide(a: dict, variable: str, spec: dict, led: pd.DataFrame, cfg: dict) -> dict:
    """whether an annotation limits a variable."""
    out = {"id": a["id"], "variable": variable, "limits": False, "source": "ledger", "ledger_decision": "", "edited_by_ooi": False, "note": ""}
    for o in cfg.get("overrides", []):
        if a["id"] in o["ids"] and variable in o["variables"]:
            row = led.loc[a["id"]] if a["id"] in led.index else None
            return {**out, "limits": o["decision"] == "mask", "source": "override", "note": o["reason"],
                    "ledger_decision": "" if row is None else row["decision"]}
    if a["id"] not in led.index:
        raise KeyError(f"OOI annotation {a['id']} is not in the ledger at {cfg['commit'][:7]}")
    row = led.loc[a["id"]]
    out |= {"ledger_decision": row["decision"], "edited_by_ooi": content_hash(a) != row["content_hash"]}
    if row["status"] != "applied":
        raise ValueError(f"OOI annotation {a['id']}: ledger decision is {row['status']}, not applied")
    if row["decision"] != "mask":
        return out
    params = set(ast.literal_eval(row["parameters_affected"]) if row["parameters_affected"] else [])
    if spec["zarr_variable"] not in params:
        return out
    # mask reaches variable only through salinity
    only_inherited = (row["parameters_source"].endswith("+inherited") and SALINITY in params and spec["zarr_variable"] != SALINITY
                      and bool(a.get("parameters")) and not set(a["parameters"]) & set(spec["parameter_ids"]))
    if only_inherited and variable not in cfg["inherit_from_salinity"]:
        return {**out, "note": "salinity mask, not inherited here"}
    return {**out, "limits": True, "note": "inherited from salinity" if only_inherited else ""}
