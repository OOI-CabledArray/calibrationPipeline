"""salinity calibration of one run."""
from __future__ import annotations

import json
import os
import platform
import re
import tomllib
import uuid
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import bottle_check as bc
from . import calibrate as cal
from . import correction, discrete, github_data, ooi_qc, profile_index, profiler, seabird
from .lineage import SourceFile, source_file, sha256_file

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONTEXT = {"@vocab": "https://schema.org/", "prov": "http://www.w3.org/ns/prov#", "rca": "urn:rca-salinity:term/"}
SENSORS = {"sal00": ("Sal00", "C0S/m", "T090C", "PrDM", "primary (sal00)"),           # ship ctd sensor to btl columns
           "sal11": ("Sal11", "C1S/m", "T190C", "PrDM", "secondary (sal11)")}


class MissingInputError(FileNotFoundError):
    def __init__(self, missing: list[dict]):
        self.missing = missing
        super().__init__("missing input file(s): " + "; ".join(f"{m['role']}: {m['path']}" for m in missing))


# ----------------------------------------------------------------------------------------------
def load_config(path: str | Path) -> dict:
    """load config toml with completed runs."""
    with open(path, "rb") as f:
        return json.load(f) if str(path).lower().endswith(".json") else _complete(tomllib.load(f))


def _complete(cfg: dict) -> dict:
    """derived keys of a run."""
    common, sites = cfg.pop("variant_defaults"), cfg["sites"]
    for year, base in cfg["years"].items():
        base |= {k: base.get(k, sites[sites["default"]][k]) for k in ("profiler_reference_designator", "profiler_stream")}
        base["inputs"].setdefault("discrete_summary_csv", cfg["github"]["discrete_summary"].format(**base))
        for site, run in ((sites["default"], base), *base.get("sites", {}).items()):
            for var, t in (("salinity", run), *((v, run[v]) for v in ("oxygen", "nitrate") if v in run)):
                inp = t["inputs"]
                if cnv := inp.get("reference_cnv"):
                    index = "github[profile_indices]:" + cfg["profile_index"]["file"].format(site=site, year=year)
                    inp = {**inp, "reference_btl": cnv.removesuffix(".cnv") + ".btl", "profile_index_csv": index, **inp}
                zarr_role, nc_role = DATA_ROLES[var]
                if nc := inp.get(nc_role):
                    inp = zarr_source(inp, var, cfg["parameters"]["profiler_data"])
                if nc:
                    files = nc if isinstance(nc, list) else [nc]
                    folders = list(dict.fromkeys(f.rsplit("/", 1)[0] for f in files))
                    name = re.sub(r"_[\dT.]+-[\dT.]+\.nc$", "", files[0].rsplit("/", 1)[1])            # ooinet file name pattern
                    notes = [f"{d}/{name.split('_', 1)[1]}_annotations.json" for d in folders]
                    t["ooinet_request_dir"] = folders[0]
                    if folders[1:]:
                        t["ooinet_more_request_dirs"] = folders[1:]
                    inp = {**inp, "ooinet_status": f"{folders[0]}/status.json", "ooinet_annotations": notes if folders[1:] else notes[0],
                           "ooinet_provenance": f"{folders[0]}/{name}_aggregate_provenance.json", **inp}
                    if zarr_role in inp:
                        t["replaced_ooinet_files"] = inp.pop(nc_role)
                t["inputs"] = inp
                if "variants" in t:
                    t["variants"] = [common[var] | {k: x for by in ("select", "match", "bottles") for k, x in common.get(v.get(by), {}).items()} | v
                                     for v in t["variants"]]
    return cfg


# zarr window role, then ooinet file role
DATA_ROLES = {"salinity": ("salinity_zarr", "profiler_nc"), "oxygen": ("oxygen_zarr", "dofsta_nc"), "nitrate": ("nitrate_zarr", "nutnr_nc")}


def data_role(inputs: dict, var: str) -> str:
    """configured sensor data role of variable."""
    return next((r for r in DATA_ROLES[var] if r in inputs), DATA_ROLES[var][-1])


def zarr_source(inp: dict, var: str, par: dict) -> dict:
    """zarr windows in place of ooinet files."""
    zarr_role, nc_role = DATA_ROLES[var]
    if par.get("source", "ooinet") == "ooinet" or zarr_role in inp:
        return inp
    nc = inp[nc_role]
    # same layout as rca_sal.zarr_raw.out_path
    names = [f.rsplit("/", 1)[1] for f in (nc if isinstance(nc, list) else [nc])]
    parts = [re.match(r"deployment\d+_([A-Z0-9]{8})-\w+-\w+-([A-Z]+)\d+-", n) for n in names]
    zarr = [f"{par['zarr_dir']}/{m[1]}/{m[2]}/{n}" for m, n in zip(parts, names)]
    return {**inp, zarr_role: zarr if isinstance(nc, list) else zarr[0]}


def qartod_note(n_qartod: int, what: str, q: dict, var: str) -> dict:
    """caveat for samples dropped by qartod."""
    return flag("caveat", "qartod_fail", f"{n_qartod} {what} sample(s) flagged fail by OOI QARTOD (IOOS flag {q['fail']}) in {', '.join(q[var])} were not used; suspect samples are used.")


def flag(severity: str, code: str, text: str, **more) -> dict:
    """one entry of rca:flags."""
    return {"severity": severity, "code": code, "text": text, **more}


def cruise_meta(ycfg: dict) -> dict:
    return {k: ycfg.get(k) for k in ("cruise", "ship_cruise_id", "vessel", "cast")}


def _resolve(p: str | Path, root: Path) -> Path:
    p = Path(p)
    return p if p.is_absolute() else (root / p)


def input_path(inputs: dict, root: Path):
    """local path or paths of a role."""
    return lambda role: [_resolve(x, root) for x in inputs[role]] if isinstance(inputs[role], list) else _resolve(inputs[role], root)


