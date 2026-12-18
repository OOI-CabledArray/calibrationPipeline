"""check public branch holds no raw data."""
from __future__ import annotations

import argparse
import subprocess
import sys

USAGE = """Fails when a tracked path is under data/raw/ or a file is over the size limit.
With --history every commit reachable from the ref is checked, not only its tip.

    python scripts/check_public.py public --history
"""

RAW = "data/raw/"
LIMIT_MB = 100                                           # github blocks above 100 mb (https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github)


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True, encoding="utf8").stdout


def tip_problems(ref: str) -> list[str]:
    """raw paths and big files."""
    out = []
    for line in git("ls-tree", "-r", "-l", "--full-tree", ref).splitlines():
        meta, path = line.split("\t", 1)
        size = meta.split()[3]
        if path.startswith(RAW):
            out.append(f"raw data tracked: {path}")
        elif size != "-" and int(size) > LIMIT_MB * 1e6:
            out.append(f"file over {LIMIT_MB} MB: {path} ({int(size) / 1e6:.0f} MB)")
    return out


def history_problems(ref: str) -> list[str]:
    """raw paths anywhere in history."""
    paths = {line.split(" ", 1)[1] for line in git("rev-list", "--objects", ref).splitlines() if " " in line}
    return [f"raw data in history: {p}" for p in sorted(paths) if p.startswith(RAW)]


def main() -> int:
    ap = argparse.ArgumentParser(description=USAGE, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ref", nargs="?", default="HEAD")
    ap.add_argument("--history", action="store_true", help="check every reachable commit")
    a = ap.parse_args()
    problems = tip_problems(a.ref) + (history_problems(a.ref) if a.history else [])
    for p in problems[:50]:
        print(p)
    if len(problems) > 50:
        print(f"... and {len(problems) - 50} more")
    print(f"{a.ref}: {'FAIL' if problems else 'ok'} ({len(problems)} problem(s))")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
