"""compare calibrated samples with zarr stores."""
import hashlib
import json
import tomllib
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

from _common import ROOT, parser, write_run
from rca_sal.pipeline import DATA_ROLES

EPOCH = pd.Timestamp("1900-01-01")
FILL = -9e6
MATCHES = {"nutnr_nc": [("salinity_corrected_nitrate", "salinity_corrected_nitrate"), ("sea_water_practical_salinity", "sea_water_practical_salinity")],
           "profiler_nc": [("sea_water_practical_salinity", "sea_water_practical_salinity")],
           "dofsta_nc": [("corrected_dissolved_oxygen", "corrected_dissolved_oxygen")],
           "oxygen_zarr": [("corrected_dissolved_oxygen", "corrected_dissolved_oxygen")]}
MATCHES |= {"nitrate_zarr": MATCHES["nutnr_nc"], "salinity_zarr": MATCHES["profiler_nc"]}


def package_config() -> dict:
    return tomllib.loads((ROOT / "config" / "package.toml").read_text(encoding="utf8"))


def open_store(cube: dict, name: str):
    import zarr
    return zarr.open_group(f"s3://{cube['bucket']}/{name}", mode="r", storage_options={"anon": True})


def to_time(seconds) -> pd.DatetimeIndex:
    return EPOCH + pd.to_timedelta(np.asarray(seconds), unit="s")


def clean(x) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    return np.where(x < FILL, np.nan, x)


def input_files(out: Path) -> dict:
    """sensor files per site and role."""
    files: dict = {}
    for p in sorted(out.glob("20*/**/calibration_record.json")):
        rec = json.loads(p.read_text(encoding="utf8"))
        for u in rec["prov:wasGeneratedBy"]["prov:used"]:
            if (role := u.get("rca:role")) in MATCHES:
                files.setdefault(rec["rca:site"], {}).setdefault(role, {}).setdefault(u["contentUrl"], []).append(p.parent.relative_to(out).as_posix())
    return files


class FileMatch:
    """one input file against the store."""

    def __init__(self, path: str, role: str, runs: list[str]):
        with xr.open_dataset(ROOT / path, decode_times=False) as d:
            self.t, self.dep = d["time"].values, d["deployment"].values
            self.values = {c: clean(d[v].values) for v, c in MATCHES[role]}
        self.path, self.runs, self.found, self.same_dep, self.compared = path, runs, 0, 0, 0
        self.worst, self.nan = {c: 0.0 for c in self.values}, 0

    def add(self, t, dep, column) -> None:
        if not len(t) or not len(self.t) or t[-1] < self.t[0] or t[0] > self.t[-1]:
            return
        i = np.searchsorted(t, self.t).clip(1, len(t) - 1)
        i = np.where(np.abs(t[i - 1] - self.t) < np.abs(t[i] - self.t), i - 1, i)
        ok = np.abs(t[i] - self.t) < 0.01
        self.found += int(ok.sum())
        self.same_dep += int((dep[i[ok]] == self.dep[ok]).sum())
        for c, mine in self.values.items():
            a, b = clean(column(c))[i[ok]], mine[ok]
            self.nan += int((np.isfinite(a) != np.isfinite(b)).sum())
            d = np.abs(a - b)[np.isfinite(a) & np.isfinite(b)]
            self.compared += d.size
            self.worst[c] = max(self.worst[c], float(d.max()) if d.size else 0.0)

    def rows(self, store: str) -> list[dict]:
        return [{"runs": " ".join(self.runs), "file": self.path, "store": store, "variable": c, "n_file_samples": len(self.t), "n_in_store": self.found,
                 "n_same_deployment": self.same_dep, "n_missing_value_mismatch": self.nan, "max_abs_difference": w} for c, w in self.worst.items()]