def annotations_of(inputs: dict, P) -> list:
    """ooi annotations of the run's requests."""
    if "ooinet_annotations" not in inputs:
        return []
    files = P("ooinet_annotations")
    every = [a for f in (files if isinstance(files, list) else [files]) for a in ooi_qc.read_annotations(f)]
    return [a for i, a in enumerate(every) if a not in every[:i]]


def ctd_cast_times(hdr: dict, btl: pd.DataFrame) -> dict:
    """cast start, last bottle and times."""
    start, end = hdr["nmea_utc"], btl["time_utc"].max()
    return {"cast_start_utc": start, "last_bottle_closure_utc": end, "cast_time_utc": start + (end - start) / 2,
            "definition": "cast_time = midpoint of NMEA cast start (.cnv header) and the last bottle closure (.btl)"}


SALINITY_REQUIRED = OXYGEN_REQUIRED = ("reference_cnv", "reference_btl")            # and one data role
OXYGEN_BOTTLE_ROLES = ("discrete_summary_csv", "winkler_xls")    # discrete summary or lab workbook
SALINITY_BOTTLE_SOURCES = (("autosal_xlsx", "cast_log_xlsm"), ("discrete_summary_csv",))    # lab workbooks or discrete summary


def salinity_bottle_roles(inputs: dict) -> tuple[str, ...]:
    """input roles of the bottle source."""
    workbooks, summary = SALINITY_BOTTLE_SOURCES
    return summary if not any(r in inputs for r in workbooks) and all(r in inputs for r in summary) else workbooks


def year_variants(cfg: dict, own: list | None, window, oxygen: bool = False, index: bool = False, workbook: bool = True) -> list[dict]:
    """run variants, else template year's."""
    if own is None:
        tpl = cfg["years"][cfg["upload"]["template_year"]]
        own = (tpl["oxygen"] if oxygen else tpl)["variants"]
    out = []
    for v in own:
        if (v.get("window") and not window) or (v.get("needs_workbook") and not workbook):
            continue
        if v.get("needs_profile_index") and not index:
            if not v.get("without_index"):
                continue
            v = {k: x for k, x in v.items() if k != "needs_profile_index"} | {
                "select": v["without_index"], "description": v["description"] + " (no profile index: upcasts found in the profiler data)"}
        out.append(v)
    return out


SHARED_INPUT_ROLES = ("autosal_xlsx", "cast_log_xlsm", "discrete_summary_csv")    # one file per cruise, shared
SHARED_YEAR_KEYS = ("cruise", "ship_cruise_id", "vessel")


def default_site(cfg: dict) -> str | None:
    return cfg.get("sites", {}).get("default")


def run_key(cfg: dict, year, site: str | None = None) -> str:
    """folder key of a run."""
    return str(year) if site in (None, default_site(cfg)) else f"{year}-{site}"


def site_year(cfg: dict, year, site: str | None = None) -> dict:
    """year config for one site."""
    base = cfg["years"][str(year)]
    if site in (None, default_site(cfg)):
        return {**base, "site": default_site(cfg)}
    sc = base.get("sites", {}).get(site)
    if sc is None:
        raise KeyError(f"year {year} has no [years.{year}.sites.{site}] entry in the config")
    st = cfg.get("sites", {}).get(site, {})
    inputs = {r: base["inputs"][r] for r in SHARED_INPUT_ROLES if r in base.get("inputs", {})} | sc.get("inputs", {})
    return {**{k: base[k] for k in SHARED_YEAR_KEYS if k in base},
            "profiler_reference_designator": st.get("profiler_reference_designator"), "profiler_stream": st.get("profiler_stream"),
            **{k: v for k, v in sc.items() if k != "inputs"}, "inputs": inputs, "site": site}


def require_roles(inputs: dict, roles) -> None:
    """unnamed input roles are missing."""
    absent = [{"role": r, "path": "(not configured for this year)"} for r in roles if r not in inputs]
    if absent:
        raise MissingInputError(absent)


def github_record(infos: dict, primary_repo: str | None = None) -> dict:
    """commit and files read per repository."""
    groups: dict[tuple, list] = {}
    for i in infos.values():
        groups.setdefault((i.repo, i.ref, i.commit), []).append(i)
    recs = [{"repo": r, "ref": ref, "commit": c,
             "files": [{"path": i.path, "blob_sha": i.blob_sha, "bytes": i.size, "url": i.url} for i in g]}
            for (r, ref, c), g in groups.items()]
    recs.sort(key=lambda r: r["repo"] != primary_repo)      # default repository first
    return {**recs[0], **({"additionalSources": recs[1:]} if len(recs) > 1 else {})}


def fingerprint_inputs(inputs: dict, root: Path, infos: dict) -> dict[str, list[SourceFile]]:
    """fingerprint every configured input."""
    missing, found, by_path = [], {}, {os.path.abspath(k): v for k, v in infos.items()}
    for role, val in inputs.items():
        for p in (val if isinstance(val, list) else [val]):
            rp = _resolve(p, root)
            if rp.is_file():
                info = by_path.get(os.path.abspath(rp))
                found.setdefault(role, []).append(source_file(rp, role, info.note() if info else ""))
            else:
                missing.append({"role": role, "path": str(p).replace("\\", "/")})          # path as written in the config
    if missing:
        raise MissingInputError(missing)
    return found


# ----------------------------------------------------------------------------------------------
def compare_nc_csv(nc: pd.DataFrame, csv: pd.DataFrame, computed=()) -> dict:
    """nc and csv values agree."""
    pad = pd.Timedelta(seconds=1)                     # csv times rounded to seconds
    nc = nc[(nc["time"] >= csv["time"].min() - pad) & (nc["time"] <= csv["time"].max() + pad)].reset_index(drop=True)
    out = {"n_rows_nc": int(len(nc)), "n_rows_csv": int(len(csv))}
    if len(nc) != len(csv):
        out["identical_within_tolerance"] = False
        return out
    out["max_abs_time_diff_s"] = float((nc["time"] - csv["time"]).abs().dt.total_seconds().max())
    cols = [c for c in ("depth_m", "pressure_dbar", "temperature_c", "conductivity_sm", "salinity_psu") if c not in computed]
    out["max_abs_diff"] = {c: float(np.nanmax(np.abs(nc[c].to_numpy(float) - csv[c].to_numpy(float)))) for c in cols}
    out["n_nan_mismatch"] = int(sum((nc[c].isna() != csv[c].isna()).sum() for c in cols))
    scale = max(float(np.nanmax(np.abs(nc[c].to_numpy(float)))) for c in cols)
    out["identical_within_tolerance"] = bool(
        out["n_nan_mismatch"] == 0 and out["max_abs_time_diff_s"] < 1e-3
        and max(out["max_abs_diff"].values()) <= 1e-9 * max(scale, 1.0))
    return out


