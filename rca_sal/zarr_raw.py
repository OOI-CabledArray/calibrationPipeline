"""raw windows from the ooi zarr stores."""
from __future__ import annotations

import json
import tomllib
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

EPOCH = pd.Timestamp("1900-01-01")
TOL = 1e-9                                               # relative, for statistics


def load_config(root: Path) -> dict:
    return tomllib.loads((root / "config" / "raw.toml").read_text(encoding="utf8"))


def load_index(root: Path, cfg: dict) -> list[dict]:
    p = root / cfg["index"]
    return json.loads(p.read_text(encoding="utf8"))["files"] if p.is_file() else []


def kind(row: dict) -> str:
    return row["stream"].split("-streamed-", 1)[1]


def select(rows: list[dict], sites=(), instruments=(), years=(), runs=()) -> list[dict]:
    """index rows matching every filter."""
    sites, instruments = {s.upper() for s in sites}, {i.upper() for i in instruments}
    years = {int(y) for y in years}
    def ok(r):
        return ((not sites or r["site"] in sites) and (not instruments or r["instrument"] in instruments)
                and (not years or r["year"] in years)
                and (not runs or any(u == q or u.startswith(q + "/") for q in runs for u in r["used_by"])))
    return [r for r in rows if ok(r)]


def out_path(root: Path, cfg: dict, row: dict) -> Path:
    return root / cfg["out_dir"] / row["site"] / row["instrument"] / row["file"]


def checks_path(root: Path, cfg: dict) -> Path:
    return root / cfg["out_dir"] / "checks.json"


def read_checks(root: Path, cfg: dict) -> dict:
    p = checks_path(root, cfg)
    return json.loads(p.read_text(encoding="utf8")) if p.is_file() else {}


