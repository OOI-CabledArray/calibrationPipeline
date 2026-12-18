"""comments short and lowercase, or cited."""
import ast
import io
import re
import subprocess
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# a source: url, doi, section, application note, (author, year)
SOURCE = re.compile(r"https?://|doi|10\.\d{4,}/|et al\.|§ ?\d|Application Note|\bAN ?\d{2}"
                    r"|\([A-Z][A-Za-z-]+(?: and [A-Z][A-Za-z-]+)?,? (19|20)\d{2}\)|[A-Z][a-z]+ \((19|20)\d{2}\)")
DIRECTIVE = re.compile(r"^(noqa|type: ?ignore|pragma|fmt:|pylint)")
FOLDERS = ("rca_sal", "app_pages", "scripts", "tests", "package")


def python_files() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "*.py"], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout.split()
    return [ROOT / p for p in out if p.split("/")[0] in FOLDERS or p in ("app.py", "app_lib.py")]


def allowed(text: str) -> bool:
    text = " ".join(text.split())
    return (len(text.split()) <= 7 and text == text.lower()) or bool(SOURCE.search(text))


def offences(path: Path) -> list[str]:
    src = path.read_text(encoding="utf8")
    out = []
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT:
            text = re.sub(r"\s*noqa.*$", "", tok.string.lstrip("#").strip())
            if text and not text.startswith("!") and not DIRECTIVE.match(text) and not allowed(text):
                out.append(f"{tok.start[0]}: # {text}")
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            doc = ast.get_docstring(node, clean=True)
            if doc and not allowed(doc):
                out.append(f"{node.body[0].lineno}: docstring {doc[:60]!r}")
    return out


def test_files_found():
    assert len(python_files()) > 50


def test_comments_and_docstrings_follow_the_rule():
    found = {p.relative_to(ROOT).as_posix(): o for p in python_files() if (o := offences(p))}
    assert not found, found


def test_rule_itself():
    assert allowed("short lowercase note") and not allowed("Short note")
    assert not allowed("one two three four five six seven eight")
    assert allowed("Practical salinity from conductivity ratio (UNESCO, 1983).")
    assert allowed("See https://ioos.noaa.gov/project/qartod for the flag scheme of the summaries")
