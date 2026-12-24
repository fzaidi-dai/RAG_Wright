"""Which tasks a campaign runs, fixed in `sample.json` and in git, so every campaign and every model gets the same ones.

    uv run python -m eval.model_routing.sample     # writes sample.json again: the same file while the data is the same

Each benchmark's tasks are split in two halves that share no source (a BFCL scenario, an mtRAG conversation, a workbook
project): a router is tuned on one and measured once on the other. The order inside a half is random, so its first few
tasks are a sample of it.
"""

from __future__ import annotations

import json
import random
import re
from collections import defaultdict
from pathlib import Path

from eval.model_routing import bfcl, harbor_bench, mtrag

FILE = Path(__file__).with_name("sample.json")
HALVES = ("tuning", "held_out")
#: Terminal tasks left out: an image over 1 GB (each is fetched for every container), or a time limit over 30 minutes.
BIG_OR_LONG = Path(__file__).with_name("terminal_left_out.txt")


def draw() -> dict[str, dict[str, list[str]]]:
    left_out = set(BIG_OR_LONG.read_text().split())
    rng = random.Random(20261224)
    # one variation of each scenario, the four kinds in turn
    scenarios = rng.sample(range(200), 80)
    conversations = defaultdict(list)
    for task in mtrag.tasks():
        conversations[mtrag.source(task)].append(task)
    return {
        "bfcl": _halves(rng, [f"multi_turn_{bfcl.KINDS[n % 4]}_{s}" for n, s in enumerate(scenarios)], bfcl.source, 80),
        "mtrag": _halves(rng, [rng.choice(conversations[c]) for c in rng.sample(sorted(conversations), 80)], mtrag.source, 80),
        "terminal": _halves(rng, sorted(set(harbor_bench.TERMINAL.tasks) - left_out), harbor_bench.source, 50),
        "sheets": _halves(rng, sorted(harbor_bench.SHEETS.tasks), harbor_bench.source, 50),
    }


def _halves(rng: random.Random, tasks: list[str], source: object, count: int) -> dict[str, list[str]]:
    """`count` tasks in two halves of equal size, taking sources in turn so none dominates."""
    of = defaultdict(list)
    for task in rng.sample(tasks, len(tasks)):
        of[source(task)].append(task)
    sources = sorted(of, key=lambda s: (_kind(of[s][0]), rng.random()))  # so each kind is dealt evenly to the halves
    halves = {}
    for n, half in enumerate(HALVES):
        mine, taken = [of[s] for s in sources[n::2]], []
        while len(taken) < count // 2 and any(mine):
            taken += [tasks_of.pop() for tasks_of in mine if tasks_of]
        halves[half] = rng.sample(taken, min(count // 2, len(taken)))
    return halves


def _kind(task: str) -> str:
    named = re.match(r"multi_turn_[a-z_]+|debugging|template|financial-model", task)
    return named[0] if named else ""


def load() -> dict[str, dict[str, list[str]]]:
    return json.loads(FILE.read_text())


if __name__ == "__main__":
    FILE.write_text(json.dumps(draw(), indent=1) + "\n")
