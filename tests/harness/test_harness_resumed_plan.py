"""A plan paused by a worker's question continues where it stopped (PS-92).

**The question asked of the harness**: the orchestrator is executing a multi-step plan, one step's worker cannot go on
without the person, and the person answers. Does the run carry on with the plan -- the earlier steps kept, the next
ones run -- or start it again?

**It carries on, and this pins why.** A worker cannot ask; it comes back `blocked`, and the orchestrator asks
(`BatchTheQuestions`). That pause is INSIDE the orchestrator's own run, so LangGraph checkpoints the orchestrator's
state at it, and the resume continues that state in place: its todo list, every report so far and the answer are what
its next call sees. Nothing is re-planned and no earlier worker is dispatched again. Nothing in the engine does this on
purpose beyond leaving the orchestrator on the run's checkpointer, so nothing but these tests would notice a framework
upgrade taking it away.

Driven through `build_chat_agent`, `start_run` and `resume_run`, on the same agent and on one built from scratch on the
same checkpointer, as a product's resume is.
"""

from __future__ import annotations

import asyncio
import dataclasses
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from rag_wright.harness import WhatTheRunCalled, build_chat_agent, resume_run, start_run, worker_spec
from tests.harness.fabric import FabricFindings, _a_context, _fabric, _resources, _settings
from tests.harness.test_harness_answered_by_dispatch import PrecedentSurface, _call, _delegate, _Script

WORKER = "composition_worker"
NEED = "Which season -- SS26 or AW26?"
PLAN = [{"content": "step A", "status": "in_progress"}, {"content": "step B", "status": "pending"},
        {"content": "step C", "status": "pending"}]


def _dispatch(description: str, ident: str) -> AIMessage:
    return _call("task", {"description": description, "subagent_type": WORKER}, ident)


def _report(status: str, ident: str, *, need: str = "", swatches: tuple[str, ...] = ()) -> AIMessage:
    return _call("FabricFindings", {"status": status, "need": need, "swatches": list(swatches)}, ident)


#: Up to the pause: the orchestrator plans three steps, step A's worker finishes, step B's comes back blocked.
BEFORE = (_delegate(),
          _call("write_todos", {"todos": PLAN}, "p1"),
          _dispatch("Step A: the precedents of 3146.", "t1"),
          _call("find_precedents", {"case": "3146"}, "w1"), _report("done", "r1", swatches=("3204",)),
          _dispatch("Step B: the season's precedents.", "t2"),
          _report("blocked", "r2", need=NEED))
#: After the answer: step B again with it, then step C, then the answers up the tiers.
AFTER = (_dispatch("Step B: the season's precedents, in SS26.", "t3"),
         _call("find_precedents", {"case": "3150"}, "w3"), _report("done", "r3", swatches=("3210",)),
         _dispatch("Step C: compare the two.", "t4"),
         _call("find_precedents", {"case": "3160"}, "w4"), _report("done", "r4", swatches=("3220",)),
         AIMessage(content="A: 3204, B: 3210, C: 3220."),
         AIMessage(content="3204, 3210 and 3220."))


class Watching(GenericFakeChatModel):
    """A scripted model for every tier that keeps what each call was shown."""

    shown: list[list[Any]] = []

    def bind_tools(self, tools: Any, **_kwargs: Any) -> Any:
        return self

    def bind(self, **_kwargs: Any) -> Any:
        return self

    def _generate(self, messages: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any) -> Any:
        self.shown.append(list(messages))
        return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)


def _paused_then_resumed(*, fresh: bool) -> tuple[Any, list[Any], PrecedentSurface]:
    """The run to the worker's question and on from the answer; what the orchestrator was shown first after it."""
    surface, shown = PrecedentSurface(), []

    def worker(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec(WORKER, "Finds the earlier cases closest to one.", "You find precedents.",
                           surface.build(context, resources, only=["product.find_precedents"]), FabricFindings,
                           ledger=ledger, definition=definition)

    definition = dataclasses.replace(
        _fabric(), surface=surface, planning={"product.find_precedents": "compares across cases"},
        workers=(worker,), routing=None, repeatable=frozenset(), question_argument={})
    saver, seen = InMemorySaver(), WhatTheRunCalled()

    def agent(*replies: AIMessage) -> Any:
        model = Watching(messages=_Script(replies))
        model.shown = shown
        return build_chat_agent(_a_context(), _resources(), _settings(), definition=definition, model=model,
                                checkpointer=saver, seen=seen)

    first = agent(*BEFORE) if fresh else agent(*BEFORE, *AFTER)
    started = asyncio.run(start_run(first, _a_context(), message="Three steps, please."))
    assert started.waiting_on is not None and started.waiting_on.needs == (NEED,), "the worker's need was not asked"
    before = len(shown)
    run = asyncio.run(resume_run(agent(*AFTER) if fresh else first, _a_context(), answer="SS26",
                                 run_id=started.run_id))
    return run, shown[before], surface


def _said(messages: list[Any], kind: type, name: str = "") -> list[str]:
    return [str(m.content) for m in messages if isinstance(m, kind) and (not name or getattr(m, "name", "") == name)]


@pytest.mark.parametrize("fresh", [False, True], ids=["same-agent", "fresh-agent"])
def test_THE_ORCHESTRATOR_RESUMES_WITH_ITS_PLAN_ITS_REPORTS_AND_THE_ANSWER(fresh: bool) -> None:
    """**Continued, not restarted**: a restarted orchestrator would be shown its brief and nothing else."""
    _, shown, _ = _paused_then_resumed(fresh=fresh)

    assert "orchestrator" in _said(shown, SystemMessage)[0], "the first call after the answer is not the orchestrator's"
    plans = _said(shown, ToolMessage, "write_todos")
    assert len(plans) == 1 and all(step["content"] in plans[0] for step in PLAN), "the orchestrator lost its plan"
    reports = _said(shown, ToolMessage, "task")
    assert ['"status":"done"' in r and "3204" in r for r in reports] == [True, False], "the reports so far are not kept"
    assert NEED in reports[1]
    assert "They answered: SS26" in _said(shown, HumanMessage)[-1]


@pytest.mark.parametrize("fresh", [False, True], ids=["same-agent", "fresh-agent"])
def test_THE_EARLIER_STEP_IS_NOT_RUN_AGAIN_AND_THE_REST_OF_THE_PLAN_RUNS(fresh: bool) -> None:
    run, _, surface = _paused_then_resumed(fresh=fresh)

    # Step A once, step B with the answer, step C: three different cases, each once.
    assert surface.ran == ["find_precedents"] * 3
    dispatched = [m for m in run.state["messages"] if isinstance(m, ToolMessage) and m.name == "task"]
    assert len(dispatched) == 1, "the chat-manager delegated again instead of the orchestrator continuing"
    assert run.waiting_on is None
    assert run.state["messages"][-1].content == "3204, 3210 and 3220."