def write_check(root: Path, cfg: dict, file: str, result: dict) -> None:
    p = checks_path(root, cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    allc = read_checks(root, cfg)
    allc[file] = result
    p.write_text(json.dumps(allc, indent=1, sort_keys=True) + "\n", encoding="utf8")


def clean(x, fill_below: float) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    return np.where(np.isfinite(x) & (x > fill_below), x, np.nan)


def stats(x: np.ndarray) -> dict:
    ok = x[np.isfinite(x)]
    return {"n": int(ok.size), **({"min": float(ok.min()), "max": float(ok.max()), "mean": float(ok.mean())} if ok.size else {})}


class Store:
    """one zarr store, time located by chunk."""

    def __init__(self, bucket: str, name: str, group=None):
        import zarr
        self.name, self.url = name, f"https://{bucket}.s3.us-west-2.amazonaws.com/{name}"
        self.g = group if group is not None else zarr.open_group(f"s3://{bucket}/{name}", mode="r", storage_options={"anon": True})
        t = self.g["time"]
        self.n, self.size = t.shape[0], t.chunks[0]
        self.nchunks = (self.n - 1) // self.size + 1
        self._t: dict = {}
        self.attrs = dict(self.g.attrs)
        self.keys = set(self.g.array_keys())

    def tchunk(self, k: int) -> np.ndarray:
        if k not in self._t:
            if len(self._t) >= 4:
                self._t.pop(next(iter(self._t)))
            self._t[k] = self.g["time"][k * self.size:min((k + 1) * self.size, self.n)]
        return self._t[k]

    def _chunk_of(self, t: float, first: bool) -> int:
        """chunk holding the window edge."""
        lo, hi = 0, self.nchunks - 1
        while lo < hi:
            mid = (lo + hi) // 2 if first else (lo + hi + 1) // 2
            c = self.tchunk(mid)
            if first:
                lo, hi = (mid + 1, hi) if c[-1] < t else (lo, mid)
            else:
                lo, hi = (mid, hi) if c[0] <= t else (lo, mid - 1)
        return lo

    def locate(self, t0: float, t1: float) -> tuple[int, int]:
        k0, k1 = self._chunk_of(t0, True), self._chunk_of(t1, False)
        i0 = k0 * self.size + int(np.searchsorted(self.tchunk(k0), t0, "left"))
        i1 = k1 * self.size + int(np.searchsorted(self.tchunk(k1), t1, "right"))
        return i0, max(i0, i1)

    def columns(self, row: dict, cfg: dict, every: bool) -> list[str]:
        if every:
            return sorted(k for k in self.keys if k != "time" and self.g[k].shape == (self.n,))
        extra = cfg.get("replace", {}).get(kind(row), {}).get("also_pull", []) if row.get("store_note") else []
        base = [v for v in dict.fromkeys([*cfg["variables"][kind(row)], *extra]) if v in self.keys]
        return ["deployment", *base, *[f"{v}_qartod_results" for v in base if f"{v}_qartod_results" in self.keys]]


def loose_for(cfg: dict, row: dict) -> dict | None:
    """tolerances for a close result."""
    return cfg.get("replace", {}).get(kind(row)) if row.get("store_note") else cfg.get("close")


def recheck(root: Path, cfg: dict, rows: list[dict]) -> list[dict]:
    """grade pulled windows again, no download."""
    checks, out = read_checks(root, cfg), []
    for row in rows:
        c = checks.get(row["file"])
        if c and "variables" in c:
            c["outcome"], c["detail"], c["largest_relative_difference"] = compare(row, c, loose_for(cfg, row))
            write_check(root, cfg, row["file"], c)
            out.append(c)
    return out


def compare(row: dict, got: dict, loose: dict | None = None) -> tuple[str, str, float]:
    """index statistics against the pulled window."""
    notes, worst, nworst = [], 0.0, abs(got["n_samples"] - row["n_samples"]) / max(1, row["n_samples"])
    if got["n_samples"] != row["n_samples"]:
        notes.append(f"samples {got['n_samples']:,} in the store vs {row['n_samples']:,} in the file")
    for v, want in row["variables"].items():
        have = got["variables"].get(v)
        if have is None:
            notes.append(f"{v} not in the store")
            continue
        for s in ("n", "min", "max", "mean"):
            a, b = have.get(s), want.get(s)
            if a is None or b is None:
                if a != b:
                    notes.append(f"{v} {s}: {a} vs {b}")
                    worst = np.inf
                continue
            rel = abs(a - b) / max(1.0, abs(b))
            if s == "n":
                nworst = max(nworst, rel)
            else:
                worst = max(worst, rel)
            if rel > TOL:
                notes.append(f"{v} {s}: {a:.6g} vs {b:.6g}")
    if not notes:
        return "same", "", worst
    close = loose and worst <= loose["tolerance"] and nworst <= loose["samples_tolerance"]
    return ("close" if close else "differs"), "; ".join(notes), worst


def pull(root: Path, cfg: dict, row: dict, store: Store, every: bool = False) -> dict:
    """write one window, return its check."""
    import xarray as xr
    i0, i1 = store.locate(row["t_first"] - 1e-6, row["t_last"] + 1e-6)
    cols = store.columns(row, cfg, every)
    t = store.g["time"][i0:i1]
    data = {c: store.g[c][i0:i1] for c in cols}
    keep = data["deployment"] == row["deployment"] if "deployment" in data else np.ones(t.size, bool)
    t = t[keep]
    variables = {v: stats(clean(data[v][keep], cfg["fill_below"])) for v in row["variables"] if v in data}
    got = {"n_samples": int(t.size), "variables": variables}
    outcome, detail, worst = compare(row, got, loose_for(cfg, row))
    ds = xr.Dataset({c: ("time", data[c][keep], {k: v for k, v in store.g[c].attrs.items() if not k.startswith("_")}) for c in cols},
                    coords={"time": ("time", (EPOCH + pd.to_timedelta(t, unit="s")).values)})
    pulled = datetime.now(timezone.utc).isoformat(timespec="seconds")
    ds.attrs = {"source": store.url, "source_title": str(store.attrs.get("title", "")), "source_history": str(store.attrs.get("history", "")),
                "pulled_utc": pulled, "replaces_file": row["file"], "replaces_sha256": row["sha256"], "deployment": row["deployment"],
                "note": row.get("store_note") or "", "check": outcome, "check_detail": detail,
                **{k: store.attrs[k] for k in ("geospatial_lat_min", "geospatial_lon_min") if k in store.attrs}}
    p = out_path(root, cfg, row)
    p.parent.mkdir(parents=True, exist_ok=True)
    # ooi time convention, as ooinet files
    time = {"units": "seconds since 1900-01-01 00:00:00", "dtype": "float64", "calendar": "gregorian"}
    ds.to_netcdf(p, engine="netcdf4", encoding={"time": time, **{c: {"zlib": True, "complevel": 4} for c in cols}})
    result = {"outcome": outcome, "detail": detail, "largest_relative_difference": worst, "n_samples": got["n_samples"],
              "variables": variables, "store": store.url, "store_history": str(store.attrs.get("history", "")), "pulled_utc": pulled,
              "path": (p.relative_to(root) if p.is_relative_to(root) else p).as_posix(), "bytes": p.stat().st_size}
    write_check(root, cfg, row["file"], result)
    return result


def pull_many(root: Path, cfg: dict, rows: list[dict], every: bool = False, force: bool = False, report=print) -> list[dict]:
    """pull rows by store, in time order."""
    out, done = [], read_checks(root, cfg)
    for name, group in pd.DataFrame(rows).groupby("store", sort=True) if rows else []:
        store = None
        for row in sorted((rows[i] for i in group.index), key=lambda r: r["t_first"]):
            if not force and row["file"] in done and out_path(root, cfg, row).is_file():
                report(f"have  {row['file']}")
                out.append(done[row["file"]])
                continue
            try:
                store = store or Store(cfg["bucket"], name)
                res = pull(root, cfg, row, store, every)
            except Exception as e:                       # store missing or unreadable
                res = {"outcome": "not pulled", "detail": f"{type(e).__name__}: {e}"}
                write_check(root, cfg, row["file"], res)
            report(f"{res['outcome']:<10} {row['file']}" + (f"  ({res['detail']})" if res.get("detail") else ""))
            out.append(res)
    return out
