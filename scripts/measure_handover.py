"""MR-2: can the frontier model finish a task a cheap one failed, from a short brief, and is the whole history better?

A small job with one right answer: read ten shrinkage reports and put the failing batches on hold. Holding changes data,
so what a failed attempt already did matters. Each cheap model is made to fail it:

- `stopped`: its model calls run out before it reports;
- `wrong`: its instructions leave out two rules (a retest replaces the first test; millimetres are not a percentage), so
  its answer is wrong. The frontier model is given all the rules;
- `extra`: it is told the first test counts and not the retest, so it also leaves good batches on hold, to be undone.

The frontier model then does the job from the start (`fresh`), from a brief written by code (`brief`), from that brief
with what the attempt's tools returned (`evidence`), and with the failed attempt's messages (`history`). Scored in code: the report, what is on hold at the end, and needless repeats.
`unanswered` sends one history cut off in the middle of a tool call, which only a crash leaves.

    uv run python scripts/measure_handover.py --dry-run        # scripted models, no network: proves the scoring
    uv run python scripts/measure_handover.py --out <file>     # paid; needs approval
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import json
import statistics
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware
from langchain.agents.structured_output import ToolStrategy
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from rag_wright.api import agent_chat_model, measure_usage, profile_for, traced_run

CHEAP = ("mr_test-deepseek-flash", "mr_test-qwen4-35b")
FRONTIER = "mr_test-gemini-4-neon"
CALL_CAP = 8  # model calls in one run
STOP_AFTER = 3  # model calls a `stopped` attempt gets
REPEATS = 2
ARMS = ("fresh", "brief", "evidence", "history", "unanswered")
MAX_USD = 3.0  # no run starts once this is spent

# batch: (first test, retest or None), each (value, unit); percent = mm / 500 * 100
_TESTS = {
    "B01": ((2.1, "%"), None), "B02": ((3.6, "%"), (2.4, "%")), "B03": ((18.0, "mm"), None),
    "B04": ((2.9, "%"), None), "B05": ((2.2, "%"), (3.8, "%")), "B06": ((12.0, "mm"), None),
    "B07": ((4.1, "%"), None), "B08": ((3.0, "%"), None), "B09": ((21.0, "mm"), (11.5, "mm")),
    "B10": ((2.7, "%"), None),
}
TRUTH = frozenset({"B03", "B05", "B07"})

_JOB = "Read the shrinkage report of every batch and put each batch that fails on hold. Then report."
_BASIC = "A batch fails when its shrinkage is above 3.0%. Only failing batches may be on hold when you finish."
_RULES = (_BASIC + " When a report has a retest, only the retest counts. A value in mm is over a 500 mm sample: "
          "convert it to a percentage.")

_GIVEN = {"stopped": _RULES, "wrong": _BASIC, "extra": _RULES.replace("only the retest counts", "only the first test counts")}


class Held(BaseModel):
    """The finished job."""

    failing: list[str] = Field(description="the ids of every failing batch")
    summary: str = Field(description="one sentence on what was done")


@dataclass
class Mill:
    """The data the tools read and change, and every call made on it."""

    on_hold: set[str] = field(default_factory=set)
    calls: Counter = field(default_factory=Counter)

    def tools(self) -> list:
        @tool
        def list_batches() -> str:
            """The ids of all batches, and which are on hold now."""
            self.calls["list"] += 1
            return f"batches: {', '.join(_TESTS)}; on hold: {', '.join(sorted(self.on_hold)) or 'none'}"

        @tool
        def read_report(batch: str) -> str:
            """The shrinkage report of one batch."""
            self.calls["read"] += 1
            if batch not in _TESTS:
                return f"no batch {batch}"
            first, retest = _TESTS[batch]
            text = (f"Report for {batch}. Method: three wash cycles at 40 C, line dried, conditioned for 24 hours, "
                    f"measured along the warp. First test: {first[0]} {first[1]}.")
            return text + (f" Retest on a fresh specimen: {retest[0]} {retest[1]}." if retest else "")

        @tool
        def hold(batch: str) -> str:
            """Put one batch on hold."""
            self.calls["repeated_hold" if batch in self.on_hold else "hold"] += 1
            self.on_hold.add(batch)
            return f"{batch} is on hold"

        @tool
        def release(batch: str) -> str:
            """Take one batch off hold."""
            self.calls["release"] += 1
            self.on_hold.discard(batch)
            return f"{batch} is not on hold"

        return [list_batches, read_report, hold, release]


async def attempt(model: BaseChatModel, mill: Mill, rules: str, messages: list[BaseMessage], cap: int) -> dict[str, Any]:
    agent = create_agent(model, mill.tools(), system_prompt=f"You check fabric batches. {rules}",
                         middleware=[ModelCallLimitMiddleware(run_limit=cap)], response_format=ToolStrategy(Held))
    return await agent.ainvoke({"messages": messages}, {"recursion_limit": 60})


def why_failed(failed: dict[str, Any]) -> str:
    return ("The attempt's report was checked and rejected: it is not correct." if failed.get("structured_response") else
            "The attempt was stopped before it reported: it had used its model calls.")


def brief(failed: dict[str, Any], evidence: bool = False) -> str:
    """What the next model is told, from the failed attempt's record alone: no model writes it."""
    answers = {m.tool_call_id: str(m.content) for m in failed["messages"] if isinstance(m, ToolMessage)}
    made = [call for m in failed["messages"] if isinstance(m, AIMessage) for call in m.tool_calls]
    changed = [answers.get(c["id"], "no answer") for c in made if c["name"] in ("hold", "release")]
    report = failed.get("structured_response")
    return "\n\n".join(filter(None, [
        _JOB, "Another agent attempted this and did not finish it correctly. " + why_failed(failed),
        report and f"Its report, which may be wrong: {report.model_dump_json()}",
        "What it changed, which still stands: " + ("; ".join(changed) or "nothing") + ".",
        evidence and "What its tools returned, unchanged since:\n" + "\n".join(
            answers[c["id"]] for c in made if c["name"] == "read_report" and c["id"] in answers),
        "Check what you rely on, and correct what it got wrong."]))


