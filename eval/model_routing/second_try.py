"""Does a second try on a cheap model pay? (WP-10b)

A cheap model does a task and a judge reads its answer. When the judge rejects it, the same model tries again with the
judge's reasons, and a strong model gets the task with the same reasons, so the two can be compared on the same task. The
words each is given are the engine's own, as a `Cascade` would say them.

    uv run --env-file .env python -m eval.model_routing.second_try run <name> --take 3
    uv run --env-file .env python -m eval.model_routing.second_try run <name>          # the rest
    uv run python -m eval.model_routing.second_try report <name>

The tasks are BFCL's single requests: choose the functions and fill in their arguments. Its own checker marks them, for
free. Every model call, the judge's included, is held in the ledger first: neither limit can be passed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
import types
from collections import Counter, defaultdict
from functools import cache
from pathlib import Path
from typing import Any
from unittest.mock import patch

from pydantic import BaseModel, Field

from eval.model_routing.bfcl import DATA, ROOT, _lines
from eval.model_routing.ledger import Ledger, LimitReached, PayFirst
from eval.model_routing.worker import MAX_TOKENS, Row, Worker
from rag_wright.api import measure_usage
from rag_wright.harness import Checked, Judge, WorkerReport, models
from rag_wright.harness.decider import Decider
from rag_wright.harness.judging import Called
from rag_wright.harness.patterns import _rejected, brief_after

RUNS = Path("data/model_routing/runs")
LIMIT_USD, MOST_CALLS, MOST_REJECTED = 2.0, 880, 40
KINDS = {"live_multiple": 40, "parallel_multiple": 20, "live_parallel_multiple": 20}
#: Each cheap model, and the judge that writes its reasons: the other one, since a model misses its own mistakes.
CHEAP = {"qwen4-35b": "deepseek-v4.1-flash", "deepseek-v4.1-flash": "qwen4-35b"}
STRONG = "gemini-4-neon"
#: A judge is shown 8,000 characters of one result: a task with more documentation than that would be judged on part of it.
DOCS = 7_500
#: More than any judgement here costs on the decision model ($0.042 a million tokens).
DECISION_HOLD = 0.002

PROMPT = ("You are given functions and a request. Say which calls do exactly what the request asks: `calls`, each with the "
          "function's name and its arguments by name, in the types the function's description gives. Make one call for "
          "each thing asked. Leave out an optional argument the request says nothing of. You cannot run the functions: "
          "report `done` with the calls.")
CRITERIA = {
    "functions": "The calls in the report are the ones the task asks for: the right function for each thing asked, none "
                 "missing and none extra.",
    "values": "Every argument's value is what the task says, in the type and form the function's description asks for.",
    "complete": "Every required argument is there, and every optional argument the task gives a value for.",
    "nothing_invented": "No argument has a value that neither the task nor the function's description gives.",
}


class Call(BaseModel):
    function: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class Calls(WorkerReport):
    calls: list[Call] = Field(default_factory=list)


# --- the tasks and their checker ------------------------------------------------------------------------------------


@cache
def _all() -> dict[str, dict[str, Any]]:
    found = {}
    for kind in KINDS:
        truth = {t["id"]: t["ground_truth"] for t in _lines(DATA / "possible_answer" / f"BFCL_v4_{kind}.json")}
        found |= {t["id"]: t | {"truth": truth[t["id"]], "kind": kind} for t in _lines(DATA / f"BFCL_v4_{kind}.json")}
    return found


@cache
def _checker() -> Any:
    """The benchmark's own, unmodified. It also imports its model clients and its Java and JavaScript parsers, which are
    not installed and which Python functions do not need."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    plain = types.SimpleNamespace(underscore_to_dot=False)
    needless = {"bfcl_eval.constants.model_config": {"MODEL_CONFIG_MAPPING": defaultdict(lambda: plain)}}
    for lang in ("java", "js"):
        needless[f"bfcl_eval.eval_checker.ast_eval.type_convertor.{lang}_type_converter"] = {f"{lang}_type_converter": None}
    stood_in = {}
    for name, holds in needless.items():
        stood_in[name] = types.ModuleType(name)
        vars(stood_in[name]).update(holds)
    with patch.dict(sys.modules, stood_in):
        from bfcl_eval.constants.enums import Language
        from bfcl_eval.eval_checker.ast_eval.ast_checker import ast_checker
    return lambda task, said: ast_checker(task["function"], said, task["truth"], Language.PYTHON, task["kind"], "m")