def scan_workbook_years(path: Path, cruise_year: int) -> list[dict]:
    """workbook cells naming another year."""
    import openpyxl
    hits = []
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    for ws in wb:
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str):
                    yrs = {int(y) for y in re.findall(r"\b(20\d\d)\b", c.value)}
                    if yrs and cruise_year not in yrs:
                        hits.append({"sheet": ws.title, "cell": c.coordinate, "text": c.value})
    return hits


def _gradient_at(ref: pd.DataFrame, depth_col: str, sal_col: str, z: float, half: float = 2.5) -> float:
    zz, ss = ref[depth_col].to_numpy(float), ref[sal_col].to_numpy(float)
    ok = np.isfinite(zz) & np.isfinite(ss)
    o = np.argsort(zz[ok])
    a, b = np.interp([z - half, z + half], zz[ok][o], ss[ok][o])
    return float((b - a) / (2 * half))


def flagged_bottles(matched: pd.DataFrame, ok_niskin, ok_salinity_prefix: str) -> np.ndarray:
    """bottles the cruise marked unusable."""
    n, s = matched["niskin_flag"].astype("string"), matched["salinity_flag"].astype("string")
    bad = (n.notna() & ~n.isin(list(ok_niskin))) | (s.notna() & ~s.str.startswith(ok_salinity_prefix, na=False))
    return bad.fillna(False).to_numpy(bool)


def bottle_checks(btl, samples, autosal, ref_down, outlier_psu, ok_niskin=("No problems noted",), ok_salinity_prefix="Acceptable") -> tuple[pd.DataFrame, dict]:
    matched = bc.match_bottles(btl, samples, autosal)
    matched = matched.assign(excluded_by_flag=flagged_bottles(matched, ok_niskin, ok_salinity_prefix))
    rows, summ = [], {}
    for key, columns in SENSORS.items():
        d = bc.check(matched[~matched["excluded_by_flag"]], *columns).summary()
        t = bc.check(matched, *columns).table.copy()                        # all bottles, for display
        used = ~t["excluded_by_flag"]
        med = float(np.median(t.loc[used, "diff_psu"])) if used.any() else np.nan
        t["sensor"] = key
        t["ctd_sal_gradient_psu_per_m"] = [_gradient_at(ref_down, "depSM", key, z) for z in t["DepSM"]]
        t["outlier"] = ((t["diff_psu"] - med).abs() > outlier_psu) & used
        rows.append(t)
        keep = t[~t["outlier"] & used]                                      # flagged bottles left out, reported
        summ[key] = d | {"n_excluded_by_flag": int((~used).sum()), "n_outliers_flagged": int(t["outlier"].sum()), "without_outliers": None if keep.empty else {
            "n": int(len(keep)), "median_diff_psu": float(keep["diff_psu"].median()), "rmse_psu": float(np.sqrt(np.mean(keep["diff_psu"] ** 2)))}}
    tab = pd.concat(rows, ignore_index=True)
    keep_cols = ["sensor", "cast", "niskin", "sample_id", "bottle_id", "niskin_flag", "salinity_flag", "replicate_flag",
                 "target_depth_m", "time_utc", "PrDM", "DepSM", "T090C", "T190C", "Sal00", "Sal11",
                 "bottle_salinity", "ratio_2rt", "diff_psu", "bottle_cond_sm", "ctd_sal_gradient_psu_per_m", "excluded_by_flag", "outlier"]
    return tab[[c for c in keep_cols if c in tab.columns]], summ


# ----------------------------------------------------------------------------------------------
def first_upcasts(summ: pd.DataFrame, cast_start, n: int, min_span_m: float, max_window_h: float | None = None) -> list[int]:
    """first n upcasts after cast start."""
    after = summ[summ["start"] >= pd.Timestamp(cast_start)].sort_values("start")
    full = after[(after["depth_max"] - after["depth_min"]) >= min_span_m]
    if "sound" in full:
        full = full[full["sound"]]
    if len(full) < n:
        short = {int(k): round(float(r["depth_max"] - r["depth_min"]), 1) for k, r in after.iterrows() if k not in full.index}
        raise ValueError(f"only {len(full)} complete upcast(s) (span >= {min_span_m:g} m) start after the cast "
                         f"({pd.Timestamp(cast_start):%Y-%m-%d %H:%M} UTC) in the profiler data; {n} are needed"
                         + (f"; incomplete: {short} (span, m)" if short else "")
                         + ". Request more profiles (scripts/fetch_profiler.py --from-index).")
    full = full.iloc[:n]
    if max_window_h is not None:
        full = full[full["start"] - full["start"].iloc[0] <= pd.Timedelta(hours=max_window_h)]
    return [int(k) for k in full.index]


def _expand_variants(variants: list[dict], summ: pd.DataFrame) -> list[dict]:
    out = []
    for v in variants:
        if v["select"] != "each_upcast":
            out.append(v)
            continue
        for k in summ.index:
            out.append(v | {f: v[f].replace("{k}", str(int(k))) for f in ("id", "description")} | {"select": "upcasts_one", "upcast_id": int(k)})
    return out


