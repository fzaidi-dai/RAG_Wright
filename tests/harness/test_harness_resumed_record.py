"""A resumed run knows what it already asked for (PS-91).

**The call record lived in the agent object**, one per tier in `remembering()` and one per worker in `worker_spec`. A
product that builds a fresh agent to resume -- TexWright does, to find the paused thread through its durable
checkpointer -- resumed with an empty record, and a byte-identical call the paused half had made ran again: measured on
TexWright's store, a worker's opening `filter-trials` call was executed a second time after the person answered.

The decision ledger and the spend tally survived because the product passes them (`ledger=`, `spent=`). Now the record
is passed the same way: `seen=`, one `WhatTheRunCalled` holding every tier's and every worker's record, kept apart.

Driven through `build_chat_agent`, `start_run` and `resume_run`, the resume in a second agent built from scratch on
the same checkpointer, as a product's resume is.
"""

from __future__ import annotations

import asyncio
import dataclasses
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from rag_wright.harness import WhatTheRunCalled, build_chat_agent, resume_run, start_run, worker_spec
from tests.harness.fabric import FabricFindings, _a_context, _fabric, _resources, _settings
from tests.harness.test_harness_answered_by_dispatch import ASK, PrecedentSurface, _call, _delegate, recording

QUESTION = "Which earlier development is closest to SDF 3146?"
WORKER = "composition_worker"


def _definition(surface: PrecedentSurface) -> Any:
    def worker(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec(WORKER, "Finds the earlier cases closest to one.", "You find precedents.",
                           surface.build(context, resources, only=["product.find_precedents"]), FabricFindings,
                           ledger=ledger, definition=definition)

    definition = dataclasses.replace(
        _fabric(), surface=surface, planning={"product.find_precedents": "compares across cases"},
        workers=(worker,), routing=None, repeatable=frozenset({"case_dossier", "find_precedents"}),
        question_argument={})
    return definition


def _paused_then_resumed(surface: PrecedentSurface, before: tuple, after: tuple, *,
                         seen: WhatTheRunCalled | None) -> Any:
    """`before` up to a question to the person, then `after` in a second agent built from nothing but the same
    checkpointer and `seen` -- the product's resume."""
    definition, saver = _definition(surface), InMemorySaver()

    def agent(*replies: Any) -> Any:
        model, _ = recording(*replies)
        return build_chat_agent(_a_context(), _resources(), _settings(), definition=definition, model=model,
                                checkpointer=saver, seen=seen)

    started = asyncio.run(start_run(agent(*before), _a_context(), message=QUESTION))
    assert started.waiting_on, "the run did not pause for the person"
    return asyncio.run(resume_run(agent(*after), _a_context(), answer="SS26", run_id=started.run_id))


def _served(run: Any) -> list[ToolMessage]:
    return [m for m in run.state["messages"] if isinstance(m, ToolMessage)
            and (m.artifact or {}).get("served_from_record")]


# --- on a tier ---------------------------------------------------------------------------------------------

TIER_BEFORE = (_call("case_dossier", {"case": "3146"}, "c1"), _call(ASK, {"question": "SS26 or AW26?"}, "q1"))
TIER_AFTER = (_call("case_dossier", {"case": "3146"}, "c2"), AIMessage(content="420 GSM."))


def test_A_RESUMED_TIER_SERVES_THE_CALL_ITS_PAUSED_HALF_MADE() -> None:
    surface = PrecedentSurface()

    run = _paused_then_resumed(surface, TIER_BEFORE, TIER_AFTER, seen=WhatTheRunCalled())

    assert surface.ran == ["case_dossier"], "the repeat ran again after the resume"
    assert [m.tool_call_id for m in _served(run)] == ["c2"]
    assert run.state["messages"][-1].content == "420 GSM."


def test_WITHOUT_THE_RECORD_THE_RESUMED_TIER_RUNS_IT_AGAIN() -> None:
    """**What TexWright measured**, kept as the guard: a fresh agent given no record starts empty."""
    surface = PrecedentSurface()

    _paused_then_resumed(surface, TIER_BEFORE, TIER_AFTER, seen=None)

    assert surface.ran == ["case_dossier", "case_dossier"]


# --- on a worker -------------------------------------------------------------------------------------------


def _dispatch(ident: str) -> AIMessage:
    return _call("task", {"description": "Find the precedents of SDF 3146.", "subagent_type": WORKER}, ident)


def _report(ident: str) -> AIMessage:
    return _call("FabricFindings", {"status": "complete", "need": "", "swatches": ["3204"]}, ident)


WORKER_BEFORE = (_delegate(), _dispatch("t1"), _call("find_precedents", {"case": "3146"}, "w1"), _report("r1"),
                 AIMessage(content="SDF 3204 is the closest."), _call(ASK, {"question": "SS26 or AW26?"}, "q1"))
WORKER_AFTER = (_call("task", {"description": f"{QUESTION} In SS26.", "subagent_type": "orchestrator"}, "d2"),
                _dispatch("t2"), _call("find_precedents", {"case": "3146"}, "w2"), _report("r2"),
                AIMessage(content="SDF 3204, in SS26."), AIMessage(content="SDF 3204."))


def test_A_WORKER_DISPATCHED_AFTER_THE_RESUME_IS_SERVED_WHAT_ITS_FIRST_DISPATCH_FETCHED() -> None:
    """**TexWright's case**: the worker re-dispatched after the answer re-made its opening call."""
    surface = PrecedentSurface()
    seen = WhatTheRunCalled()

    run = _paused_then_resumed(surface, WORKER_BEFORE, WORKER_AFTER, seen=seen)

    assert surface.ran == ["find_precedents"], "the worker's repeat ran again after the resume"
    assert run.state["messages"][-1].content == "SDF 3204."
    (record,) = seen.tiers[WORKER].values()
    assert [call.tool for call in record.calls] == ["find_precedents"]


def test_WITHOUT_THE_RECORD_THE_RESUMED_WORKER_RUNS_IT_AGAIN() -> None:
    surface = PrecedentSurface()

    _paused_then_resumed(surface, WORKER_BEFORE, WORKER_AFTER, seen=None)

    assert surface.ran == ["find_precedents", "find_precedents"]


# --- one holder, records apart -----------------------------------------------------------------------------


def test_EACH_TIER_AND_WORKER_KEEPS_ITS_OWN_RECORD() -> None:
    """**Held together, kept apart**: a tier is served from its own calls, as before, and the filesystem signpost reads
    the asking tier's own last call."""
    seen = WhatTheRunCalled()

    _paused_then_resumed(PrecedentSurface(), WORKER_BEFORE, WORKER_AFTER, seen=seen)

    tools = {tier: sorted({call.tool for record in runs.values() for call in record.calls})
             for tier, runs in seen.tiers.items()}
    assert tools[WORKER] == ["find_precedents"]
    assert "find_precedents" not in tools["chat-manager"] and "find_precedents" not in tools["orchestrator"]
    assert ASK in tools["chat-manager"]
