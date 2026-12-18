"""run pipelines on uploaded files."""
from __future__ import annotations

import io
import json
import re
import shutil
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .pipeline import PROJECT_ROOT, load_config, run_year
from .pipeline_o2 import run_year_oxygen

# role -> (label, allowed suffixes)
SALINITY_ROLES = {
    "profiler_nc": ("Profiler CTDPFA NetCDF (OOINet)", (".nc",)),
    "reference_cnv": ("Shipboard CTD .cnv (with sal00, downcast)", (".cnv",)),
    "reference_btl": ("Shipboard CTD .btl (bottle averages)", (".btl",)),
    "autosal_xlsx": ("Autosal salinity workbook", (".xlsx", ".xlsm")),
    "cast_log_xlsm": ("Discrete cast log (SampleList tab)", (".xlsm", ".xlsx")),
}
OXYGEN_ROLES = {
    "winkler_xls": ("Winkler calculation workbook", (".xls", ".xlsx")),
    "dofsta_nc": ("Profiler DOFSTA NetCDF (OOINet do_fast_sample)", (".nc",)),
}
OXYGEN_NEEDS_FROM_SALINITY = ("reference_cnv", "reference_btl")


class UploadError(ValueError):
    """a problem with the user's input."""


@dataclass
class RunResult:
    label: str
    outputs_root: Path
    records: dict = field(default_factory=dict)      # "salinity" / "oxygen" -> record
    errors: dict = field(default_factory=dict)       # "salinity" / "oxygen" -> message
    skipped: dict = field(default_factory=dict)      # "salinity" / "oxygen" -> why


def new_workspace(max_age_h: float, base: Path | None = None) -> Path:
    """new upload workspace, old ones removed."""
    for d in (base or Path(tempfile.gettempdir())).glob("rca_upload_*"):
        try:
            if d.is_dir() and time.time() - d.stat().st_mtime > max_age_h * 3600:
                shutil.rmtree(d)
        except OSError:
            pass
    return Path(tempfile.mkdtemp(prefix="rca_upload_", dir=base))


def _safe_name(name: str) -> str:
    base = re.sub(r"[^A-Za-z0-9._ +()=-]", "_", Path(name.replace("\\", "/")).name).strip(". ")
    if not base:
        raise UploadError(f"unusable file name {name!r}")
    return base


def save_uploads(ws: Path, files: dict[str, tuple[str, bytes]], max_file_mb: float) -> dict[str, Path]:
    """save each role's uploaded file."""
    roles = {**SALINITY_ROLES, **OXYGEN_ROLES}
    out = {}
    for role, (name, data) in files.items():
        if role not in roles:
            raise UploadError(f"unknown input role {role!r}")
        if not data:
            raise UploadError(f"{roles[role][0]}: the file {name!r} is empty")
        if len(data) > max_file_mb * 1e6:
            raise UploadError(f"{roles[role][0]}: {name!r} is larger than the {max_file_mb:g} MB limit")
        safe = _safe_name(name)
        if not safe.lower().endswith(roles[role][1]):
            raise UploadError(f"{roles[role][0]}: expected a {' / '.join(roles[role][1])} file, got {name!r}")
        d = ws / "inputs" / role
        d.mkdir(parents=True, exist_ok=True)
        (d / safe).write_bytes(data)
        out[role] = d / safe
    return out


def build_config(template: dict, meta: dict, paths: dict[str, Path]) -> dict:
    """config for one uploaded run."""
    t = template["years"][template["upload"]["template_year"]]
    year = str(int(meta["year"]))
    sal_ok = all(r in paths for r in SALINITY_ROLES)
    ox_ok = all(r in paths for r in (*OXYGEN_ROLES, *OXYGEN_NEEDS_FROM_SALINITY))
    inputs = {r: str(p) for r, p in paths.items() if r in SALINITY_ROLES}
    ycfg = {"cruise": meta.get("cruise") or None, "ship_cruise_id": meta.get("ship_cruise_id") or None,
            "vessel": meta.get("vessel") or None, "cast": meta["cast"], "deployment": meta.get("deployment") or None,
            "inputs": inputs,
            "variants": [v for v in t["variants"] if not v.get("window")]}
    if ox_ok:
        ycfg["inputs"] = inputs | {k: str(paths[k]) for k in OXYGEN_NEEDS_FROM_SALINITY}
        ycfg["oxygen"] = {"cast": meta["cast"],
                          "inputs": {r: str(paths[r]) for r in OXYGEN_ROLES},
                          "variants": [v for v in t["oxygen"]["variants"] if not v.get("window")]}
    return {"parameters": template["parameters"], "years": {year: ycfg}, "_uploaded": {"salinity": sal_ok, "oxygen": ox_ok}}


def run_uploaded(ws: Path, files: dict[str, tuple[str, bytes]], meta: dict,
                 config_path: str | Path = PROJECT_ROOT / "config" / "cruises.toml") -> RunResult:
    """save, validate and run uploads."""
    template = load_config(config_path)
    for k in ("year", "cast"):
        if not str(meta.get(k, "")).strip():
            raise UploadError(f"{k} is required")
    try:
        year = int(meta["year"])
    except (TypeError, ValueError):
        raise UploadError(f"year must be a whole number, got {meta['year']!r}") from None
    meta = {**meta, "year": year, "cast": str(meta["cast"]).strip()}
    paths = save_uploads(ws, files, template["upload"]["max_file_mb"])
    cfg = build_config(template, meta, paths)
    sal_ok, ox_ok = cfg["_uploaded"]["salinity"], cfg["_uploaded"]["oxygen"]
    if not (sal_ok or ox_ok):
        need_s = [SALINITY_ROLES[r][0] for r in SALINITY_ROLES if r not in paths]
        need_o = [OXYGEN_ROLES.get(r, (r,))[0] for r in (*OXYGEN_ROLES, *OXYGEN_NEEDS_FROM_SALINITY) if r not in paths]
        raise UploadError("Nothing to run. Missing for salinity: " + ", ".join(need_s)
                          + ". Missing for oxygen: " + ", ".join(need_o) + ".")
    cfg_path = ws / "config.json"
    cfg_path.write_text(json.dumps({k: v for k, v in cfg.items() if not k.startswith("_")}, indent=2), encoding="utf8")
    res = RunResult(f"{year} (uploaded)", ws / "outputs")
    for name, ok, fn in (("salinity", sal_ok, run_year), ("oxygen", ox_ok, run_year_oxygen)):
        if not ok:
            res.skipped[name] = "not all of its input files were uploaded"
            continue
        try:
            res.records[name] = fn(year, cfg_path, ws / "outputs", ws)
        except Exception as e:                       # noqa: BLE001 - reported to the user
            res.errors[name] = f"{type(e).__name__}: {e}"
    return res


def zip_outputs(outputs_root: Path, year: int) -> bytes:
    buf = io.BytesIO()
    root = outputs_root / str(year)
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(root.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(root).as_posix())
    return buf.getvalue()