def variant_samples(var: dict, prof, labelled, summ, cast: dict, window, refdes, annotations, what: str):
    """samples a variant selects."""
    sel, nearest, ids = var["select"].removeprefix("index_"), None, labelled["upcast_id"]
    if sel == "notebook_window_ascending":
        sub = prof
        if var.get("window"):
            if window is None:
                raise ValueError(f"variant {var['id']} wants the notebook window (notebook_window_utc) but none is configured")
            sub = prof[(prof["time"] >= window[0]) & (prof["time"] <= window[1])].reset_index(drop=True)
        sub = sub[profiler.ascending_mask(sub)]
    elif sel == "upcasts":
        sub = labelled[ids >= 0]
    elif sel in ("upcasts_one", "nearest_upcast"):
        nearest = var.get("upcast_id")
        if nearest is None:
            zero, t = pd.Timedelta(0), cast["cast_time_utc"]
            gap = (summ["start"] - t).clip(lower=zero) + (t - summ["end"]).clip(lower=zero)
            nearest = int(gap.sort_values(kind="stable").index[0])
        sub = labelled[ids == nearest]
    elif sel == "first_upcasts":
        sub = labelled[ids.isin(first_upcasts(summ, cast["cast_start_utc"], int(var["n_upcasts"]), float(var["min_span_m"]), var.get("max_window_h")))]
    else:
        raise ValueError(f"unknown selection {sel!r} in variant {var['id']}")
    if len(sub) == 0:
        raise ValueError(f"variant {var['id']} selected no {what} samples")
    sub, n_excluded = ooi_qc.drop_excluded(sub)
    if len(sub) == 0:
        raise ValueError(f"variant {var['id']} has no {what} samples left after dropping those inside exclusion annotations")
    return sub, nearest, n_excluded, ooi_qc.annotations_on_samples(annotations, refdes, sub["time"])


def settle_primary(variants: list[dict], rows: list[dict], unmatched: dict, spec: dict, iqr: str) -> list[dict]:
    """temperature match or depth stand-in."""
    v = next((v for v in variants if v["role"] == "primary"), None)
    if v is None or "if_unreliable" not in v:
        return []
    row = next((r for r in rows if r["variant_id"] == v["id"]), None)
    other = next(r for r in rows if r["variant_id"] == v["if_unreliable"])
    why = unmatched.get(v["id"])
    if row is not None:
        sd = row["upcast_sd"]
        why = "; ".join([f"the per-bin values have an IQR of {row[iqr]:.3f} (limit {spec['max_iqr']})"] * (row[iqr] > spec["max_iqr"])
                        + [f"the upcasts disagree with a standard deviation of {sd:.3f} (limit {spec['max_upcast_sd']})"] * bool(sd > spec["max_upcast_sd"]))
        if not why or row[iqr] <= other[iqr]:
            return []
        row["role"] = "temperature_matchup"
    other["role"] = "primary"
    return [flag("warning", "temperature_match_unreliable",
                 f"Matching by temperature is not reliable in this run: {why}. The same water below {spec['min_depth_m']:g} m matched by depth "
                 f"({other['variant_id']}) is the primary comparison instead.")]


# ----------------------------------------------------------------------------------------------
def annotation_flags(primary: dict) -> list[dict]:
    """flags for covering ooi annotations."""
    raw = primary.get("annotations_on_samples")
    out = []
    for a in json.loads(raw) if isinstance(raw, str) else []:
        bad = a["qc_flag"] in ("fail", "suspect", "not_operational") or a["exclusion_flag"]
        out.append(flag("warning" if bad else "info", "ooinet_annotation",
                        f"OOI annotation {a['id']} ({a['qc_flag']}{', exclusion flag set' if a['exclusion_flag'] else ''}; "
                        f"{a['start']} to {a['stop'] or 'open'}) covers {a['n_samples']} of the samples used: {a['annotation']}"))
    return out


def deployment_at(cfg: dict, root: Path, refdes: str | None, t) -> dict:
    """instrument deployment at time t."""
    if not refdes or "asset_management" not in cfg.get("github_sources", {}):
        return {"point": None, "reason": "no reference designator or deployment table configured"}
    name = f"deployment/{refdes[:8]}_Deploy.csv"
    try:
        local, info = github_data.sources_from_config(cfg, root)["asset_management"].fetch(f"github[asset_management]:{name}")
    except github_data.GitHubMissing:
        return {"point": None, "reason": f"{name} of asset-management is not available"}
    d = pd.read_csv(local, low_memory=False)
    d = d[d["Reference Designator"] == refdes]
    t0, t1 = (pd.to_datetime(d[c], utc=True, format="ISO8601") for c in ("startDateTime", "stopDateTime"))
    t = pd.Timestamp(t)
    hit = (t0 <= t) & (t1.isna() | (t <= t1))
    if not hit.any():
        return {"point": None, "reason": f"no deployment of {refdes} at {t:%Y-%m-%d %H:%M} UTC in {name}"}
    k = hit[hit].index[0]
    since, left = (t - t0[k]).total_seconds() / 86400, None if pd.isna(t1[k]) else (t1[k] - t).total_seconds() / 86400
    return {"deployment": int(d.loc[k, "deploymentNumber"]), "point": "end" if left is not None and left < since and since > cfg["parameters"]["deployment_start_days"] else "start",
            "start_utc": t0[k], "stop_utc": None if left is None else t1[k], "days_since_start": since, "days_to_stop": left,
            "source": {"url": info.url, "blob_sha": info.blob_sha}}


def two_point(at: dict, value: dict, t2_reason: str) -> dict:
    """rca:twopoint of a record."""
    if at["point"] == "end":
        return {"T1": {"status": "missing", "reason": "the compared profiles are from the end of the deployment"}, "T2": value}
    return {"T1": value, "T2": {"status": "missing", "reason": t2_reason}}


def _clean(o):
    """json-safe python values."""
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (pd.Timestamp, datetime)):
        return pd.Timestamp(o).isoformat()
    if o is pd.NaT or o is pd.NA:
        return None
    return o


def repo_relative(p: str | Path) -> str | None:
    """repository path with forward slashes."""
    try:
        # abspath keeps linked data folders
        return Path(os.path.abspath(p)).relative_to(os.path.abspath(PROJECT_ROOT)).as_posix()
    except ValueError:
        return None


