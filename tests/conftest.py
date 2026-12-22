import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from rca_sal.pipeline import load_config  # noqa: E402

CFG = load_config(ROOT / "config" / "cruises.toml")
Y25 = CFG["years"]["2025"]


_SOURCE = None


def resolve_spec(spec):
    """local path of a config input."""
    global _SOURCE
    from rca_sal import github_data
    if github_data.is_github_spec(spec):
        cache = ROOT / "data" / "cache" / "github"
        rel = github_data.split_spec(spec)[1]
        hit = sorted(cache.glob(f"*/{rel}"), key=lambda f: f.stat().st_mtime) if cache.is_dir() else []
        if hit:                                 # already fetched and verified
            return hit[-1]
        try:
            _SOURCE = _SOURCE or github_data.sources_from_config(CFG, ROOT)[None]
            return Path(_SOURCE.fetch(spec)[0])
        except Exception:                       # noqa: BLE001 - offline / not in the repo
            return ROOT / "data" / "cache" / "unavailable" / spec.replace(":", "_")
    p = Path(spec)
    return p if p.is_absolute() else ROOT / p


def record(folder) -> dict:
    """calibration record in a folder."""
    return json.loads((ROOT / "outputs" / folder / "calibration_record.json").read_text(encoding="utf8"))


def primary(rec: dict) -> dict:
    return next(v for v in rec["rca:variants"] if v["variant_id"] == rec["rca:primaryVariant"])


def recorded_file(content_url: str) -> Path | None:
    """local file behind a contenturl."""
    return None if content_url.startswith("https://") else ROOT / content_url


def path25(role):
    return resolve_spec(Y25["replaced_ooinet_files"] if role == "profiler_nc" else Y25["inputs"][role])


def need(*roles):
    """skip when inputs are missing."""
    gone = [str(path25(r)) for r in roles if not path25(r).is_file()]
    return pytest.mark.skipif(bool(gone), reason=f"input missing: {gone}")


@pytest.fixture(scope="session")
def prof25():
    from rca_sal import profiler
    return profiler.read_ooinet_nc(path25("profiler_nc"))


@pytest.fixture(scope="session")
def ctd25():
    from rca_sal import seabird
    return seabird.read_cnv(path25("reference_cnv"))