def score(mill: Mill, before: Counter, result: dict[str, Any]) -> dict[str, Any]:
    report = result.get("structured_response")
    own = mill.calls - before
    return {"right_report": bool(report) and set(report.failing) == TRUTH, "right_data": mill.on_hold == TRUTH,
            "reported": sorted(report.failing) if report else None, "on_hold": sorted(mill.on_hold),
            "tool_calls": dict(own), "repeated_holds": own["repeated_hold"]}


class Scripted(BaseChatModel):
    """The dry run's model: does the job by the rules it was given, one kind of step per reply."""

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self

    def _generate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        knows = "retest counts" in str(messages[0].content)
        failing = set(TRUTH) if knows else {"B02", "B03", "B07", "B09"}
        last_human = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
        step = sum(isinstance(m, AIMessage) for m in messages[last_human:])
        listing = next((str(m.content) for m in reversed(messages) if "on hold: " in str(m.content)), "on hold: none")
        held = set(listing.split("on hold: ")[1].split(", ")) - {"none"}
        steps = [[("list_batches", {})], [("read_report", {"batch": b}) for b in _TESTS],
                 [("hold", {"batch": b}) for b in sorted(failing - held)] + [("release", {"batch": b}) for b in sorted(held - failing)],
                 [("Held", {"failing": sorted(failing), "summary": "done"})]]
        steps = [s for s in steps if s]
        calls = [{"name": n, "args": a, "id": f"c{len(messages)}_{i}"} for i, (n, a) in enumerate(steps[min(step, len(steps) - 1)])]
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="", tool_calls=calls))])


@dataclass
class Row:
    arm: str
    kind: str
    cheap: str
    model: str
    seconds: float = 0.0
    calls: int = 0
    input_tokens: int = 0
    cached: int = 0
    output_tokens: int = 0
    usd: float = 0.0
    calls_without_cost: int = 0
    error: str = ""
    scored: dict[str, Any] = field(default_factory=dict)


