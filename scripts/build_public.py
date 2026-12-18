"""build the public branch without raw data."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

USAGE = """Takes the tree of a source commit, drops everything under data/raw/, ignores
data/raw/ in .gitignore and drops the raw-file lines from .gitattributes.
The result is committed onto the public branch with git plumbing, so the
working tree is never checked out or changed (checking out a branch without
the raw files would delete them from disk).

    python scripts/build_public.py                   # from HEAD onto branch public
    python scripts/build_public.py --source data-package --branch public
"""

RAW = "data/raw"
IGNORE = "\n# --- raw data is not published: fetch it with scripts/get_raw.py ---\ndata/raw/\n"


def git(*args: str, env: dict | None = None) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True, encoding="utf8", env=env).stdout.strip()


def show(src: str, path: str) -> bytes:
    return subprocess.run(["git", "show", f"{src}:{path}"], check=True, capture_output=True).stdout


def blob(data: bytes) -> str:
    return subprocess.run(["git", "hash-object", "-w", "--stdin"], check=True, capture_output=True, input=data).stdout.decode().strip()


def main() -> int:
    ap = argparse.ArgumentParser(description=USAGE, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="HEAD")
    ap.add_argument("--branch", default="public")
    ap.add_argument("--message", default=None)
    a = ap.parse_args()
    src = git("rev-parse", "--verify", f"{a.source}^{{commit}}")
    parent = subprocess.run(["git", "rev-parse", "--verify", "-q", f"refs/heads/{a.branch}"], capture_output=True, text=True).stdout.strip()
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}
        git("read-tree", src, env=env)
        raw = subprocess.run(["git", "ls-files", "-z", "--", RAW], check=True, capture_output=True, env=env).stdout
        subprocess.run(["git", "update-index", "--force-remove", "-z", "--stdin"], check=True, input=raw, env=env)   # index only, never reads files
        gi, attrs = show(src, ".gitignore"), show(src, ".gitattributes")
        nl = b"\r\n" if b"\r\n" in gi else b"\n"                              # keep each file's line endings
        gi = gi.rstrip() + nl + IGNORE.replace("\n", nl.decode()).encode()
        attrs = b"".join(l for l in attrs.splitlines(keepends=True) if not l.startswith(RAW.encode() + b"/"))
        for path, data in ((".gitignore", gi), (".gitattributes", attrs)):
            git("update-index", "--add", "--cacheinfo", f"100644,{blob(data)},{path}", env=env)
        tree = git("write-tree", env=env)
    if parent and git("rev-parse", f"{parent}^{{tree}}") == tree:
        print(f"{a.branch} already matches {a.source} ({parent[:10]})")
        return 0
    msg = a.message or f"Public tree from {git('rev-parse', '--short', src)}: code, viewer outputs, package and manual; no raw data"
    commit = git("commit-tree", tree, *(["-p", parent] if parent else []), "-m", msg)
    git("update-ref", f"refs/heads/{a.branch}", commit, *([parent] if parent else [""]))
    print(f"{a.branch} -> {commit[:10]} (from {src[:10]}{', parent ' + parent[:10] if parent else ', new history'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
