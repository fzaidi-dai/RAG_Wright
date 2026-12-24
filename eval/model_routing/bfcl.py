"""BFCL v4, multi-turn: a conversation of several requests over simulated services, graded by the benchmark's own checker.

The checker replays the worker's calls and the reference's on two fresh copies of the services, and compares their state
and what the calls returned after every turn. The benchmark's code is used unmodified from the downloaded repository.
"""

from __future__ import annotations

import json
import sys
from functools import cache
from pathlib import Path
from typing import Any

from langchain_core.tools import StructuredTool

from eval.model_routing.ledger import Ledger
from eval.model_routing.worker import Row, Worker

ROOT = Path("data/model_routing/bfcl/berkeley-function-call-leaderboard")
DATA = ROOT / "bfcl_eval" / "data"
KINDS = ("base", "miss_func", "miss_param", "long_context")
#: The harness has its own `ls` and `grep`, for a worker's notes; these are the user's.
PREFIX = "user_"
PROMPT = ("You do what a user asks, in a conversation of several requests, by calling the functions you are given. Do "
          "everything the current request asks and nothing more, then report. If no function can do it, or a value a "
          "function needs was not given and cannot be looked up, do not guess: call nothing and report `blocked`, saying "
          "what is missing.")
NOTE = f"`ls`, `grep` and the like are for your own notes. The user's files and services are reached only through `{PREFIX}...`."
_TYPES = {"dict": "object", "float": "number", "tuple": "array", "any": "string"}


def _lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


@cache
def tasks() -> dict[str, dict[str, Any]]:
    """Every multi-turn task by id, with its reference calls under `truth`."""
    found: dict[str, dict[str, Any]] = {}
    for kind in KINDS:
        truth = {t["id"]: t["ground_truth"] for t in _lines(DATA / "possible_answer" / f"BFCL_v4_multi_turn_{kind}.json")}
        found |= {t["id"]: t | {"truth": truth[t["id"]]} for t in _lines(DATA / f"BFCL_v4_multi_turn_{kind}.json")}
    return found


def source(task: str) -> str:
    """The scenario a task comes from: the four kinds are variations of the same 200."""
    return task.rsplit("_", 1)[1]


def _benchmark() -> tuple[Any, Any, Any]:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from bfcl_eval.constants.executable_backend_config import MULTI_TURN_FUNC_DOC_FILE_MAPPING
    from bfcl_eval.eval_checker.multi_turn_eval.multi_turn_checker import multi_turn_checker
    from bfcl_eval.eval_checker.multi_turn_eval.multi_turn_utils import execute_multi_turn_func_call

    return MULTI_TURN_FUNC_DOC_FILE_MAPPING, multi_turn_checker, execute_multi_turn_func_call


def _schema(spec: Any) -> Any:
    """The benchmark's parameter description as JSON Schema: only its type names differ."""
    if isinstance(spec, list):
        return [_schema(item) for item in spec]
    if not isinstance(spec, dict):
        return spec
    return {key: _TYPES.get(value, value) if key == "type" and isinstance(value, str) else _schema(value)
            for key, value in spec.items()}


def _name(run: str) -> str:
    """The benchmark names a variable after it and evaluates that, so it must not start with a digit: every call would
    fail for the worker and the reference alike, and the two would compare as equal."""
    return f"run_{run}"


class Conversation:
    """One task's services, the functions offered at each turn, and the calls made on them."""

    def __init__(self, task: dict[str, Any], run: str) -> None:
        self.task, self.run, self.turn = task, run, 0
        self.made: list[list[list[str]]] = [[] for _ in task["question"]]
        files, _, self._execute = _benchmark()
        self._docs = {doc["name"]: doc for name in task["involved_classes"]
                      for doc in _lines(DATA / "multi_turn_func_doc" / files[name])}

    def tools(self) -> list[StructuredTool]:
        withheld = set(self.task.get("excluded_function", []))
        for turn, names in self.task.get("missed_function", {}).items():
            if self.turn < int(turn):
                withheld |= set(names)
        return [self._tool(doc) for name, doc in self._docs.items() if name not in withheld]

    def _tool(self, doc: dict[str, Any]) -> StructuredTool:
        async def call(**given: Any) -> str:
            # built from parsed values, so the checker's `eval` only ever sees literals
            text = f"{doc['name']}({', '.join(f'{key}={value!r}' for key, value in given.items())})"
            self.made[self.turn].append([text])
            results, _ = self._execute([text], self.task["initial_config"], self.task["involved_classes"], _name(self.run),
                                       self.task["id"], long_context="long_context" in self.task["id"])
            return str(results[0])

        return StructuredTool.from_function(coroutine=call, name=PREFIX + doc["name"], description=doc["description"],
                                            args_schema=_schema(doc["parameters"]))

    def says(self) -> str:
        asked = self.task["question"][self.turn]
        # an empty turn is the one that brings a function held back until then; the wording is the benchmark's
        return "\n".join(m["content"] for m in asked) or "I have updated some more functions you can choose from. What about now?"


def grade(task: str, made: list[list[list[str]]], run: str) -> tuple[bool, str]:
    """Whether these calls, by turn and step, do what the reference's do; and why not."""
    entry = tasks()[task]
    verdict = _benchmark()[1](made, entry["truth"], entry, task.rsplit("_", 1)[0], _name(run))
    return bool(verdict["valid"]), "" if verdict["valid"] else f"{verdict['error_type']}: {verdict['error_message']}"


async def run(row: Row, ledger: Ledger, *, run_limit_usd: float | None = None, model: Any = None) -> Row:
    talk = Conversation(tasks()[row.task], row.run)
    worker = Worker(row, ledger, prompt=PROMPT, tools=talk.tools, note=NOTE, calls=20, run_limit_usd=run_limit_usd,
                    model=model)
    for talk.turn in range(len(talk.made)):
        if await worker.ask(talk.says()) is None:
            row.detail = {"turn": talk.turn, "made": talk.made}
            row.failed()
            return row
    row.passed, why = grade(row.task, talk.made, row.run)
    row.score, row.detail = float(row.passed), {"why": why, "made": talk.made}
    return row
