"""release table of the committed package."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

USAGE = """Writes v<version>/segments.csv, the one file of a release, from data_package/ as committed,
and prints its SHA-256.

    python scripts/release_package.py --out dist"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=USAGE, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--ref", default="HEAD")
    a = ap.parse_args(argv)
    if subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "--", "data_package"], capture_output=True, text=True).stdout.strip():
        print("data_package/ has uncommitted changes; commit them first")
        return 2
    table, manifest = (subprocess.run(["git", "-C", str(ROOT), "show", f"{a.ref}:data_package/{name}"], capture_output=True, check=True).stdout
                       for name in ("segments.csv", "manifest.json"))
    manifest, digest = json.loads(manifest), hashlib.sha256(table).hexdigest()
    if digest != next(f["sha256"] for f in manifest["files"] if f["path"] == "segments.csv"):
        print("segments.csv is not the file its manifest lists")
        return 2
    out = Path(a.out) / f"v{manifest['version']}" / "segments.csv"
    if out.exists():
        print(f"{out} exists; a released version is never rebuilt under the same name")
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(table)
    print(f"{out}  {len(table) / 1e3:.0f} kB  sha256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