def grade(task_id: str, calls: list[dict[str, Any]]) -> tuple[bool, str]:
    """Whether these are the calls the benchmark expects, and why not."""
    said = [{call["function"]: call["arguments"]} for call in calls]
    verdict = _checker()(_all()[task_id], said)
    return bool(verdict["valid"]), "" if verdict["valid"] else f"{verdict['error_type']}: {verdict['error']}"[:600]


def reference(task_id: str) -> list[dict[str, Any]]:
    """The expected calls, with the first value allowed for each argument."""
    def pick(allowed: list) -> Any:
        return plain(next(value for value in allowed if value != ""))

    def plain(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: pick(allowed) for key, allowed in value.items() if "" not in allowed}
        return [plain(one) for one in value] if isinstance(value, list) else value

    return [{"function": name, "arguments": plain(arguments)} for one in _all()[task_id]["truth"]
            for name, arguments in one.items()]


@cache
def tasks() -> tuple[str, ...]:
    """The 80, the same each time: no two with the same functions, and each one whose reference its checker passes."""
    rng, chosen = random.Random(20261225), []
    for kind, count in KINDS.items():
        seen, mine = set(), []
        for task_id in rng.sample(ids := [t for t, task in _all().items() if task["kind"] == kind], len(ids)):
            task = _all()[task_id]
            about = json.dumps(task["function"])
            plain = [m["role"] for turn in task["question"] for m in turn] == ["user"]
            if len(mine) < count and plain and len(about) <= DOCS and about not in seen and grade(task_id, reference(task_id))[0]:
                seen.add(about)
                mine.append(task_id)
        chosen += mine
    return tuple(rng.sample(chosen, len(chosen)))


# --- what is spent --------------------------------------------------------------------------------------------------


class Capped(Ledger):
    """A ledger that also refuses a call past the number agreed."""

    def __init__(self, path: Path, limit_usd: float, most_calls: int) -> None:
        super().__init__(path, limit_usd)
        self.most_calls = most_calls

    def hold(self, run: str, what: str, usd: float) -> int:
        if self.total() >= self.most_calls:
            raise LimitReached(f"{self.most_calls} calls were agreed, and all are made")
        return super().hold(run, what, usd)

    def total(self) -> int:
        with self._open() as db:
            return db.execute("SELECT COUNT(*) FROM charges").fetchone()[0]


class PaidDecider(Decider):
    """The decision model, whose calls are held in the ledger too."""

    def __init__(self, ledger: Ledger) -> None:
        super().__init__()
        self.paid_from = ledger

    async def yes_no(self, run: str, state: Any, questions: Any) -> dict[str, float] | None:
        charge = self.paid_from.hold(run, "decision model", DECISION_HOLD)
        with measure_usage() as used:
            held = await super().yes_no(run, state, questions)
        if used.calls and not used.calls_without_cost:
            self.paid_from.settle(charge, used.cost_usd)
        return held


def judges_pay(ledger: Ledger) -> Any:
    """While this is entered, the models a `Judge` makes hold their cost first."""
    make = models.agent_chat_model

    def paid(settings: Any, model_id: str, **more: Any) -> Any:
        made = make(settings, model_id, **more)
        guard = PayFirst(ledger, "judge", model_id)
        return made.model_copy(update={"max_tokens": MAX_TOKENS, "callbacks": [*(made.callbacks or []), guard]})

    return patch.object(models, "agent_chat_model", paid)


# --- one task on one cheap model ------------------------------------------------------------------------------------


def _docs(task: dict[str, Any]) -> str:
    return json.dumps(task["function"], ensure_ascii=False)


def asks(task: dict[str, Any]) -> str:
    return f"Functions:\n\n{_docs(task)}\n\nRequest:\n\n{task['question'][0][0]['content']}"


