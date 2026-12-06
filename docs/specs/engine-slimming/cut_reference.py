"""RX-3 (ADR-0150): cut the reference pack, and everything that leaves with it, into its own project.

Copies every `move` row of `inventory.tsv` (and the domain half of the one `split` doc) to `TARGET`, keeping each
file's path, except the pack itself, which becomes the package `rulewright_reference` (it can no longer live in
the `rag_wright` namespace). References to `rag_wright.packs` are rewritten, the engine's `load_reference_pack` /
`reference_pack` (which leave the engine API in RX-4) become the new package's own, and the project files are
written: pyproject, the test conftests, a README naming the engine commit cut from, a .gitignore.

It ran once, at engine commit 1d61e36 (with RX-3a's bound); RX-4 then deleted the files it copied, so it is the
record of how the cut was made. Refuses to write into a TARGET that already has content. Run from the engine root:
`UV_NO_SYNC=1 uv run python docs/specs/engine-slimming/cut_reference.py /Users/farhan/work/RuleWright-reference`.
"""
from __future__ import annotations

import ast
import csv
import pathlib
import re
import shutil
import subprocess
import sys

ENGINE = pathlib.Path(__file__).resolve().parents[3]
INVENTORY = pathlib.Path(__file__).with_name("inventory.tsv")
PACKAGE = "rulewright_reference"
TEXT = {".py", ".md", ".ttl", ".json", ".jsonl", ".txt", ".toml", ".sh", ".yaml", ".yml", ".csv", ".tsv", ".template"}
LOADERS = {"load_reference_pack", "reference_pack"}
LOADER_HOMES = {"rag_wright.api", "rag_wright.capabilities.manifests"}


def destination(path: str) -> str:
    if path.startswith("src/rag_wright/packs/"):
        return f"src/{PACKAGE}/" + path.removeprefix("src/rag_wright/packs/")
    return path


def move_loader_imports(source: str) -> str:
    """`from rag_wright.api import a, load_reference_pack` -> `from rag_wright.api import a` plus
    `from rulewright_reference import load_reference_pack` (the loaders are the package's own now)."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source
    lines = source.splitlines(keepends=True)
    for node in sorted((n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module in LOADER_HOMES),
                       key=lambda n: -n.lineno):
        moved = [a for a in node.names if a.name in LOADERS]
        if not moved:
            continue
        kept = [a for a in node.names if a.name not in LOADERS]
        indent = re.match(r"\s*", lines[node.lineno - 1]).group(0)

        def names(aliases):
            return ", ".join(a.name + (f" as {a.asname}" if a.asname else "") for a in aliases)

        new = [f"{indent}from {node.module} import {names(kept)}\n"] if kept else []
        new.append(f"{indent}from {PACKAGE} import {names(moved)}\n")
        lines[node.lineno - 1:node.end_lineno] = new
    return "".join(lines)


def rewrite(text: str, suffix: str) -> str:
    text = text.replace("src/rag_wright/packs/", f"src/{PACKAGE}/")
    text = text.replace('"src" / "rag_wright" / "packs" /', f'"src" / "{PACKAGE}" /')  # a path built from parts
    text = text.replace("rag_wright.packs.", f"{PACKAGE}.").replace("rag_wright.packs", PACKAGE)
    return move_loader_imports(text) if suffix == ".py" else text


PACKAGE_INIT = f'''"""The reference implementation of RuleWright's domain: the contract and compliance packs, cut from the
RAG_Wright engine (ADR-0150). `contracts` is the contract domain; `compliance` is built on it. Both build only on the
engine's public tiers (`rag_wright.api`, `rag_wright.pack_sdk`).

`load_reference_pack()` registers both packs and the engine capabilities they use; `reference_pack()` lists those
manifests. They were `rag_wright.api.load_reference_pack` / `reference_pack` before the pack left the engine.
"""
from __future__ import annotations

from rag_wright.api import CapabilityManifest, engine_capabilities, load_pack


def load_reference_pack() -> None:
    """Register the contracts and compliance packs (compliance registers contracts first) and the engine
    capabilities they build on."""
    load_pack("{PACKAGE}.compliance.pack")


def reference_pack() -> tuple[CapabilityManifest, ...]:
    """The engine capabilities the packs use, plus the packs' own manifests."""
    from {PACKAGE}.compliance.pack import COMPLIANCE_SPECS
    from {PACKAGE}.contracts.pack import CONTRACT_SPECS

    return tuple(engine_capabilities()) + CONTRACT_SPECS + COMPLIANCE_SPECS
'''


def pyproject(engine_version: str) -> str:
    return f'''[project]
name = "rulewright-reference"
version = "0.1.0"
description = "The reference implementation of RuleWright's contract and compliance domain, on the RAG_Wright engine."
requires-python = ">=3.12,<3.13"
dependencies = [
    "rag-wright>={engine_version}",
    # used only by these packs; the engine dropped them when the packs left it (ADR-0150, D1)
    "docling-graph[templategen]>=1.9.1",
    "google-cloud-storage>=3.13.1",
    "laya>=0.3.22",
    "pyshacl>=0.40.1",
    "scikit-learn>=1.9.1",
]

[dependency-groups]
dev = [
    "import-linter>=2.15",
    "pytest>=8.0",
    "pytest-asyncio>=1.4.0",
    "ruff>=0.6",
]

[tool.uv.sources]
rag-wright = {{ path = "../RAG_Wright", editable = true }}

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/{PACKAGE}"]

