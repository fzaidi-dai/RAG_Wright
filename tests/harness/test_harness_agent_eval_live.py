"""EF-5 live: answers judged wrong become an eval that fails on the faulty agent and passes on the fixed one
(docs/specs/agent-run-evals/plan.md; about 50 calls, capped at $0.25).

The agent is the plate inspection desk (`examples/agent_quickstart.py`), opened at its worker, on public data. The planted
fault is a tool that gives the first 1,000 of 1,941 plates, a page nobody asked the rest of. The file is sorted by fault, so
questions on the first kinds stay right and the others go wrong. What is right is computed from the data by plain code.
"""

from __future__ import annotations

import asyncio
import functools
import statistics
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import openpyxl
import pytest

import examples.agent_quickstart as desk
from rag_wright.api import (InMemorySpend, SpendCap, SpendLimits, arun_eval, checked_by, compare_evals, measure_usage,
                            score_answers)
from rag_wright.harness import (AgentDoor, FileTrajectories, RunVerdict, agent_task, judged_turns, load_cases,
                                record_verdict, register_trajectory_store, write_cases)

pytestmark = pytest.mark.model

#: The default model at a named version: a cap needs a price, and the newest one's changes.
MODEL = "deepseek-v4.1-flash"
ALL, PAGE = desk.plates(), 1_000
CONTEXT = desk.DeskContext(organisation="acme-steel", line="line-1")
QUESTIONS = {
    "How many plates were inspected?": lambda rows: len(rows),
    "What percentage of the plates are steel type A300?":
        lambda rows: 100 * sum(p["TypeOfSteel_A300"] for p in rows) / len(rows),
    "How many plates have the Bumps fault?": lambda rows: sum(p["fault"] == "Bumps" for p in rows),
    "How many plates have the Stains fault?": lambda rows: sum(p["fault"] == "Stains" for p in rows),
    "What is the mean Pixels_Areas of plates with the Pastry fault?":
        lambda rows: statistics.fmean(p["Pixels_Areas"] for p in rows if p["fault"] == "Pastry"),
}


def close(expected: Any, value: Any) -> bool:
    return value is not None and abs(float(value) - float(expected)) <= 0.01 * abs(float(expected))


BROKEN = {question for question, answer in QUESTIONS.items() if not close(answer(ALL), answer(ALL[:PAGE]))}


def door_of_the_desk() -> AgentDoor:
    return AgentDoor(definition=desk.DEFINITION, resources_for=lambda context: None, entry="worker", worker="inspection_worker",
                     settings=SimpleNamespace(agent_model=MODEL),
                     spend=SpendLimits(caps=(SpendCap(0.25, "month"),), store=InMemorySpend()))


async def ask_and_judge(door: AgentDoor, questions: list[str]) -> None:
    """The faulty agent in use, and each answer judged."""
    async def one(number: int, question: str) -> None:
        run = await door.ask(CONTEXT, question, run_id=f"run-{number}")
        report = run.state["structured_response"]
        passed = close(QUESTIONS[question](ALL), report.value)
        await asyncio.to_thread(record_verdict, CONTEXT.scope, f"run-{number}",
                                RunVerdict(passed=passed, by="code", why="" if passed else "Not what the data says."))
        print(f"[record] run-{number} passed={passed} value={report.value} {question}", flush=True)

    await asyncio.gather(*(one(number, question) for number, question in enumerate(questions, 1)))


def complete(file: Path) -> None:
    """The reviewer: what each request should give, and the check that says so."""
    book = openpyxl.load_workbook(file)
    header, *rows = book.active.iter_rows()
    at = {cell.value: number for number, cell in enumerate(header)}
    for row in rows:
        row[at["Expected"]].value = QUESTIONS[row[at["Request"]].value](ALL)
        row[at["Check"]].value = "within_one_percent"
    book.save(file)


def test_ANSWERS_JUDGED_WRONG_BECOME_AN_EVAL_THAT_PROVES_THE_FIX(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = FileTrajectories(tmp_path / "runs")
    register_trajectory_store(store)
    door, checks = door_of_the_desk(), {"within_one_percent": lambda case, answer: close(case.expected, answer["value"])}
    right = checked_by(checks)
    scorer = functools.partial(score_answers, right=right)

    def evaluated(gold: Any) -> Any:
        task = agent_task(door, lambda case: CONTEXT, may_run={"read_plates"}, cap_usd=0.25)
        return arun_eval(gold, task, [scorer], repeats=2, concurrency=5, progress=lambda line: print(line, flush=True))

    async def the_whole_way() -> tuple[Any, Any, Any]:
        monkeypatch.setattr(desk, "plates", lambda: ALL[:PAGE])
        await ask_and_judge(door, list(QUESTIONS))
        wrong, passed = judged_turns(CONTEXT.scope), judged_turns(CONTEXT.scope, passed=True)
        assert {turn.request for turn in wrong} == BROKEN and {t.request for t in passed} == set(QUESTIONS) - BROKEN
        write_cases([*wrong, *passed], tmp_path / "cases.xlsx")
        complete(tmp_path / "cases.xlsx")
        gold = load_cases(tmp_path / "cases.xlsx", name="desk", version="1", checks=checks)
        before = await evaluated(gold)
        monkeypatch.setattr(desk, "plates", lambda: ALL)
        return gold, before, await evaluated(gold)

    try:
        with measure_usage() as used:
            gold, before, after = asyncio.run(the_whole_way())
    finally:
        register_trajectory_store(None)
        print(f"[usage] calls={used.calls} cost=${used.cost_usd:.4f} without_cost={used.calls_without_cost}")
    changed = compare_evals(gold, before, after, right)
    print(changed.model_dump_json(indent=1))
    asked = {item.id: item.input["request"] for item in gold.items}
    assert {asked[ident] for ident in changed.by_change["fixed"]} == BROKEN
    assert {asked[ident] for ident in changed.by_change["still_right"]} == set(QUESTIONS) - BROKEN
    assert (before.passed, after.passed) == (False, True)
