"""sensor windows around cruise casts."""
from __future__ import annotations

import json
import os
import platform
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import instruments, ooi_qc, ooinet
from .lineage import sha256_file

FMT = "%Y-%m-%dT%H:%M:%S.000Z"


def deployments(sources: dict, ref_des) -> pd.DataFrame:
    """deployment rows of given instruments."""
    deps = []
    for site in sorted({r[:8] for r in ref_des}):
        d = pd.read_csv(sources["asset_management"].fetch(f"github[asset_management]:deployment/{site}_Deploy.csv")[0], low_memory=False)
        deps.append(d[d["Reference Designator"].isin(ref_des)])
    return pd.concat(deps, ignore_index=True)


def site_positions(deployments: pd.DataFrame) -> pd.DataFrame:
    """median position per reference designator."""
    return deployments.groupby("Reference Designator")[["lat", "lon"]].median()


def assign_site(rows: pd.DataFrame, positions: pd.DataFrame, max_km: float) -> pd.DataFrame:
    """nearest instrument within distance."""
    d = np.stack([instruments.distance_km(rows["latitude"].to_numpy(float), rows["longitude"].to_numpy(float), r.lat, r.lon)
                  for r in positions.itertuples()], axis=1)
    k = np.nanargmin(np.where(np.isfinite(d), d, np.inf), axis=1)
    near = d[np.arange(len(rows)), k]
    ref = np.where(near <= max_km, positions.index.to_numpy()[k], None)
    return rows.assign(ref_des=ref, site=[r[:8] if r else None for r in ref], distance_km=near)


def sensor_windows(cast_table: pd.DataFrame, deployments: pd.DataFrame, half_window_h: float, max_gap_days: float) -> pd.DataFrame:
    """sensor windows per cast."""
    dep = deployments.copy()
    dep["t0"] = pd.to_datetime(dep["startDateTime"], utc=True)
    dep["t1"] = pd.to_datetime(dep["stopDateTime"], utc=True)
    half, w, gap = pd.Timedelta(hours=half_window_h), pd.Timedelta(hours=2 * half_window_h), pd.Timedelta(days=max_gap_days)
    rows = []
    for c in cast_table.itertuples():
        t = c.cast_start_utc
        for rd, g in dep[dep["Reference Designator"].str.startswith(c.site)].groupby("Reference Designator"):
            base = dict(cruise=c.cruise, site=c.site, cast=c.cast, cast_start_utc=t, n_bottles=c.n_bottles, ref_des=rd)
            inw = g[(g["t0"] <= t) & (g["t1"].isna() | (g["t1"] >= t))]
            if len(inw):
                r = inw.iloc[0]
                rows.append({**base, "relation": "concurrent", "deployment": int(r["deploymentNumber"]),
                             "begin": max(t - half, r["t0"]), "end": t + half if pd.isna(r["t1"]) else min(t + half, r["t1"]),
                             "gap_h": 0.0})
                continue
            prev = g[g["t1"] < t].sort_values("t1").tail(1)
            nxt = g[g["t0"] > t].sort_values("t0").head(1)
            for rel, sel in (("previous_end", prev), ("next_start", nxt)):
                if sel.empty:
                    continue
                r = sel.iloc[0]
                edge = r["t1"] if rel == "previous_end" else r["t0"]
                if abs(edge - t) > gap:
                    continue
                b, e = (max(edge - w, r["t0"]), edge) if rel == "previous_end" else (edge, edge + w if pd.isna(r["t1"]) else min(edge + w, r["t1"]))
                rows.append({**base, "relation": rel, "deployment": int(r["deploymentNumber"]), "begin": b, "end": e,
                             "gap_h": round(abs((edge - t).total_seconds()) / 3600, 1)})
    return pd.DataFrame(rows)


def merge_windows(win: pd.DataFrame) -> pd.DataFrame:
    """merge overlapping windows."""
    w = win.assign(casts=win["cruise"] + "/" + win["cast"] + ":" + win["relation"])
    return instruments.merge_windows(w, ["ref_des", "deployment"], casts=list).sort_values("begin", ignore_index=True)


