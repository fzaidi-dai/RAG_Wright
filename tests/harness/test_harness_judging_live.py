"""WP-6 live: `Same` and `Judge` on their gold set, and a judge in a cascade (about 50 calls, under $0.05).

What must never happen is one-sided: two answers that differ in a fact called the same, or a wrong report accepted.
A same pair told apart, or a good report sent back, costs a further attempt.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from rag_wright.api import measure_usage
from rag_wright.harness import Called, Checked, Judge, RunOutcome, Same, WorkerReport
from tests.harness.test_harness_cascade_live import _ask

pytestmark = pytest.mark.model

GOLD = json.loads((Path(__file__).parent / "data" / "judging_gold.json").read_text())
#: Another model than the workers' in the cascade below.
JUDGES_MODEL = "qwen4-35b"
AT_ONCE = 6


class Found(WorkerReport):
    finding: str


def _found(text: str) -> Found:
    return Found(status="done", finding=text)


def _all(what: str, cases: list[dict], one: Any) -> list[Any]:
    gate, done = asyncio.Semaphore(AT_ONCE), []

    async def held(case: dict) -> Any:
        async with gate:
            result = await one(case)
        done.append(case["id"])
        print(f"[{what}] {len(done)}/{len(cases)} {case['id']}: {result}", flush=True)
        return result

    async def every() -> list[Any]:
        return await asyncio.gather(*(held(case) for case in cases))

    with measure_usage() as usage:
        results = asyncio.run(every())
    print(f"[{what}] {usage.calls} calls, ${usage.cost_usd:.4f}", flush=True)
    return results


def test_NO_TWO_ANSWERS_THAT_DIFFER_IN_A_FACT_ARE_CALLED_THE_SAME() -> None:
    rule, pairs = Same(meaning=("finding",)), GOLD["pairs"]
    said = _all("same", pairs, lambda c: rule.same(_found(c["first"]), _found(c["second"]), task=c["task"]))

    wrong = [c["id"] for c, same in zip(pairs, said, strict=True) if same and not c["same"]]
    missed = [c["id"] for c, same in zip(pairs, said, strict=True) if c["same"] and not same]
    print(f"[same] called the same though they differ: {wrong}; told apart though they are the same: {missed}")
    assert not wrong and len(missed) <= 2


def test_NO_WRONG_REPORT_IS_ACCEPTED() -> None:
    async def one(case: dict) -> Any:
        return await Judge(case["criteria"], model_id=JUDGES_MODEL).judge(Checked(
            "reader", "one", case["task"], _found(case["finding"]), None, "",
            tuple(Called(**call) for call in case["evidence"])))

    reports = GOLD["reports"]
    judged = _all("judge", reports, one)
    accepted = [c["id"] for c, found in zip(reports, judged, strict=True) if c["wrong"] and found.accepted]
    sent_back = [c["id"] for c, found in zip(reports, judged, strict=True) if not c["wrong"] and not found.accepted]
    print(f"[judge] wrong and accepted: {accepted}; good and sent back: {sent_back}")
    assert not accepted and len(sent_back) <= 1


def test_IN_A_REAL_RUN_A_JUDGE_READS_WHAT_THE_TOOLS_RETURNED() -> None:
    seen: list[Checked] = []

    def note(answer: Checked) -> None:
        seen.append(answer)

    judge = Judge({"supported": "Every id in `swatches` is in a tool's result."}, model_id=JUDGES_MODEL, check=note)
    run, spent = _ask(judge, "worker", "Match: cotton poplin, 120 gsm.")

    first = spent.patterns[0].attempts[0]
    assert run.outcome is RunOutcome.COMPLETE and first.judged.accepted, spent.patterns
    assert seen[0].evidence and spent.tiers["matcher/judge"].model_calls >= 1
