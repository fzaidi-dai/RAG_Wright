"""WP-4 and WP-4b live: a rejected answer is redone by the stronger model, an accepted one is not, and the first attempt
may be one the decision model chose among two cheap models (about 25 calls, $0.20)."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import uuid
from typing import Any

import pytest

from rag_wright.harness import AgentDoor, Cascade, Checked, Route, RunOutcome, thread_for, worker_spec
from tests.harness.fabric import FabricFindings, FabricToolSurface, _a_context, _fabric, _resources, _settings

pytestmark = pytest.mark.model

MODELS = {"cheap": "deepseek-v4.1-flash", "strong": "gemini-4-neon"}


def _ask(check: Any, entry: str, message: str, members: Any = MODELS, pattern: Any = None,
         report: type = FabricFindings) -> tuple[Any, Any]:
    def matcher(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("matcher", "Finds fabric compositions matching a requirement set.",
                           "Call match_compositions with the requirement, then report the matching ids in `swatches`.",
                           FabricToolSurface().build(context, resources), report, ledger=ledger,
                           definition=_fabric(), pattern=pattern or Cascade(members, check=check, repeat_safe=True))

    door = AgentDoor(definition=dataclasses.replace(_fabric(), workers=(matcher,), routing=None,
                                                    model_id_for=lambda _settings: MODELS["cheap"]),
                     settings=_settings(), resources_for=lambda _context: _resources(), entry=entry,
                     **({"worker": "matcher"} if entry == "worker" else {}))
    run_id, thread = f"live-{uuid.uuid4().hex[:8]}", None
    door._agent(_a_context(), run_id)
    thread = thread_for(_a_context(), run_id)
    spent = door._carried[thread]["spent"].of(thread)
    run = asyncio.run(door.ask(_a_context(), message, run_id=run_id))
    print(json.dumps({"session": run_id, "outcome": str(run.outcome), "patterns": [dataclasses.asdict(p) for p in spent.patterns],
                      "tools": {name: tier.tool_calls for name, tier in spent.tiers.items()},
                      "last": str(run.state["messages"][-1].content)[:200]}))
    return run, spent


def test_A_REJECTED_ANSWER_IS_REDONE_BY_THE_STRONGER_MODEL() -> None:
    def check(answer: Checked) -> str | None:
        return "a second opinion is needed on the match" if answer.member == "cheap" else None

    run, spent = _ask(check, "worker", "Match: cotton poplin, 120 gsm.")

    assert run.outcome is RunOutcome.COMPLETE and run.state["structured_response"].swatches, run.state
    cheap, strong = spent.patterns[0].attempts
    assert (cheap.outcome, strong.outcome) == ("done", "done") and "second opinion" in cheap.not_accepted
    assert strong.model_id == MODELS["strong"] and strong.cost_usd > cheap.cost_usd > 0


def test_AN_ACCEPTED_ANSWER_COSTS_ONE_CHEAP_ATTEMPT_UNDER_AN_ORCHESTRATOR() -> None:
    run, spent = _ask(lambda answer: None if answer.report.swatches else "it names no swatch", "orchestrator",
                      "Which swatches match cotton poplin at 120 gsm?")

    assert run.outcome is RunOutcome.COMPLETE and "poplin" in str(run.state["messages"][-1].content).lower()
    assert [a.member for a in spent.patterns[0].attempts] == ["cheap"], spent.patterns


def test_THE_DECISION_MODEL_CHOOSES_WHO_TRIES_AND_THE_STRONGER_MODEL_REDOES_A_REJECTED_ANSWER() -> None:
    cheap = Route({"lookup": "qwen4-35b", "reasoning": "deepseek-v4.1-flash"}, default="reasoning",
                  when={"lookup": "One plain lookup of fabrics by composition or weight.",
                        "reasoning": "Several results compared, or a calculation over them."})
    run, spent = _ask(lambda answer: None if answer.member == "strong" else "a second opinion is needed on the match",
                      "orchestrator", "Which swatches match cotton poplin at 120 gsm?",
                      {"cheap": cheap, "strong": MODELS["strong"]})

    assert run.outcome is RunOutcome.COMPLETE and "poplin" in str(run.state["messages"][-1].content).lower()
    first, second = spent.patterns[0].attempts
    assert (first.member, first.model_id) == ("lookup", "qwen4-35b") and "decision model chose" in first.why
    assert (second.member, second.outcome, second.model_id) == ("strong", "done", MODELS["strong"])
    assert "matcher/reasoning" not in spent.tiers
