"""AG-C4 live: RLM as a mode on a real model, on a long input, beside the plain agent (ADR-0161).

A worker's one tool returns 400 free-text lab reports from five mills, the result of each test phrased several ways;
the question is which mill failed the most tests, and how many. The answer is computed from the seeded data. The same
question is put to an `rlm` worker (it acts by code, and may ask a sub-model about the pieces it chooses) and to a
`react` worker (the reports enter its context). Each run prints what it spent; the `rlm` run must be right.
About 40 model calls in all, each run's budget capped at 40.
"""

from __future__ import annotations

import asyncio
import dataclasses
import random
import re
import uuid
from collections import Counter
from types import SimpleNamespace
from typing import Any

import pytest

from rag_wright.models.profiles import ModelRole, model_for
from langchain_core.tools import StructuredTool
from pydantic import Field

from rag_wright.harness import (CodeActing, RunBudget, WhatTheRunSpent, WorkerReport, agent_chat_model,
                                build_chat_agent, start_run, worker_spec)
from tests.harness.fabric import _a_context, _fabric, _resources, _settings

pytestmark = pytest.mark.model

MODEL = model_for(ModelRole.GENERAL)  # the engine default (PS-99: deepseek-flash)
MILLS = ("Asha Mills", "Brightloom", "Cotton Crest", "Deccan Weaves", "Everfine")
TESTS = ("tensile strength", "pilling", "colourfastness to washing", "dimensional stability", "pH")
FAILED = ("failed", "did not meet the requirement", "was out of specification", "fell below the limit")
PASSED = ("passed", "met the requirement", "was within specification", "was comfortably inside the limit")


def _reports(n: int = 400) -> tuple[list[str], str, int]:
    """`n` reports, and the mill with the most failed tests and its count (one mill fails noticeably more)."""
    rng, failures, reports = random.Random(7), Counter(), []
    for i in range(n):
        mill = MILLS[i % len(MILLS)]
        odds = 0.35 if mill == "Deccan Weaves" else 0.2
        lines = []
        for test in rng.sample(TESTS, 3):
            failed = rng.random() < odds
            failures[mill] += failed
            lines.append(f"The {test} test {rng.choice(FAILED if failed else PASSED)}.")
        reports.append(f"Report {i + 1} (lot {rng.randint(1000, 9999)}, {mill}): " + " ".join(lines))
    (top, count), (_, second) = failures.most_common(2)
    assert count > second, "the seeded data has one clear answer"
    return reports, top, count


def _judged_reports(n: int = 240) -> tuple[list[str], str, int]:
    """Reports whose results must be judged: a reading against a limit, a grade against a requirement, or a remark
    with a negation. No word says "failed"; a keyword count is wrong, a reading is right."""
    rng, failures, reports = random.Random(11), Counter(), []

    def tensile(failed: bool) -> str:
        limit = rng.choice((15, 18, 20))
        value = round(limit - rng.uniform(0.5, 4) if failed else limit + rng.uniform(0.5, 6), 1)
        return f"Tensile strength read {value} N; the buyer's minimum is {limit} N."

    def shrinkage(failed: bool) -> str:
        limit = rng.choice((3, 4, 5))
        value = round(limit + rng.uniform(0.3, 3) if failed else limit - rng.uniform(0.3, 2.5), 1)
        return f"After washing it shrank {value}%, against an allowance of at most {limit}%."

    def colour(failed: bool) -> str:
        need = rng.choice((4, 3.5))
        grade = rng.choice((2, 2.5, 3)) if failed else rng.choice((4, 4.5, 5))
        return f"Colour change was graded {grade} on the grey scale, where {need} or better is required."

    def remark(failed: bool) -> str:
        return rng.choice(("The pilling result is not something the buyer can accept.",
                           "Seams opened under the slippage test, which is not acceptable.")) if failed else \
            rng.choice(("Nothing in the pilling result gives the buyer cause for concern.",
                        "The slippage test showed no seam opening at all."))

    for i in range(n):
        mill = MILLS[i % len(MILLS)]
        odds = 0.4 if mill == "Brightloom" else 0.2
        lines = []
        for check in rng.sample((tensile, shrinkage, colour, remark), 3):
            failed = rng.random() < odds
            failures[mill] += failed
            lines.append(check(failed))
        reports.append(f"Report {i + 1} ({mill}, lot {rng.randint(1000, 9999)}): " + " ".join(lines))
    (top, count), (_, second) = failures.most_common(2)
    assert count > second, "the seeded data has one clear answer"
    return reports, top, count


