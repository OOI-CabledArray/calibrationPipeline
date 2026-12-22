"""read-only input check for one run."""
from __future__ import annotations

from pathlib import Path

from . import discrete, github_data, seabird
from . import oxygen as ox
from .pipeline import (OXYGEN_BOTTLE_ROLES, OXYGEN_REQUIRED, PROJECT_ROOT, SALINITY_REQUIRED, _resolve, load_config, salinity_bottle_roles,
                       data_role, site_year)


def check_year_inputs(year: int, config_path: str | Path, root: Path = PROJECT_ROOT, oxygen: bool = False, site: str | None = None) -> dict:
    cfg = load_config(config_path)
    ycfg = site_year(cfg, year, site)
    ocfg = ycfg.get("oxygen") or {}
    inputs = dict(ycfg.get("inputs", {}))
    if oxygen:
        inputs |= ocfg.get("inputs", {})
    roles = (OXYGEN_REQUIRED + tuple(r for r in OXYGEN_BOTTLE_ROLES if r in inputs)) if oxygen else (data_role(inputs, "salinity"), *SALINITY_REQUIRED, *salinity_bottle_roles(inputs))
    if oxygen and not any(r in inputs for r in OXYGEN_BOTTLE_ROLES):
        roles += (OXYGEN_BOTTLE_ROLES[0],)
    cast = (ocfg.get("cast") if oxygen else None) or ycfg.get("cast")
    sources = github_data.sources_from_config(cfg, root)
    rows, paths = [], {}
    for role in roles:
        spec = inputs.get(role)
        row = {"role": role, "status": "MISSING", "detail": "not configured for this year", "source": spec}
        rows.append(row)
        if spec is None:
            continue
        try:
            p, where = _resolve(spec, root), "local"
            if github_data.is_github_spec(spec):
                p, git = sources[github_data.split_spec(spec)[0]].fetch(spec)
                where = f"github {git.commit[:10]}"
            if not p.is_file():
                row["detail"] = f"file not found: {p}"
                continue
            paths[role] = p
            row.update(status="ok", detail=f"{where}, {p.stat().st_size:,} bytes")
        except Exception as e:                       # noqa: BLE001 - reported, not hidden
            row["detail"] = f"{type(e).__name__}: {e}"
    info: dict = {"year": year, "cast": cast, "inputs": rows}

    def mark(role, status, detail):
        next(r for r in rows if r["role"] == role).update(status=status, detail=detail)

    def parse(role, fn):
        if role in paths:
            try:
                return fn(paths[role])
            except Exception as e:                   # noqa: BLE001
                mark(role, "UNREADABLE", f"{type(e).__name__}: {e}")
        return None

    ctd = parse("reference_cnv", seabird.read_cnv)
    if ctd is not None:
        df, hdr = ctd
        need = ["sal00", "sal11", "prDM", "depSM"] + (["sbeox0ML/L", "t090C"] if oxygen else [])
        miss = [c for c in need if c not in df.columns and not (c == "sbeox0ML/L" and "sbox0Mm/Kg" in df.columns)]
        info["cnv"] = {"scans": int(len(df)), "max_pressure_dbar": float(df["prDM"].max()), "processing": hdr.get("processing"),
                       "cast_start_utc": hdr.get("nmea_utc"), "missing_columns": miss}
        if miss:
            mark("reference_cnv", "INCOMPLETE", f"no column(s) {miss}")
    btl = parse("reference_btl", seabird.read_btl)
    if btl is not None:
        info["btl"] = {"bottles": int(len(btl)), "niskins": sorted(int(b) for b in btl["bottle"])}
    if not oxygen and "autosal_xlsx" not in roles:
        got = parse("discrete_summary_csv", lambda p: discrete.read_summary_salinity(p, cast, cfg["parameters"]["bottle_ok_niskin_flags"][0],
                                                                                      cfg["parameters"]["bottle_ok_salinity_flag_prefix"],
                                                                                      ctd_file=paths["reference_cnv"].stem if "reference_cnv" in paths else None))
        if got is not None:
            samples, _ = got
            info["summary_salinity"] = {"niskins_with_salinity": int(len(samples)), "niskins": samples["niskin"].tolist()}
            if btl is not None:
                info["matchable"] = {"niskins_in_btl": int(samples["niskin"].isin(btl["bottle"]).sum()), "of": int(len(samples))}
            if len(samples) == 0:
                mark("discrete_summary_csv", "INCOMPLETE", f"no salinity samples for cast {cast!r}")
    elif not oxygen:
        autosal = parse("autosal_xlsx", lambda p: discrete.read_autosal(p)[0])
        if autosal is not None:
            info["autosal"] = {"rows": int(len(autosal)), "sample_rows": int((~autosal["is_standard_check"]).sum())}
        samples = parse("cast_log_xlsm", lambda p: discrete.salinity_samples_for_cast(discrete.read_sample_list(p), cast))
        if samples is not None:
            info["cast_log"] = {"salinity_samples_for_cast": int(len(samples)), "niskins": samples["niskin"].tolist(),
                                "sample_ids": samples["sample_id"].tolist()}
            if autosal is not None and btl is not None:
                have_a = set(autosal["bottle_id"])
                info["matchable"] = {"niskins_with_autosal_result": int(samples["bottle_id"].isin(have_a).sum()),
                                     "niskins_in_btl": int(samples["niskin"].isin(btl["bottle"]).sum()), "of": int(len(samples))}
            if len(samples) == 0:
                mark("cast_log_xlsm", "INCOMPLETE", f"no salinity samples for cast {cast!r}")
    else:
        for role, reader in (("discrete_summary_csv", ox.read_discrete_oxygen), ("winkler_xls", ox.read_winkler)):
            w = parse(role, lambda p, reader=reader: reader(p, cast))
            if w is not None:
                info.setdefault("winkler", {})[role] = {
                    "rows": int(len(w)), "niskins": sorted({int(n) for n in w["niskin"]}),
                    "flagged_bad": int(w["bottle_flag"].isin(cfg["parameters"]["oxygen"]["winkler_bad_flags"]).sum())}
    info["ready"] = all(r["status"] == "ok" for r in rows)
    return info


def format_report(info: dict) -> str:
    return "\n".join([f"{info['year']}  cast {info['cast']}   ready: {'YES' if info['ready'] else 'NO'}",
                      *(f"  [{r['status']:10}] {r['role']:15} {r['detail']}" for r in info["inputs"]),
                      *(f"  {k}: {info[k]}" for k in ("cnv", "btl", "autosal", "cast_log", "summary_salinity", "matchable", "winkler") if k in info)])