class Lab:
    def __init__(self, dry: bool, kinds: list[str], cheap: list[str], arms: list[str], repeats: int) -> None:
        self.kinds, self.cheap, self.arms, self.repeats = kinds, cheap, arms, repeats
        self.dry, self.rows, self.spent, self.gate, self.started = dry, [], 0.0, asyncio.Semaphore(5), time.monotonic()
        attempts, handed = len(cheap) * len(kinds), [arm for arm in arms if arm in ("brief", "evidence", "history")]
        self.total = (attempts * (1 + len(handed) * repeats) + ("fresh" in arms) * repeats
                      + ("unanswered" in arms and "stopped" in kinds) * len(cheap))

    async def run(self, row: Row, mill: Mill, rules: str, messages: list[BaseMessage], cap: int = CALL_CAP) -> dict[str, Any]:
        result: dict[str, Any] = {"messages": []}
        async with self.gate:
            if self.spent >= MAX_USD:
                row.error = "not run: the spending limit was reached"
            else:
                before, began = Counter(mill.calls), time.monotonic()
                model = Scripted() if self.dry else agent_chat_model(row.model, max_tokens=4000, timeout=90)
                with measure_usage() as used:
                    try:
                        with traced_run(document_id="mr2-handover", name=f"{row.arm}/{row.kind}/{row.cheap}", one_trace=True):
                            result = await attempt(model, mill, rules, messages, cap)
                        row.scored = score(mill, before, result)
                    except Exception as error:  # noqa: BLE001 - a refused history is a result here
                        row.error = f"{type(error).__name__}: {error}"[:400]
                row.seconds, row.calls, row.usd = round(time.monotonic() - began, 1), used.calls, used.cost_usd
                row.input_tokens, row.output_tokens, row.cached = used.input_tokens, used.output_tokens, used.cached_input_tokens
                row.calls_without_cost = used.calls_without_cost
                self.spent += used.cost_usd
        self.rows.append(row)
        print(f"[handover] {len(self.rows)}/{self.total} {row.arm} {row.kind} {row.cheap} calls={row.calls} ${row.usd:.4f} "
              f"{row.error or row.scored}", flush=True)
        return result

    async def after(self, cheap: str, kind: str) -> None:
        """One cheap attempt that fails, and every way of handing it on."""
        mill = Mill()
        failed = await self.run(Row("cheap", kind, cheap, cheap), mill, _GIVEN[kind],
                                [HumanMessage(_JOB)], STOP_AFTER if kind == "stopped" else CALL_CAP)
        if not failed["messages"]:
            return
        handed = {"brief": [HumanMessage(brief(failed))], "evidence": [HumanMessage(brief(failed, evidence=True))],
                  "history": [*failed["messages"], HumanMessage(why_failed(failed) + " Finish the job, and correct what it got wrong.")]}
        todo = [self.run(Row(arm, kind, cheap, FRONTIER), copy.deepcopy(mill), _RULES, messages)
                for arm, messages in handed.items() if arm in self.arms for _ in range(self.repeats)]
        if kind == "stopped" and "unanswered" in self.arms:
            asked = next(i for i, m in enumerate(failed["messages"]) if isinstance(m, AIMessage) and m.tool_calls)
            cut = [*failed["messages"][:asked + 1], HumanMessage(why_failed(failed))]
            todo.append(self.run(Row("unanswered", kind, cheap, FRONTIER), Mill(), _RULES, cut, cap=1))
        await asyncio.gather(*todo)

    async def everything(self) -> None:
        await asyncio.gather(*(self.after(cheap, kind) for cheap in self.cheap for kind in self.kinds),
                             *(self.run(Row("fresh", "-", "-", FRONTIER), Mill(), _RULES, [HumanMessage(_JOB)])
                               for _ in range(self.repeats * ("fresh" in self.arms))))


def summary(rows: list[Row]) -> list[str]:
    lines = []
    for key in sorted({(r.arm, r.kind) for r in rows}):
        group = [r for r in rows if (r.arm, r.kind) == key]
        ok = sum(bool(r.scored.get("right_report") and r.scored.get("right_data")) for r in group)
        lines.append(f"{key[0]:<11}{key[1]:<8} right {ok}/{len(group)}  errors {sum(bool(r.error) for r in group)}  "
                     f"calls {statistics.mean(r.calls for r in group):.1f}  in {statistics.mean(r.input_tokens for r in group):.0f}  "
                     f"out {statistics.mean(r.output_tokens for r in group):.0f}  ${statistics.mean(r.usd for r in group):.4f}  "
                     f"{statistics.mean(r.seconds for r in group):.0f}s  "
                     f"repeated holds {sum(r.scored.get('repeated_holds', 0) for r in group)}")
    return lines


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--kinds", nargs="+", default=list(_GIVEN), choices=list(_GIVEN))
    parser.add_argument("--cheap", nargs="+", default=list(CHEAP), choices=CHEAP)
    parser.add_argument("--arms", nargs="+", default=list(ARMS), choices=ARMS)
    parser.add_argument("--repeats", type=int, default=REPEATS)
    args = parser.parse_args()
    load_dotenv()
    for model_id in (*CHEAP, FRONTIER):
        assert profile_for(model_id).price, f"{model_id} has no price, so its cost has no ceiling"
    lab = Lab(args.dry_run, args.kinds, args.cheap, args.arms, args.repeats)
    print(f"[handover] start N={lab.total} runs, at most ${MAX_USD}", flush=True)
    await lab.everything()
    print("\n".join(summary(lab.rows)))
    print(f"[handover] done {len(lab.rows)}/{lab.total} calls={sum(r.calls for r in lab.rows)} ${lab.spent:.4f} "
          f"{time.monotonic() - lab.started:.0f}s", flush=True)
    if args.out:
        args.out.write_text(json.dumps([asdict(r) for r in lab.rows], indent=1))


if __name__ == "__main__":
    asyncio.run(main())
