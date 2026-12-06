"""RX-2: run the tests that stay in the engine as if the reference pack were already gone.

Skips every test file the inventory marks `move` (they leave with the pack) and runs the rest with
`RAG_TEST_WITHOUT_PACK=1` (tests/conftest.py), under which any import of `rag_wright.packs` fails and only the engine's
own capabilities are registered. Extra arguments go to pytest.
Run: `UV_NO_SYNC=1 uv run python docs/specs/engine-slimming/without_pack.py -q`.
"""
import csv
import os
import pathlib
import subprocess
import sys

INV = pathlib.Path(__file__).with_name("inventory.tsv")
with INV.open() as f:
    moving = [r["path"] for r in csv.DictReader(f, delimiter="\t")
              if r["class"] == "move" and r["path"].endswith(".py") and r["path"].startswith(("tests/", "eval/"))]
ignores = [f"--ignore={p}" for p in moving if pathlib.Path(p).exists()]
env = {**os.environ, "RAG_TEST_WITHOUT_PACK": "1"}
sys.exit(subprocess.call([sys.executable, "-m", "pytest", *ignores, *sys.argv[1:]], env=env))
