"""no personal e-mail addresses in committed files."""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMAIL = re.compile(rb"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
ALLOWED = {b"help@oceanobservatories.org", b"someone@example.org", b"a@b.org"}
BINARY = (".nc", ".parquet", ".png", ".pdf", ".xlsx", ".xlsm", ".xls", ".hex", ".zip", ".ico")


def committed_files() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [ROOT / p for p in out.splitlines() if not p.lower().endswith(BINARY) and (ROOT / p).is_file()]


def test_no_email_addresses_except_public_ones():
    found = {}
    for f in committed_files():
        if hits := set(EMAIL.findall(f.read_bytes())) - ALLOWED:
            found[f.relative_to(ROOT).as_posix()] = sorted(h.decode() for h in hits)
    assert not found, found


def test_annotation_files_have_no_annotator_field():
    for f in (ROOT / "data" / "raw" / "ooinet").glob("*/*_annotations.json"):
        assert b'"source"' not in f.read_bytes(), f
