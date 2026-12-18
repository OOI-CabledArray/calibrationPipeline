"""release zip of the committed package."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

USAGE = """Writes rca_calibration_package_<version>.zip and its .sha256 from data_package/ as committed
(git archive, so uncommitted files never go in). The zip holds one folder of the same name.

    python scripts/release_package.py --out "C:/Users/me/Desktop/calibration package"
    python scripts/release_package.py --out dist --extra HOW_TO_USE.txt=notes.txt"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=USAGE, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--ref", default="HEAD")
    ap.add_argument("--extra", action="append", default=[], help="NAME=PATH, a file added at the top of the folder")
    a = ap.parse_args(argv)
    if subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "--", "data_package"], capture_output=True, text=True).stdout.strip():
        print("data_package/ has uncommitted changes; commit them first")
        return 2
    tar = subprocess.run(["git", "-C", str(ROOT), "archive", "--format=tar", a.ref, "data_package"], capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(tar)) as t:
        files = {m.name.removeprefix("data_package/"): t.extractfile(m).read() for m in t.getmembers() if m.isfile()}
    version = json.loads(files["manifest.json"])["version"]
    name = f"rca_calibration_package_{version}"
    for e in a.extra:
        key, _, path = e.partition("=")
        files[key] = Path(path).read_bytes()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    z = out / f"{name}.zip"
    if z.exists():
        print(f"{z} exists; a released version is never rebuilt under the same name")
        return 2
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        for rel in sorted(files):
            info = zipfile.ZipInfo(f"{name}/{rel}", date_time=(2020, 1, 1, 0, 0, 0))   # fixed time, same bytes
            info.compress_type = zipfile.ZIP_DEFLATED
            f.writestr(info, files[rel])
    digest = hashlib.sha256(z.read_bytes()).hexdigest()
    (out / f"{name}.zip.sha256").write_text(f"{digest}  {z.name}\n", encoding="utf8", newline="\n")
    print(f"{z}  {len(files)} files  {z.stat().st_size / 1e6:.1f} MB  sha256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