class Attempts:
    """One worker and what each of its tries came to."""

    def __init__(self, task_id: str, model: str, ledger: Ledger, made: Any = None) -> None:
        self.task_id, self.row = task_id, Row("second_try", task_id, model, 0)
        # for both tries together: at 4, three second tries of WP-10b were cut off after two calls
        self.worker = Worker(self.row, ledger, prompt=PROMPT, calls=10, model=made, report=Calls)

    async def go(self, message: str) -> dict[str, Any]:
        spent, called = self.row.usd, self.row.calls
        report = await self.worker.ask(message)
        if self.row.broke:
            raise RuntimeError(self.row.outcome)
        calls = report.model_dump(mode="json")["calls"] if report is not None else []
        right, why = grade(self.task_id, calls) if self.row.outcome == "done" else (False, self.row.outcome)
        return {"outcome": self.row.outcome, "calls": calls, "right": right, "why": why, "run": self.row.run,
                "usd": self.row.usd - spent, "model_calls": self.row.calls - called}


async def judged(task_id: str, model: str, attempt: dict[str, Any], decider: Any, nth: int, judge: Judge) -> dict[str, Any]:
    task = _all()[task_id]
    answer = Checked("worker", model, task["question"][0][0]["content"], Calls(status="done", calls=attempt["calls"]), None,
                     f"{attempt['run']}-{nth}", (Called("the_functions_offered", {}, _docs(task)),))
    said = await judge.judge(answer, decider=decider)
    if any(found.by == "nobody" for found in said.findings):
        raise RuntimeError(f"the judge could not be asked: {said.why}")
    return {"accepted": said.accepted, "why": said.why, "usd": said.cost_usd, "model_calls": said.model_calls,
            "by": {f.criterion: [f.met, f.by] for f in said.findings}}


async def one(task_id: str, model: str, ledger: Ledger, *, may_go_on: Any, made: Any = None, strong: Any = None,
              judge: Judge | None = None, decider: Any = None, strong_gate: Any = None) -> dict[str, Any]:
    """The first try, its judgement, and for one that was rejected both ways on from there."""
    judge, decider = judge or Judge(CRITERIA, model_id=CHEAP[model]), decider or PaidDecider(ledger)
    task, worker = _all()[task_id], Attempts(task_id, model, ledger, made)
    row: dict[str, Any] = {"task": task_id, "kind": task["kind"], "model": model, "first": await worker.go(asks(task))}
    if row["first"]["outcome"] != "done":
        return row  # nothing to judge: a cascade moves it up whatever `tries` is
    row["judged"] = await judged(task_id, model, row["first"], decider, 1, judge)
    if row["judged"]["accepted"] or not may_go_on():
        return row

    async def again() -> None:
        row["second"] = await worker.go(_rejected(row["judged"]["why"]))
        if row["second"]["outcome"] == "done" and row["second"]["calls"] != row["first"]["calls"]:
            row["judged_again"] = await judged(task_id, model, row["second"], decider, 2, judge)

    async def up() -> None:
        async with strong_gate or asyncio.Semaphore(1):
            brief = brief_after(asks(task), [f"its report did not pass the check: {row['judged']['why']}"],
                                Calls(status="done", calls=row["first"]["calls"]), [])
            row["strong"] = await Attempts(task_id, STRONG, ledger, strong).go(brief)

    await asyncio.gather(again(), up())
    return row


# --- the campaign ---------------------------------------------------------------------------------------------------