def _code_fingerprint(config_path: str | Path) -> list[dict]:
    """sha-256 of package, script and config."""
    files = [*sorted(Path(__file__).parent.glob("*.py")), Path(config_path), PROJECT_ROOT / "scripts" / "run_year.py"]
    return [{"path": repo_relative(f) or f"uploaded/{f.name}", "sha256": sha256_file(f), "role": "config" if f == Path(config_path) else "code"}
            for f in files if f.is_file()]


def _prov_file(sf: SourceFile, infos: dict) -> dict:
    """prov:used entry of an input."""
    info = next((v for k, v in infos.items() if os.path.abspath(k) == sf.path), None)
    return {"@type": ["MediaObject", "prov:Entity"], "name": sf.filename,
            "contentUrl": info.url if info else repo_relative(sf.path) or f"uploaded/{sf.role}/{sf.filename}",
            "sha256": sf.sha256, "contentSize": sf.size_bytes, "dateModified": sf.modified_utc, "rca:role": sf.role, "description": sf.note or None}


class Run:
    """start-up, shared steps and record."""

    def __init__(self, var: str, year: int, config_path: str | Path, out_root: str | Path, root: Path, site: str | None):
        self.started, self.var, self.year, self.config_path, self.root, self.flags = datetime.now(timezone.utc), var, year, config_path, root, []
        self.cfg = cfg = load_config(config_path)
        if str(year) not in cfg.get("years", {}):
            raise KeyError(f"year {year} is not in {config_path}")
        self.ycfg, self.par, key = site_year(cfg, year, site), cfg["parameters"], run_key(cfg, year, site)
        self.own = self.ycfg if var == "salinity" else self.ycfg.get(var)
        if self.own is None:
            raise KeyError(f"no {var} section for {key} in {config_path}")
        self.site, self.cast = cfg.get("sites", {}).get(self.ycfg.get("site"), {}), self.own.get("cast") or self.ycfg["cast"]
        self.refdes, self.stream = (self.ycfg.get(f"profiler_{k}") if var == "salinity" else self.site.get(f"{var}_{k}")
                                    for k in ("reference_designator", "stream"))
        self.kind = {"salinity": self.par, "oxygen": self.par.get("oxygen", {})}.get(var, {}).get("correction_kind", "additive")
        self.out = Path(out_root) / key / ("" if var == "salinity" else var)
        self.out.mkdir(parents=True, exist_ok=True)
        (self.out / "missing.json").unlink(missing_ok=True)                  # left by an earlier failed run

    def flag(self, *a, **more) -> None:
        self.flags.append(flag(*a, **more))

    def load(self, inputs: dict, required):
        """fetch and fingerprint github inputs."""
        require_roles(inputs, required)
        try:
            self.inputs, self.infos = github_data.resolve_inputs(github_data.sources_from_config(self.cfg, self.root), inputs)
        except github_data.GitHubMissing as e:
            raise MissingInputError(e.missing) from None
        self.files = fingerprint_inputs(self.inputs, self.root, self.infos)
        self.P = input_path(self.inputs, self.root)
        self.annotations = annotations_of(self.inputs, self.P)
        self.code = _code_fingerprint(self.config_path)
        key = {"year": self.year, "site": self.ycfg.get("site"), "var": self.var, "inputs": sorted(f.sha256 for fs in self.files.values() for f in fs),
               "code": sorted(c["sha256"] for c in self.code)}
        self.id = {"record_id": str(uuid.uuid5(uuid.NAMESPACE_URL, json.dumps(key))), "year": self.year}
        return self.P

    def sha(self, role: str) -> str:
        return ";".join(f.sha256 for f in self.files[role])

    def ooinet(self) -> dict:
        """ooinet request metadata."""
        folder, more = self.own.get("ooinet_request_dir"), self.own.get("ooinet_more_request_dirs")
        return {"request_folder": folder, "request_id": Path(folder).name if folder else "uploaded", "reference_designator": self.refdes,
                "stream": self.stream, **({"additional_request_folders": more} if more else {}), "deployment": self.ycfg.get("deployment"),
                "annotations": self.annotations, "status": json.loads(self.P("ooinet_status").read_text()) if "ooinet_status" in self.inputs else None,
                **({"crosscheck_request_folder": self.own.get("ooinet_crosscheck_request_dir")} if self.var == "salinity" else {})}

    def read_cast(self) -> tuple[pd.DataFrame, dict, pd.DataFrame]:
        """the reference cast."""
        (ctd, hdr), btl = seabird.read_cnv(self.P("reference_cnv")), seabird.read_btl(self.P("reference_btl"))
        self.cast_times = ctd_cast_times(hdr, btl)
        return ctd, hdr, btl

    def downcast(self, ctd: pd.DataFrame) -> pd.DataFrame:
        dc = self.par["ctd_downcast"]
        return seabird.downcast(ctd, "prDM", dc["min_pressure_dbar"], dc["heave_tolerance_dbar"])

    def index_upcasts(self, d: pd.DataFrame) -> dict | None:
        """samples labelled by profile index."""
        if "profile_index_csv" not in self.inputs:
            return None
        ix = profile_index.read_index(self.P("profile_index_csv"))
        lab = profile_index.label_by_index(d, ix)
        return {"labelled": lab, "summ": profiler.upcast_summary(lab), "index": ix}

    def run_variants(self, d, labelled, summ, pindex: dict | None, what: str, iqr: str, one, workbook: bool = True) -> tuple[list[dict], list[pd.DataFrame]]:
        """run one() for every variant."""
        w = self.window = self.own.get("notebook_window_utc")
        self.variants = year_variants(self.cfg, self.own.get("variants"), w, self.var == "oxygen", pindex is not None, workbook)
        done, self.unmatched = [], {}
        for v in _expand_variants(self.variants, summ):
            by_index = v["select"].startswith("index_")
            if by_index and pindex["summ"].empty:
                raise ValueError(f"variant {v['id']}: no profile of the official index overlaps the {what} data")
            lab, sm = (pindex["labelled"], pindex["summ"]) if by_index else (labelled, summ)
            try:
                done.append(one(v, variant_samples(v, d, lab, sm, self.cast_times, w and (pd.Timestamp(w["start"]), pd.Timestamp(w["end"])),
                                                   self.refdes, self.annotations, what)))
            except cal.NoMatch as e:
                self.unmatched[v["id"]] = str(e)
        rows = [x[0] for x in done]
        self.flags += settle_primary(self.variants, rows, self.unmatched, self.par["temperature_match"][self.var], iqr)
        self.flags += annotation_flags(next(r for r in rows if r["role"] == "primary"))
        return rows, [pd.concat([f for f in frames if f is not None], ignore_index=True) for frames in list(zip(*done))[1:]]

    def compare(self, var: dict, picked, ref: pd.DataFrame, depth_col: str, ref_col: str, value: str, cols: list[str], smooth: tuple):
        """bin one variant against the reference."""
        sub, nearest, n_excluded, on_samples = picked
        par, spec = self.par, self.par["temperature_match"][self.var]
        ext, by_t, per = bool(var.get("extrapolate_reference", par["extrapolate_reference"])), var.get("match") == "temperature", None
        binned = by_depth = cal.bin_and_smooth(sub["depth_m"], sub[cols], par["bin_size_m"], par["smooth_window_bins"], smooth)
        if by_t:
            binned, per = cal.match_by_temperature(sub, cols, value, ref[depth_col], ref[var["ref_temp_col"]], ref[ref_col], spec, self.kind, par["bin_size_m"])
        z, sensor = binned.index.to_numpy(float), binned[value].to_numpy()
        ref_at = binned["reference"].to_numpy() if by_t else cal.reference_at(z, ref[depth_col], ref[ref_col], ext)
        if not by_t and var.get("layer") == "deep":
            ref_at = np.where(z >= spec["min_depth_m"], ref_at, np.nan)
        res = cal.estimate_correction(binned, None, None, col=value, kind=self.kind, ref_at=ref_at)
        covered = cal.reference_at(z, ref[depth_col], ref[ref_col], False) if ext else ref_at
        ids = sorted(int(k) for k in sub["upcast_id"].unique() if k >= 0) if "upcast_id" in sub else None
        t1, cast_time = profiler.mean_time(sub["time"]), self.cast_times["cast_time_utc"]
        row = {"variant_id": var["id"], "role": var["role"], "description": var["description"], "selection": var["select"], "upcast_id": nearest,
               "n_upcasts": None if ids is None else len(ids), "upcast_ids": None if ids is None else ";".join(map(str, ids)),
               "match_by": var.get("match", "depth"), "layer": "deep" if by_t else var.get("layer", "all"),
               "upcast_sd": float(per.std(ddof=1)) if per is not None and len(per) > 1 else float("nan"), "reference_filter": var["ref"], "kind": self.kind,
               "n_annotation_excluded": n_excluded, "annotations_on_samples": json.dumps(on_samples) if on_samples else None, "reference_extrapolated": ext,
               "n_bins_outside_reference": int((np.isfinite(sensor) & ~np.isfinite(covered)).sum()),
               "n_bins": res.n_bins, "depth_min_m": res.depth_min_m, "depth_max_m": res.depth_max_m, "t1_mean_profiler_time_utc": t1.isoformat(),
               "sample_time_start_utc": sub["time"].min().isoformat(), "sample_time_end_utc": sub["time"].max().isoformat(),
               "t1_cast_time_utc": pd.Timestamp(cast_time).isoformat(), "mean_profiler_minus_cast_h": float((t1 - cast_time).total_seconds() / 3600)}
        series = pd.DataFrame({"variant_id": var["id"], "depth_bin_m": z, "n_samples": binned["n_samples"].to_numpy(), "raw": sensor,
                               "reference": np.where(np.isfinite(sensor), ref_at, np.nan), "temperature_c": binned["temperature_c"].to_numpy()})
        return row, series, res, binned, ref_at, by_depth

    def stamp(self, *roles: str) -> dict:
        """provenance columns of the tables."""
        return {**self.id, "ooinet_request_id": self.ooinet()["request_id"], **{f"{r}_sha256": self.sha(r) for r in roles if r in self.files},
                "config_sha256": next(c["sha256"] for c in self.code if c["role"] == "config")}

    def shared_body(self, summ: pd.DataFrame, pindex: dict | None, **index) -> dict:
        """record entries of salinity and oxygen."""
        return {"rca:cruise": cruise_meta({**self.ycfg, "cast": self.cast}) | self.cast_times, "rca:upcasts": summ.reset_index().to_dict("records"),
                **({"rca:profileIndex": {"n_profiles_in_data": int(len(pindex["summ"])), **index}} if pindex else {}),
                "rca:parameters": {"global": self.par, "variants": self.variants, "notebook_window_utc": self.window}, "rca:variantsNotMatched": self.unmatched}

    def points(self, rows: list[dict], **fields: str) -> dict:
        """rca:twopoint primary and its pair."""
        out = {"time_cast_utc": self.cast_times["cast_time_utc"]}
        for prefix, role in (("", "primary"), ("notebook_convention_", "regression")):
            r = next((r for r in rows if r["role"] == role), {})
            out |= {prefix + k: r.get(c) for k, c in {"variant": "variant_id", **fields, "time_mean_profiler_utc": "t1_mean_profiler_time_utc"}.items()}
        return out

    def write(self, title: str, variable: str, rows: list[dict], tables: dict[str, pd.DataFrame], at: dict, value: dict, body: dict,
              t2_reason: str = "no second cruise configured for this year; two-point interpolation not computed") -> dict:
        """write tables and the record."""
        for name, t in tables.items():
            t.to_csv(self.out / f"{name}.csv", index=False)
        if self.var != "nitrate":
            tables["calibration_table"].to_parquet(self.out / "calibration_table.parquet", index=False)
        now, where = (lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")), self.site.get("name") if self.var != "salinity" else None
        record = {
            "@context": CONTEXT, "@id": f"urn:uuid:{self.id['record_id']}", "@type": ["Dataset", "prov:Entity"],
            "name": f"{title}, {self.ycfg.get('cruise') or 'uploaded files'} {self.ycfg.get('ship_cruise_id') or ''} ({self.year})".replace("  ", " ")
                    + (f", {where}" if where else ""),
            "dateCreated": now(), "variableMeasured": variable, "rca:correctionKind": self.kind, "rca:site": self.ycfg.get("site"),
            "prov:wasGeneratedBy": {
                "@type": "prov:Activity", "prov:startedAtTime": self.started.isoformat(timespec="seconds"), "prov:endedAtTime": now(),
                "prov:wasAssociatedWith": {"@type": ["SoftwareApplication", "prov:SoftwareAgent"], "name": "rca_sal", "rca:codeFiles": self.code,
                                           "rca:codeVersion": ooi_qc.code_version(self.root),
                                           "rca:runtime": {"python": platform.python_version(), "pandas": pd.__version__, "numpy": np.__version__,
                                                           "platform": platform.platform()}},
                "prov:used": [_prov_file(f, self.infos) for fs in self.files.values() for f in fs]},
            "rca:ooinet": self.ooinet(),
            **({"rca:githubSource": github_record(self.infos, self.cfg.get("github", {}).get("repo"))} if self.infos else {}),
            **body, "rca:variants": rows, "rca:primaryVariant": next(r["variant_id"] for r in rows if r["role"] == "primary"), "rca:deployment": at,
            "rca:twoPoint": two_point(at, value, self.ycfg.get("t2_missing_reason", t2_reason)), "rca:flags": self.flags,
            "rca:outputs": [{"name": f.name, "sha256": sha256_file(f), "contentSize": f.stat().st_size}
                            for f in sorted(self.out.glob("*")) if f.is_file() and f.name != "calibration_record.json"]}
        (self.out / "calibration_record.json").write_text(json.dumps(_clean(record), indent=2, ensure_ascii=False, default=str), encoding="utf8")
        return record


def run_year(year: int, config_path: str | Path, out_root: str | Path, root: Path = PROJECT_ROOT, site: str | None = None) -> dict:
    run = Run("salinity", year, config_path, out_root, root, site)
    par, kind, inputs = run.par, run.kind, run.ycfg["inputs"]
    bottle_roles, spec = salinity_bottle_roles(inputs), par["temperature_match"]["salinity"]
    role = data_role(inputs, "salinity")
    P = run.load(inputs, (role, *SALINITY_REQUIRED, *bottle_roles))

    # --- profiler ---
    q = par["qartod"]
    prof = profiler.read_profiler(P(role), q["salinity"], q["fail"])
    if role == "salinity_zarr":
        run.flag("info", "salinity_from_zarr", "Profiler salinity, temperature and pressure are those of the public Zarr store the package applies to, over the "
                 "window of the OOINet CTDPFA file; depth is computed from pressure and the store's latitude, conductivity from salinity by the inverse of PSS-78.")
    csv_check = {"status": "not provided", "identical_within_tolerance": None}
    if "profiler_csv" in inputs:
        csv_check = compare_nc_csv(prof.drop(columns=ooi_qc.QARTOD_FAIL), profiler.read_profiler(P("profiler_csv")),
                                   ("depth_m", "conductivity_sm") if role == "salinity_zarr" else ())
    prof, n_qartod = ooi_qc.drop_qartod_fail(prof)
    if n_qartod:
        run.flags.append(qartod_note(n_qartod, "profiler CTD", q, "salinity"))
    prof = ooi_qc.mark_exclusions(prof, run.annotations, run.refdes)
    if csv_check["identical_within_tolerance"] is False:
        run.flag("warning", "nc_csv_differ", "The .nc and the CSV export differ.", detail=csv_check)
    labelled = profiler.label_upcasts(prof, profiler.UpcastParams(**par["upcast"]))
    screen = par["upcast_screen"]
    sound = lambda lab: profiler.sound_upcasts(lab, spec["min_depth_m"], screen["max_departure_psu"], screen["window_upcasts"])  # noqa: E731
    summ = profiler.upcast_summary(labelled)
    summ["sound"] = sound(labelled)
    pindex, cc = run.index_upcasts(prof), None
    if pindex:
        pindex["summ"]["sound"] = sound(pindex["labelled"])
        cc = profile_index.crosscheck(summ, pindex["index"]) if len(summ) else None
        if cc and cc["n_matched"] < cc["n_upcasts_found"]:
            run.flag("warning", "upcasts_not_in_profile_index", f"{cc['n_upcasts_found'] - cc['n_matched']} of {cc['n_upcasts_found']} upcasts found in "
                     "the profiler data do not match a profile in the official index.", detail=cc)
    if summ.empty:
        raise ValueError(f"no upcasts found in the profiler file: {len(prof)} samples, {prof['time'].min():%Y-%m-%d %H:%M} to "
                         f"{prof['time'].max():%Y-%m-%d %H:%M} UTC, depth only {prof['depth_m'].min():.1f}-{prof['depth_m'].max():.1f} m "
                         "(the profiler was not profiling in this window)")
    best = pindex["summ"] if pindex else summ
    if not best["sound"].all():
        bad = best[~best["sound"].astype(bool)]
        run.flag("warning", "upcast_unsound", f"{len(bad)} upcast(s) are left out of the correction because their salinity below {spec['min_depth_m']:g} m "
                 f"departs by more than {screen['max_departure_psu']} PSU from the upcasts around them: "
                 + ", ".join(f"#{k} ({r['start']:%Y-%m-%d %H:%M} UTC)" for k, r in bad.iterrows()) + ".")

    # --- reference ctd ---
    ctd, hdr, btl = run.read_cast()
    down = run.downcast(ctd)
    refs, cast_start = {"raw": ctd, "downcast": down}, run.cast_times["cast_start_utc"]
    run.flag("caveat", "ctd_processing", f"Reference .cnv was processed with {', '.join(hdr.get('processing', [])) or 'unknown steps'} only; "
             "alignctd / celltm / loopedit are not applied.")
    run.flag("caveat", "ctd_downcast_only", f"The .cnv holds the downcast only ({len(ctd)} scans, {len(down)} kept after removing "
             "ship-heave reversals). Bottle (.btl) averages are taken at upcast bottle closures, so "
             "CTD-vs-Autosal uses upcast data while profiler-vs-CTD uses the downcast.")

    # --- discrete samples + bottle check ---------------------------------------------------------
    ok_niskin, ok_salinity, outlier, ahdr = par["bottle_ok_niskin_flags"], par["bottle_ok_salinity_flag_prefix"], par["bottle_outlier_psu"], {}
    if "autosal_xlsx" in bottle_roles:
        autosal, ahdr = discrete.read_autosal(P("autosal_xlsx"))
        samples = discrete.salinity_samples_for_cast(discrete.read_sample_list(P("cast_log_xlsm")), run.cast)
    else:
        samples, autosal = discrete.read_summary_salinity(P("discrete_summary_csv"), run.cast, ok_niskin[0], ok_salinity, ctd_file=P("reference_cnv").stem)
        run.flag("caveat", "bottle_salinity_from_summary", "Bottle salinity is taken from the cruise's discrete summary (the laboratory's Autosal and "
                 "cast-log workbooks are not available for this cruise); replicates are averaged and the summary's flags are applied.")
    btab, bsum = bottle_checks(btl, samples, autosal, down, outlier, ok_niskin, ok_salinity)
    for _, r in btab[btab["excluded_by_flag"] & (btab["sensor"] == "sal00")].iterrows():
        run.flag("warning", "bottle_excluded_by_flag", f"Niskin {int(r['niskin'])} ({r['sample_id']}) is flagged by the cruise ({r['niskin_flag']}; "
                 f"{r['salinity_flag']}) and is left out of the CTD-vs-Autosal check.")
    for _, r in btab[btab["outlier"]].iterrows():
        run.flag("warning", "bottle_outlier", f"Niskin {int(r['niskin'])} ({r['sample_id']}, ~{r['DepSM']:.0f} m depSM, {r['sensor']}): CTD-bottle "
                 f"{r['diff_psu']:+.4f} PSU is more than {outlier} PSU from the median; CTD gradient there {r['ctd_sal_gradient_psu_per_m']:+.3f} PSU/m.")
    adate = ahdr.get("date")
    if adate is not None and pd.Timestamp(adate).date() != cast_start.date():
        run.flag("warning", "autosal_header_date", f"Autosal workbook header date is {pd.Timestamp(adate).date()} but the cast is on "
                 f"{cast_start.date()}; looks like a template leftover (not changed).")
    for h in scan_workbook_years(P("autosal_xlsx"), cast_start.year) if "autosal_xlsx" in bottle_roles else []:
        run.flag("warning", "autosal_other_year", f"Autosal workbook {h['sheet']}!{h['cell']} says {h['text']!r}; cruise year is {cast_start.year} (not changed).")

    # --- variants -----------------------------------------------------------------------------
    def one(var, picked):
        zc, sc = var["ref_depth_col"], var["ref_sal_col"]
        row, series, res, binned, ref_at, _ = run.compare(var, picked, refs[var["ref"]], zc, sc, "salinity_psu",
                                                          ["salinity_psu", "conductivity_sm", "temperature_c", "pressure_dbar"], ("salinity_psu",))
        an = cal.an31_slope(binned, None, None, smooth_window=1 if row["match_by"] == "temperature" else par["smooth_window_bins"],
                            offset=res.value if kind == "additive" else None, ref_at=ref_at)
        series = series.assign(offset_corrected=correction.apply(kind, series["raw"], res.value), slope_corrected=an["salinity_slope_corrected"].to_numpy())
        return row | {"reference_depth_col": zc, "reference_sal_col": sc, "n_profiler_samples": int(len(picked[0])),
                      "offset_psu": res.value, "iqr_psu": res.iqr, "rmse_before_psu": res.rmse, "rmse_after_offset_psu": res.rmse_after,
                      "an31_slope": an["slope"], "an31_n_bins": an["n_bins"], "rmse_before_common_bins_psu": an["rmse_before"],
                      "rmse_after_offset_common_bins_psu": an["rmse_after_offset"], "rmse_after_slope_common_bins_psu": an["rmse_after"],
                      "median_residual_after_slope_psu": an["residual_median_after"]}, series

    rows, (profiles,) = run.run_variants(prof, labelled, summ, pindex, "profiler", "iqr_psu", one)
    for k, v in (run.ooinet()["status"] or {}).items():
        if isinstance(v, dict):
            run.flag("info", "ooinet_empty_window", f"OOINet sub-request {k} returned {v.get('code')}: {v.get('message')}")

    cols, primary = run.stamp(role, "reference_cnv"), next(r for r in rows if r["role"] == "primary")
    return run.write(
        "RCA CTDPFA salinity calibration", "sea_water_practical_salinity", rows,
        {"calibration_table": pd.DataFrame(rows).assign(**cols), "binned_profiles": profiles.assign(**cols), "bottle_check": btab.assign(**run.id),
         "reference_ctd_profile": ctd[["prDM", "depSM", "t090C", "t190C", "sal00", "sal11"]].assign(in_downcast_reference=ctd.index.isin(down.index), **run.id),
         "upcasts": summ.reset_index().assign(record_id=run.id["record_id"])},
        deployment_at(run.cfg, root, run.refdes, primary["t1_mean_profiler_time_utc"]), run.points(rows, value="offset_psu"),
        run.shared_body(summ, pindex, crosscheck_with_own_upcasts=cc) | {
            "rca:inputChecks": {"nc_vs_csv": csv_check, "qartod_fail_dropped": n_qartod, "ctd_header": dict(hdr), "ctd_scans_total": int(len(ctd)),
                                "ctd_scans_downcast_reference": int(len(down)), "autosal_header": ahdr, "profiler_samples": int(len(prof)),
                                "n_upcasts": int(len(summ)), "profiler_time_start": prof["time"].min(), "profiler_time_end": prof["time"].max()},
            "rca:bottleCheck": bsum})