def scan(cube: dict, name: str, files: list[FileMatch], deep: dict | None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """read a store chunk by chunk."""
    g = open_store(cube, name)
    n, size = g["time"].shape[0], g["time"].chunks[0]
    dep_all, limits, medians = g["deployment"][:], [], []
    for k in range((n - 1) // size + 1):
        sl = slice(k * size, min((k + 1) * size, n))
        cache: dict = {}
        column = lambda c: cache.setdefault(c, g[c][sl])  # noqa: E731
        t, dep = g["time"][sl], dep_all[sl]
        for d in np.unique(dep):
            w = np.flatnonzero(dep == d)
            limits.append((int(d), t[w].min(), t[w].max(), len(w)))
        for f in files:
            f.add(t, dep, column)
        if deep:
            p = clean(column("sea_water_pressure"))
            i = np.flatnonzero((p > deep["pressure_dbar"][0]) & (p < deep["pressure_dbar"][1]))
            x = pd.DataFrame({"deployment": dep[i], "block": (t[i] // (60 * deep["sample_min"])).astype("int64"),
                              "temperature": clean(column("sea_water_temperature"))[i], "salinity": clean(column("sea_water_practical_salinity"))[i]})
            medians.append(x.groupby(["deployment", "block"]).median().reset_index())
        print(f"{name[:27]} chunk {k + 1}/{(n - 1) // size + 1}", flush=True)
    lim = pd.DataFrame(limits, columns=["deployment", "first", "last", "n_samples"]).groupby("deployment").agg({"first": "min", "last": "max", "n_samples": "sum"}).reset_index()
    for c in ("first", "last"):
        lim[c] = to_time(lim[c])
    return lim.assign(store=name), pd.concat(medians, ignore_index=True) if medians else pd.DataFrame()


def daily_anomaly(x: pd.DataFrame, deep: dict) -> pd.DataFrame:
    """daily salinity anomaly in deployment."""
    (t0, t1), (s0, s1) = deep["temperature_c"], deep["salinity_psu"]
    x = x[(x["temperature"] > t0) & (x["temperature"] < t1) & (x["salinity"] > s0) & (x["salinity"] < s1)].copy()
    x["bin"] = (x["temperature"] / deep["temperature_bin_c"]).round().astype(int)
    reference = x.groupby(["deployment", "bin"])["salinity"].median().unstack(0).median(axis=1)
    x["anomaly_psu"] = x["salinity"] - x["bin"].map(reference)
    x["day"] = to_time(x["block"] * 60 * deep["sample_min"]).floor("D")
    return x.groupby(["deployment", "day"])["anomaly_psu"].agg(["median", "size"]).reset_index().rename(columns={"median": "anomaly_psu", "size": "n_medians"})


def drops(daily: pd.DataFrame, deep: dict) -> pd.DataFrame:
    """conductivity drops of a site."""
    out = []
    for d, g in daily.groupby("deployment"):
        a = g.set_index("day")["anomaly_psu"]
        a = a - a.median()
        low = a.index[a < -deep["drop_daily_psu"]]
        for _, days in low.to_series().groupby((low.to_series().diff() > pd.Timedelta(days=deep["drop_max_gap_d"])).cumsum()):
            event = a[days.iloc[0]:days.iloc[-1]].median()
            if len(days) >= deep["drop_min_days"] and event <= -deep["drop_event_psu"]:
                out.append({"deployment": d, "start": days.iloc[0], "stop": days.iloc[-1] + pd.Timedelta(days=1), "n_days": len(days), "median_psu": event})
    return pd.DataFrame(out, columns=["deployment", "start", "stop", "n_days", "median_psu"])


def window_matches(saved: pd.DataFrame, files: dict) -> pd.DataFrame:
    """saved matches carried to identical zarr windows."""
    out, by_name = [], {(r["file"].rsplit("/", 1)[1], r["variable"]): r for r in saved.to_dict("records")}
    for roles in files.values():
        for role, paths in roles.items():
            for path, runs in paths.items():
                window = FileMatch(path, role, runs)
                for c in window.values:
                    old = by_name[(path.rsplit("/", 1)[1], c)]
                    diff = old["max_abs_difference"]
                    if old["file"] != path:
                        f = FileMatch(old["file"], role, runs)
                        same = len(f.t) == len(window.t) and np.abs(f.t - window.t).max() < 1e-5 and (f.dep == window.dep).all()
                        if not same or (np.isfinite(f.values[c]) != np.isfinite(window.values[c])).any():
                            raise ValueError(f"{path} does not hold the samples of {old['file']}")
                        diff = max(diff, float(np.nanmax(np.abs(f.values[c] - window.values[c]))))
                    out.append(old | {"runs": " ".join(runs), "file": path, "max_abs_difference": diff})
    return pd.DataFrame(out, columns=saved.columns)


def keep_scan(folder: Path, files: dict, started) -> pd.DataFrame:
    """new windows against the saved store scan."""
    tables = {n: pd.read_csv(folder / f"{n}.csv", float_precision="round_trip") for n in ("sample_match", "deployments", "deep_daily", "conductivity_drops")}
    old = json.loads((folder / "cube_check_record.json").read_text(encoding="utf8"))
    tables["sample_match"] = window_matches(tables["sample_match"], files)
    scanned = old.get("rca:storesScanned", old["dateCreated"])
    write_run(folder, "cube_check", tables, started, ["scripts/cube_check.py", "config/package.toml"], [],
              {"name": old["name"], "rca:storesScanned": scanned, "rca:stores": old["rca:stores"],
               "rca:note": f"The stores were scanned on {scanned[:10]}. Each Zarr window a run reads was then compared, sample by sample, with the OOINet file "
                           "that scan had matched to the store; max_abs_difference is the larger of the two."})
    return tables["sample_match"]


def main(argv=None) -> int:
    ap = parser(__doc__, ROOT / "outputs")
    ap.add_argument("--site", action="append", help="only these sites (a trial: pass another --check-dir)")
    ap.add_argument("--check-dir")
    ap.add_argument("--keep-scan", action="store_true", help="read no store: match the runs' Zarr windows through the saved scan")
    a = ap.parse_args(argv)
    started, pkg = datetime.now(timezone.utc), package_config()
    cube, deep, files = pkg["cube"], pkg["deep_check"], input_files(Path(a.out))
    if a.keep_scan:
        m = keep_scan(Path(a.check_dir or ROOT / pkg["check_dir"]), files, started)
        print(m.groupby("variable").agg({"file": "size", "n_file_samples": "sum", "n_in_store": "sum", "max_abs_difference": "max"}).to_string())
        return 0
    match, limits, daily, low, stores = [], [], [], [], []
    for kind, names in cube["stores"].items():
        for site, name in names.items():
            if a.site and site not in a.site:
                continue
            roles = DATA_ROLES["nitrate"] if kind == "nitrate" else DATA_ROLES["salinity"] + DATA_ROLES["oxygen"]
            mine = [FileMatch(p, r, runs) for r in roles for p, runs in files.get(site, {}).get(r, {}).items()]
            lim, med = scan(cube, name, mine, deep if kind == "ctd" else None)
            limits.append(lim)
            match += [r for f in mine for r in f.rows(name)]
            attrs = dict(open_store(cube, name).attrs)
            stores.append({"url": f"{cube['url']}/{name}", "title": attrs.get("title"), "history": attrs.get("history"),
                           "attributes_sha256": hashlib.sha256(json.dumps(attrs, sort_keys=True, default=str).encode()).hexdigest()})
            if kind == "ctd":
                d = daily_anomaly(med, deep)
                daily.append(d.assign(site=site))
                low.append(drops(d, deep).assign(site=site))
    tables = {"sample_match": pd.DataFrame(match), "deployments": pd.concat(limits), "deep_daily": pd.concat(daily), "conductivity_drops": pd.concat(low)}
    write_run(Path(a.check_dir or ROOT / pkg["check_dir"]), "cube_check", tables, started, ["scripts/cube_check.py", "config/package.toml"], [],
              {"name": "Calibrated samples against the served Zarr stores, and deep-water salinity by deployment", "rca:stores": stores})
    m = tables["sample_match"]
    print(m.groupby("variable")[["n_file_samples", "n_in_store", "n_same_deployment", "n_missing_value_mismatch"]].sum(), m.groupby("variable")["max_abs_difference"].max())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
