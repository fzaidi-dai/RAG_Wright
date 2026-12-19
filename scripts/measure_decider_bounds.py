"""Measure the decision model's grading state bounds on the committed gold set (PS-103).

Two arms over `tests/harness/data/grading_gold.json`: `transcript` (the LLM grader's bound the decider shared before:
30 turns x 4,000 characters, the answer whole) and `decider` (its own: `DECIDER_TURNS` x `DECIDER_CHARS_PER_TURN`,
the answer's first sentences). Each case is regraded `--repeats` times per arm through `regrade`, so the measurement
is the live grading path with no agent run and no LLM grader (a case the decision model does not settle is counted
unsettled, not sent on). Reports per arm: settled, wrong among settled, and the state's size. One decision-model call
per case, arm and repeat.

    UV_NO_SYNC=1 uv run python scripts/measure_decider_bounds.py --repeats 3
"""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.messages import messages_from_dict

from rag_wright.api import engine_capabilities, register_capability
from rag_wright.harness import Rule, regrade
from rag_wright.harness import grading

GOLD = Path(__file__).resolve().parents[1] / "tests" / "harness" / "data" / "grading_gold.json"
ARMS = {"transcript": (grading.TRANSCRIPT_MESSAGES, grading.TRANSCRIPT_CHARS_PER_MESSAGE, None),
        "decider": (grading.DECIDER_TURNS, grading.DECIDER_CHARS_PER_TURN, grading.DECIDER_ANSWER_SENTENCES)}


def _arm(name: str) -> None:
    grading.DECIDER_TURNS, grading.DECIDER_CHARS_PER_TURN, grading.DECIDER_ANSWER_SENTENCES = ARMS[name]


class _NoLLM:
    """Stands in for the LLM grader: the measurement is of the decision model, so an unsettled case is recorded."""


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--concurrency", type=int, default=8)
    args = parser.parse_args()
    load_dotenv(".env")
    register_capability(next(m for m in engine_capabilities() if m.slug == "jev_decision"))
    gold = json.loads(GOLD.read_text())
    jobs = [(arm, case, r) for arm in ARMS for case in gold for r in range(args.repeats)]
    print(f"[bounds] {len(jobs)} gradings ({len(gold)} cases x {len(ARMS)} arms x {args.repeats})", flush=True)
    gate = asyncio.Semaphore(args.concurrency)
    done = 0
    results: list[dict] = []

    async def one(arm: str, case: dict, repeat: int) -> None:
        nonlocal done
        rule = Rule(id=case["rule"], applies_to=(case["saved"]["tier"],), instruction="", criterion=case["criterion"])
        async with gate:
            _arm(arm)  # set and read with no await between: the state is built before the first await
            state = grading.what_the_decision_model_reads(case["saved"]["tier"],
                                                          messages_from_dict(case["saved"]["messages"]),
                                                          case["saved"]["recording"]["tools_described"])
            try:
                verdict = await regrade(case["saved"], rules=(rule,), model=_NoLLM())
            except Exception:  # unsettled: regrade went on to the LLM grader, which this measurement leaves out
                verdict = {"graded_by": "llm"}
        settled = verdict["graded_by"] == "decision_model"
        results.append({"arm": arm, "id": case["id"], "repeat": repeat, "settled": settled,
                        "right": settled and verdict["result"] == case["expected"],
                        "state_chars": len(json.dumps(state))})
        done += 1
        print(f"[bounds] {done}/{len(jobs)} {arm} {case['id']} r{repeat} "
              f"{'settled' if settled else 'unsettled'}{'' if not settled else (' right' if results[-1]['right'] else ' WRONG')}",
              flush=True)

    await asyncio.gather(*(one(*job) for job in jobs))
    for arm in ARMS:
        rows = [r for r in results if r["arm"] == arm]
        settled = [r for r in rows if r["settled"]]
        long_ = [r["state_chars"] for r in rows if r["id"].endswith("/long")]
        print(f"[bounds] {arm}: settled {len(settled)}/{len(rows)}, wrong {sum(not r['right'] for r in settled)}, "
              f"state chars mean {sum(r['state_chars'] for r in rows) // len(rows)}, long-case max {max(long_)}")
        for r in sorted({r['id'] for r in rows if not r['settled'] or not r['right']}):
            print(f"[bounds]   {arm} not settled right: {r}")
    print(f"[bounds] rows: {len(results)}")


if __name__ == "__main__":
    asyncio.run(main())
