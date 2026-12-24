"""MR-6 live: the decision model tells the kind, the policy picks who runs, and a model that cannot do it never does
(about 15 calls, $0.06)."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import uuid
from typing import Any

import pytest

from rag_wright.harness import AgentDoor, Cascade, Route, RoutePolicy, RunOutcome, TaskKind, thread_for, worker_spec
from tests.harness.fabric import FabricFindings, FabricToolSurface, _a_context, _fabric, _resources, _settings

pytestmark = pytest.mark.model

CHEAP = {"qwen": "mr_test-qwen4-35b", "deepseek": "mr_test-deepseek-flash"}
KINDS = {"lookup": TaskKind(when="Finding fabrics by composition or weight.", prefer=("qwen",)),
         "recording": TaskKind(when="Working from an audio recording of a call.", prefer=("deepseek",),
                               input_kinds=frozenset({"audio"}))}


def _run(pattern: Any, message: str) -> tuple[Any, Any]:
    def matcher(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("matcher", "Finds fabric compositions matching a requirement set.",
                           "Call match_compositions with the requirement, then report the matching ids in `swatches`.",
                           FabricToolSurface().build(context, resources), FabricFindings, ledger=ledger,
                           definition=_fabric(), pattern=pattern)

    door = AgentDoor(definition=dataclasses.replace(_fabric(), workers=(matcher,), routing=None,
                                                    model_id_for=lambda _settings: CHEAP["qwen"]),
                     settings=_settings(), resources_for=lambda _context: _resources(), entry="worker", worker="matcher")
    run_id = f"live-{uuid.uuid4().hex[:8]}"
    door._agent(_a_context(), run_id)
    spent = door._carried[thread_for(_a_context(), run_id)]["spent"].of(thread_for(_a_context(), run_id))
    run = asyncio.run(door.ask(_a_context(), message, run_id=run_id))
    (record,) = spent.patterns
    print(json.dumps({"session": run_id, "outcome": str(run.outcome), "record": dataclasses.asdict(record),
                      "last": str(run.state["messages"][-1].content)[:200]}))
    return run, record


ROUTE = Route(CHEAP, default="deepseek", choose=RoutePolicy(kinds=KINDS))
RECORDING = "From the audio recording of the mill's call, which cotton poplin did they offer?"


def test_A_LOOKUP_RUNS_ON_THE_MODEL_ITS_KIND_PREFERS() -> None:
    run, record = _run(ROUTE, "Match: cotton poplin, 120 gsm.")
    (tried,) = record.attempts
    assert run.outcome is RunOutcome.COMPLETE and run.state["structured_response"].swatches
    assert (tried.member, tried.outcome) == ("qwen", "done") and "a lookup task" in tried.why


def test_A_TASK_NO_MODEL_CAN_DO_IS_REFUSED_WITHOUT_A_CALL() -> None:
    run, record = _run(ROUTE, RECORDING)
    assert not record.attempts and "audio" in record.refused and run.outcome is RunOutcome.NOTHING_CAME_BACK


def test_IN_A_CASCADE_IT_GOES_STRAIGHT_TO_THE_STRONGER_MODEL_THAT_CAN() -> None:
    _finished, record = _run(Cascade({"cheap": ROUTE, "strong": "mr_test-gemini-4-neon"}, repeat_safe=True), RECORDING)
    (tried,) = record.attempts
    assert (tried.member, tried.model_id) == ("strong", "mr_test-gemini-4-neon") and "audio" in tried.why
