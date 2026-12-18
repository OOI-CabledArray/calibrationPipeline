"""guide citations quote the guide."""
import hashlib
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BASIS = tomllib.loads((ROOT / "config" / "guide_basis.toml").read_text(encoding="utf8"))
PDF = ROOT / BASIS["guide"]["file"]
PAGES = {p.stem for p in (ROOT / "app_pages").glob("*.py")}


def norm(t: str) -> str:
    """normalise whitespace, quotes and ligatures."""
    for a, b in (("μ", "µ"), ("’", "'"), ("‘", "'"), ("“", '"'), ("”", '"'),
                 ("­", ""), ("ﬁ", "fi"), ("ﬂ", "fl")):
        t = t.replace(a, b)
    return re.sub(r"\s+", " ", t).strip()


def test_citations_are_complete_and_name_real_pages():
    for c in BASIS["cite"]:
        assert {"pages", "section", "pdf_page", "quote", "status", "direction"} <= c.keys(), c
        assert c["status"] in {"follows", "partly", "differs"}, c
        assert set(c["pages"]) <= PAGES, c["pages"]


@pytest.mark.skipif(not PDF.exists() or shutil.which("pdftotext") is None, reason="guide PDF or pdftotext not available")
def test_every_quote_is_verbatim_on_its_page():
    assert hashlib.md5(PDF.read_bytes()).hexdigest() == BASIS["guide"]["md5"]
    text = {}
    for c in BASIS["cite"]:
        pages = c["pdf_page"]
        for n in pages:
            if n not in text:
                text[n] = norm(subprocess.run(["pdftotext", "-enc", "UTF-8", "-f", str(n), "-l", str(n), str(PDF), "-"],
                                              capture_output=True, check=True).stdout.decode("utf8"))
        q = norm(c["quote"])
        if len(pages) == 1:
            found = q in text[pages[0]]
        else:   # quote spans a page break
            a, b = pages
            found = any(q[:i].strip() in text[a] and q[i:].strip() in text[b] for i in range(1, len(q)) if q[i] == " ")
        assert found, (c["section"], pages, c["quote"][:80])