[tool.pytest.ini_options]
testpaths = ["tests", "eval"]
pythonpath = ["src", "."]
asyncio_mode = "auto"
markers = [
    "model: opt-in live model call via OpenRouter (needs .env); run with -m model",
    "store: opt-in test needing a local ArcadeDB instance; run with -m store",
    "parse: opt-in live Docling parse (needs models + the corpus); run with -m parse",
    "embed: opt-in live BGE-M3 encode (downloads the model); run with -m embed",
    "rerank: opt-in live BGE-reranker cross-encoder (downloads the model); run with -m rerank",
    "ner: opt-in live spaCy NER model (en_core_web_sm); run with -m ner",
    "fleet: opt-in load of the LOCAL clause-classifier fleet (20+ transformer models, multi-GB RSS); run with -m fleet",
]

[tool.ruff]
line-length = 120

# The packs build only on the engine's public tiers (engine PS-8c, G21), and contracts never imports compliance.
[tool.importlinter]
root_packages = ["{PACKAGE}"]
include_external_packages = true

[[tool.importlinter.contracts]]
name = "The contracts pack does not depend on the compliance pack built on it (engine ING-8c)"
type = "forbidden"
source_modules = ["{PACKAGE}.contracts"]
forbidden_modules = ["{PACKAGE}.compliance"]
'''


README = '''# RuleWright reference implementation

The contract and compliance domain packs that the RAG_Wright engine carried as its worked example, with the tests,
scripts, evaluations and docs built around them. Cut from the engine at commit `{commit}` (ADR-0150,
`docs/specs/engine-slimming/` in the engine repo). The engine keeps its full history; this repo starts fresh.

RuleWright, the product, has its own copy of these packs (`rulewright.packs`, RuleWright ADR-0025). This repo is the
reference implementation, kept runnable on the engine.

## Layout

- `src/rulewright_reference/`: the packs. `contracts` is the contract domain and `compliance` is built on it. Both
  import only the engine's public tiers. `load_reference_pack()` registers them.
- `tests/`: the packs' tests, including the halves split from engine tests in RX-2 (`*_reference_pack.py`).
- `scripts/`, `eval/`: the domain's corpus acquisition, ingestion, labelling, training and evaluation scripts.
- `docs/`: the domain's docs and evaluation records.

## Run

```sh
uv sync
uv run pytest                      # hermetic
uv run pytest -m "store and embed" # live: ArcadeDB and BGE-M3, with ARCADEDB_* in .env
```

The engine is a path dependency (`../RAG_Wright`, editable). Secrets go in `.env` only.

## Data

The corpora (CUAD, ACORD, EDGAR, the compliance set), their ArcadeDB databases and the trained classifier weights
are not in this repo. They live in Google Cloud Storage; `DATA.md` lists each object with its size and checksum, and
the command that restores them.
'''

GITIGNORE = """.venv/
__pycache__/
*.pyc
.env
data/
.pytest_cache/
.ruff_cache/
dist/
"""


def main(target: pathlib.Path) -> None:
    if target.exists() and any(target.iterdir()):
        sys.exit(f"{target} already has content; refusing to write into it")
    with INVENTORY.open() as f:
        rows = [r for r in csv.DictReader(f, delimiter="\t") if r["class"] == "move"]
    rows.append({"path": "docs/ARCHITECTURE_OVERVIEW.md"})  # the one `split` doc: its domain half goes too
    copied = 0
    for row in rows:
        src = ENGINE / row["path"]
        dst = target / destination(row["path"])
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.suffix in TEXT:
            dst.write_text(rewrite(src.read_text(encoding="utf-8"), src.suffix), encoding="utf-8")
        else:
            shutil.copy2(src, dst)
        copied += 1
    (target / "src" / PACKAGE / "__init__.py").write_text(PACKAGE_INIT, encoding="utf-8")
    # the test packages and helpers the moved tests rely on
    for init in [*ENGINE.glob("tests/**/__init__.py"), ENGINE / "tests" / "__init__.py", ENGINE / "eval" / "__init__.py"]:
        rel = init.relative_to(ENGINE)
        if (target / rel.parent).is_dir() and not (target / rel).exists():
            (target / rel).write_text("", encoding="utf-8")
    conftest = (ENGINE / "tests" / "conftest.py").read_text(encoding="utf-8")
    block = re.search(r'if os\.environ\.get\("RAG_TEST_WITHOUT_PACK"\) == "1":.*?\n    load_reference_pack\(\)\n',
                      conftest, re.S)
    conftest = conftest.replace(block.group(0), f"from {PACKAGE} import load_reference_pack  # noqa: E402\n\n"
                                                 "load_reference_pack()\n")
    (target / "tests" / "conftest.py").write_text(conftest, encoding="utf-8")
    shutil.copy2(ENGINE / "conftest.py", target / "conftest.py")
    version = re.search(r'^version = "([^"]+)"', (ENGINE / "pyproject.toml").read_text(), re.M).group(1)
    commit = subprocess.check_output(["git", "-C", str(ENGINE), "rev-parse", "--short", "HEAD"], text=True).strip()
    (target / "pyproject.toml").write_text(pyproject(version), encoding="utf-8")
    (target / "README.md").write_text(README.format(commit=commit), encoding="utf-8")
    (target / ".gitignore").write_text(GITIGNORE, encoding="utf-8")
    print(f"copied {copied} files to {target} (engine {version} at {commit})")


if __name__ == "__main__":
    main(pathlib.Path(sys.argv[1]))