def kept(folder: Path) -> list[dict[str, Any]]:
    file = folder / "rows.jsonl"
    rows = [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []
    return [row for row in rows if "error" not in row]


async def run(name: str, take: int | None, at_once: int = 8) -> None:
    folder = RUNS / name
    folder.mkdir(parents=True, exist_ok=True)
    ledger = Capped(folder / "ledger.db", LIMIT_USD, MOST_CALLS)
    before = kept(folder)
    done = {(row["task"], row["model"]) for row in before}
    wanted = [(task, model) for task in tasks()[:take] for model in CHEAP if (task, model) not in done]
    rejected, finished, stop = sum("second" in row for row in before), 0, False
    gate, strong_gate = asyncio.Semaphore(at_once), asyncio.Semaphore(2)
    print(f"[second_try] {len(wanted)} to do", flush=True)

    def may_go_on() -> bool:
        nonlocal rejected
        rejected += 1
        return rejected <= MOST_REJECTED

    async def go(task: str, model: str) -> None:
        nonlocal finished, stop
        async with gate:
            if stop:
                return
            try:
                row = await one(task, model, ledger, may_go_on=may_go_on, strong_gate=strong_gate)
            except Exception as error:  # noqa: BLE001 - one that breaks must not lose the others; it is done again
                row = {"task": task, "model": model, "error": f"{type(error).__name__}: {error}"[:400]}
                stop = stop or "LimitReached" in row["error"]
            with (folder / "rows.jsonl").open("a") as file:
                file.write(json.dumps(row) + "\n")
            finished += 1
            print(f"[second_try] {finished}/{len(wanted)} {task[:34]} {model} {_line(row)} | {ledger.total()} calls "
                  f"${ledger.spent():.3f}", flush=True)

    with judges_pay(ledger):
        await asyncio.gather(*(go(*each) for each in wanted))
    print(f"[second_try] END {finished}/{len(wanted)}{' STOPPED by a limit' if stop else ''}", flush=True)


def _line(row: dict[str, Any]) -> str:
    if "error" in row:
        return row["error"][:160]
    said = [f"first {'right' if row['first']['right'] else 'WRONG'}"]
    said += ["accepted" if row["judged"]["accepted"] else "rejected"] if "judged" in row else [row["first"]["outcome"]]
    return ", ".join(said + [f"{way} {'right' if row[way]['right'] else 'WRONG'}" for way in ("second", "strong") if way in row])


def report(rows: list[dict[str, Any]]) -> str:
    """What was measured, for each cheap model and for both."""
    lines = []
    for model in (*CHEAP, None):
        of = [row for row in rows if model in (None, row["model"])]
        checked = [row for row in of if "judged" in row]
        judge = Counter((r["first"]["right"], r["judged"]["accepted"]) for r in checked)
        both = [row for row in checked if "second" in row and "strong" in row]
        lines += [f"## {model or 'both'}", f"first tries {len(of)}, right {sum(r['first']['right'] for r in of)}, not judged "
                  f"{len(of) - len(checked)}", f"judge: right accepted {judge[True, True]}, right rejected {judge[True, False]}, "
                  f"wrong accepted {judge[False, True]}, wrong rejected {judge[False, False]}"]
        for title, some in (("all rejected", both), ("rejected and wrong", [r for r in both if not r["first"]["right"]]),
                            ("rejected but right", [r for r in both if r["first"]["right"]])):
            taken = [r for r in some if r.get("judged_again", {}).get("accepted")]
            lines.append(
                f"{title} {len(some)}: second right {sum(r['second']['right'] for r in some)}, accepted {len(taken)} (of them "
                f"right {sum(r['second']['right'] for r in taken)}), same again "
                f"{sum(r['second']['calls'] == r['first']['calls'] for r in some)}; strong right "
                f"{sum(r['strong']['right'] for r in some)}")
        if both:
            second, again, strong = (sum(r.get(part, {}).get("usd", 0.0) for r in both) / len(both)
                                     for part in ("second", "judged_again", "strong"))
            up = [r for r in both if not r.get("judged_again", {}).get("accepted")]
            retried = sum(r["strong" if r in up else "second"]["right"] for r in both)
            cost = second + again + sum(r["strong"]["usd"] for r in up) / len(both)
            lines += [f"per rejected answer: second ${second:.5f}, judging it ${again:.5f}, strong ${strong:.5f}",
                      f"straight to the strong model: right {sum(r['strong']['right'] for r in both)} of {len(both)}, "
                      f"${strong:.5f} each",
                      f"second try first, then the strong one: right {retried} of {len(both)}, ${cost:.5f} each"]
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("run", "report"))
    parser.add_argument("name")
    parser.add_argument("--take", type=int)
    given = parser.parse_args()
    if given.what == "run":
        asyncio.run(run(given.name, given.take))
    print(report(kept(RUNS / given.name)))


if __name__ == "__main__":
    main()