class _NoOperations:
    """The worker brings its own tool; the product exposes no operation."""

    def build(self, context: Any, resources: Any, *, only: Any = None) -> list[Any]:
        return []

    @property
    def exposed_names(self) -> set[str]:
        return set()


class MillFindings(WorkerReport):
    mill: str = Field(default="", description="The mill with the most failed tests")
    failures: int = Field(default=0, description="How many tests that mill failed")


def _ask(mode: str, reports: list[str]) -> tuple[str, Any, WhatTheRunSpent]:
    async def lab_reports() -> list[str]:
        """Every lab report this season, as text: one per lot, naming its mill and each test's result."""
        return reports

    def worker(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec(
            "report_worker", "Reads the season's lab reports and counts failed tests by mill.",
            "You count failed tests by mill across the season's lab reports. A test's result is stated in words; "
            "read each one. Report the mill with the most failed tests and that count.",
            [StructuredTool.from_function(coroutine=lab_reports, name="lab_reports")], MillFindings, ledger=ledger,
            definition=_fabric(), code=CodeActing(mode=mode, sub_model=MODEL, timeout_s=120, calls_per_program=60)
            if mode != "react" else None)

    definition = dataclasses.replace(_fabric(), surface=_NoOperations(), workers=(worker,), model_id_for=lambda settings: MODEL, routing=None,
                                     budget=RunBudget(model_calls=40, tool_calls=40))
    spent = WhatTheRunSpent()
    agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=definition, spent=spent,
                             model=agent_chat_model(SimpleNamespace(), MODEL))  # passed in: no profile gates it
    run = asyncio.run(start_run(agent, _a_context(), run_id=uuid.uuid4().hex,
                                message="Across this season's lab reports, which mill failed the most tests, and how "
                                        "many did it fail?"))
    return str(run.state["messages"][-1].content), run, spent


def _spend(spent: WhatTheRunSpent) -> str:
    (run,) = spent.runs.values()
    worker = run.tiers.get("report_worker")
    return (f"run {run.model_calls} model calls; worker {worker.model_calls} calls, "
            f"{worker.input_tokens} in / {worker.output_tokens} out tokens" if worker else "worker never ran")


def test_AN_RLM_WORKER_ANSWERS_ACROSS_A_LONG_INPUT_BESIDE_THE_PLAIN_AGENT() -> None:
    reports, mill, count = _reports()
    print(f"[rlm-live] start: {len(reports)} reports, {sum(map(len, reports))} chars; truth {mill} {count}",
          flush=True)
    seen: dict[str, bool] = {}
    for i, mode in enumerate(("rlm", "react"), start=1):
        answer, _run, spent = _ask(mode, reports)
        numbers = {int(n) for n in re.findall(r"\b\d+\b", answer)}
        seen[mode] = mill in answer and count in numbers
        print(f"[rlm-live] {i}/2 {mode}: {'RIGHT' if seen[mode] else 'WRONG'}; {_spend(spent)}; "
              f"answer: {answer[:240]!r}", flush=True)
    assert seen["rlm"], f"the rlm worker should name {mill} with {count} failed tests"


def test_AN_RLM_WORKER_JUDGES_REPORTS_A_KEYWORD_COUNT_CANNOT() -> None:
    """Results that must be read: readings against limits, grades against requirements, negations. The `rlm` worker
    must be right; the plain agent is measured beside it."""
    reports, mill, count = _judged_reports()
    print(f"[rlm-judged] start: {len(reports)} reports, {sum(map(len, reports))} chars; truth {mill} {count}",
          flush=True)
    seen: dict[str, bool] = {}
    for i, mode in enumerate(("rlm", "react"), start=1):
        answer, _run, spent = _ask(mode, reports)
        numbers = {int(n) for n in re.findall(r"\b\d+\b", answer)}
        seen[mode] = mill in answer and count in numbers
        print(f"[rlm-judged] {i}/2 {mode}: {'RIGHT' if seen[mode] else 'WRONG'}; {_spend(spent)}; "
              f"answer: {answer[:240]!r}", flush=True)
    assert seen["rlm"], f"the rlm worker should name {mill} with {count} failed tests"