def casts(bottles: pd.DataFrame, max_depth_m: float, value: str) -> pd.DataFrame:
    """casts with bottles carrying value."""
    b = bottles[bottles["site"].notna() & bottles[value].notna() & (bottles["depth_m"] <= max_depth_m)]
    return (b.groupby(["cruise", "site", "cast"], as_index=False)
             .agg(cast_start_utc=("cast_start_utc", "min"), n_bottles=(value, "size")).sort_values("cast_start_utc", ignore_index=True))


def request(windows: pd.DataFrame, manifest: Path, stream: str, raw: Path, root: Path, list_only: bool, wait_min: float,
            limit: int | None = None) -> int:
    """print windows, request the unsaved."""
    done = json.loads(manifest.read_text(encoding="utf8")) if manifest.is_file() else []
    have = {(d["ref_des"], d["begin"], d["end"]) for d in done}
    key = lambda w: (w.ref_des, w.begin.strftime(FMT), w.end.strftime(FMT))  # noqa: E731
    todo = [w for w in windows.itertuples() if key(w) not in have]
    for w in windows.itertuples():
        print(f"{'ok' if key(w) in have else '  '} {w.ref_des} dep {w.deployment:>2}  {w.begin:%Y-%m-%d %H:%M} .. {w.end:%Y-%m-%d %H:%M}  {', '.join(w.casts)}")
    print(f"{len(windows)} windows, {len(todo)} to request")
    if list_only:
        return 0
    method, stream = stream.split("/", 1)
    for w in todo[:limit]:
        _, b, e = key(w)
        entry = {"ref_des": w.ref_des, "deployment": int(w.deployment), "method": method, "stream": stream, "begin": b, "end": e,
                 "casts": list(w.casts)}
        got = ooinet.fetch(w.ref_des, method, stream, b, e, raw, wait_min * 60)
        if got is None:
            entry |= {"request_dir": None, "result": "no data (OOINet HTTP 404)"}
        else:
            files = sorted(f.name for f in got[1].iterdir())
            entry |= {"request_dir": got[1].relative_to(root).as_posix(), "files": files}
            print(f"  saved {len(files)} files", flush=True)
        done.append(entry | {"saved_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        manifest.write_text(json.dumps(done, indent=2), encoding="utf8")
    return 0


def read_annotations(request_dir: Path, ref_des: str) -> tuple[list, list[Path]]:
    """annotations delivered with a request."""
    f = next(iter(request_dir.glob(f"{ref_des}*annotations.json")), None)
    return ([], []) if f is None else (ooi_qc.read_annotations(f), [f])


def window_row(i: int, e: dict, wb: pd.DataFrame) -> tuple[dict, dict]:
    """shared columns of window rows."""
    rels = dict(c.split(":") for c in e["casts"])
    return {"window_id": i, "ref_des": e["ref_des"], "deployment": e["deployment"], "begin": e["begin"], "end": e["end"],
            "casts": "; ".join(e["casts"]), "relation": "; ".join(sorted(set(rels.values()))), "request_dir": e.get("request_dir"),
            "cruise": wb["cruise"].iloc[0] if len(wb) else None, "site": e["ref_des"][:8],
            "cast_start_utc": wb["cast_start_utc"].min().isoformat() if len(wb) else None}, rels


def no_data_status(root: Path, e: dict) -> str:
    """status of a window without sensor file."""
    st = json.loads((root / e["request_dir"] / "status.json").read_text(encoding="utf8"))
    return "no data delivered: " + (next(iter(st.values()), {}).get("message", "no sensor file") if isinstance(st, dict) else "no sensor file")


def rel(root: Path, p) -> str:
    return Path(os.path.abspath(p)).relative_to(os.path.abspath(root)).as_posix()  # keep linked data folders


def provenance(started: datetime, root: Path, code: list[Path], used, **runtime) -> dict:
    """provenance of a run."""
    return {"prov:startedAtTime": started.isoformat(timespec="seconds"), "prov:endedAtTime": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "rca:codeFiles": [{"path": rel(root, p), "sha256": sha256_file(p)} for p in code],
            "rca:codeVersion": ooi_qc.code_version(root),
            "rca:runtime": {"python": platform.python_version(), "pandas": pd.__version__, "numpy": np.__version__, **runtime},
            "prov:used": [{"path": rel(root, p), "sha256": sha256_file(p), "size": Path(p).stat().st_size} for p in sorted(used, key=str)]}
