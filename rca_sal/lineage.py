"""sha-256, size and mtime of files."""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class SourceFile:
    role: str            # e.g. "reference_ctd_cnv", "profiler_nc", "autosal_xlsx"
    path: str
    filename: str
    sha256: str
    size_bytes: int
    modified_utc: str
    note: str = ""


def sha256_file(path: str | Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def source_file(path: str | Path, role: str, note: str = "") -> SourceFile:
    """fingerprint a file."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"{role}: source file not found: {p}")
    st = p.stat()
    # abspath keeps linked data folders
    return SourceFile(role, os.path.abspath(p), p.name, sha256_file(p), st.st_size,
                      datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(timespec="seconds"), note)
