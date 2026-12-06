"""RX-0 check: every file tied to the reference pack appears in inventory.tsv exactly once.

Scans (by AST, never grep) every .py under tests/, scripts/, eval/, examples/ for a `rag_wright.packs` import or
string, and lists every file of the pack, of scripts/, eval/, examples/, tests/fixtures/, the engine docs and the
shipped skills. Run: `UV_NO_SYNC=1 uv run python docs/specs/engine-slimming/check_inventory.py`.
"""
import ast
import collections
import csv
import pathlib
import sys

INV = pathlib.Path(__file__).with_name("inventory.tsv")


def tied(path: pathlib.Path) -> bool:
    try:
        tree = ast.parse(path.read_text())
    except (SyntaxError, UnicodeDecodeError):
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        elif isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            names = [node.value]
        else:
            continue
        if any("rag_wright.packs" in n for n in names):
            return True
    return False


def files(root: str, pattern: str = "*"):
    return {str(p) for p in pathlib.Path(root).rglob(pattern) if p.is_file() and "__pycache__" not in str(p)}


expected = {p for p in files("tests", "*.py") if tied(pathlib.Path(p))}
expected |= files("src/rag_wright/packs") | files("scripts") | files("eval") | files("examples") | files("tests/fixtures")
expected |= {p for p in files("docs") if p.endswith((".md", ".template"))
             and not p.startswith(("docs/adr/", "docs/archive/", "docs/specs/", "docs/api/"))}
expected |= files("src/rag_wright/.agents/skills") | {"README.md", "CHANGELOG.md", "CLAUDE.md"}

with INV.open() as f:
    listed = [row["path"] for row in csv.DictReader(f, delimiter="\t")]
dupes = [p for p, n in collections.Counter(listed).items() if n > 1]
missing = sorted(expected - set(listed))
print(f"expected {len(expected)}, listed {len(listed)}, missing {len(missing)}, duplicated {len(dupes)}")
for p in missing[:50]:
    print("  missing:", p)
for p in dupes:
    print("  duplicated:", p)
sys.exit(1 if missing or dupes else 0)
