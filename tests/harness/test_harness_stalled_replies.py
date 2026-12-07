"""A reply that does nothing is asked for once, and then the tier ends with what came back (PS-93).

**Measured live, three runs at once on Qwen**: an orchestrator's last reply had no text (reasoning only), so the
chat-manager was handed `''` as the report; it then called `ls('/')` sixteen times, byte-identical, each returning the
same listing, until the run's budget stopped it -- and the stop said "What came back before it did:" over nothing, as
the empty report was kept. TexWright's signature is the same: one reply produced over and over until the cap.

So a reply with no text and no tool call is asked again once, and a call that came back with the same result twice in a
row does not run a third time; either way the second such reply ends the tier with what came back. A call whose result
changes is not a loop and runs every time (a job's status). An empty result is not something that came back.

Driven through `build_chat_agent` and `start_run` with one scripted model, shared by every tier.
"""

from __future__ import annotations

import asyncio
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool

from rag_wright.harness.budget import _what_came_back
from tests.harness.precedents import PrecedentSurface, _call, _delegate
from tests.harness.test_harness_unoffered_tools import DISPATCHED, _agent, _ran, _reported
from rag_wright.harness import start_run
from tests.harness.fabric import _a_context


def _told(model: Any, call: int) -> str:
    return [str(m.content) for m in model.shown[call] if isinstance(m, HumanMessage)][-1]


def test_AN_EMPTY_REPORT_IS_ASKED_FOR_AGAIN_AND_THE_ANSWER_IS_THE_REPORT() -> None:
    agent, _, model = _agent(*DISPATCHED, AIMessage(content=""), AIMessage(content="The closest precedent is 3204."),
                             AIMessage(content="3204."))

    run = asyncio.run(start_run(agent, _a_context(), message="The precedents of 3146, please."))

    assert _reported(run) == "The closest precedent is 3204."
    assert "empty" in _told(model, -2), _told(model, -2)


def test_AN_EMPTY_REPORT_TWICE_ENDS_THE_TIER_WITH_WHAT_CAME_BACK_NOT_WITH_NOTHING() -> None:
    agent, _, _ = _agent(*DISPATCHED, AIMessage(content=""), AIMessage(content=""), AIMessage(content="3204."))

    run = asyncio.run(start_run(agent, _a_context(), message="The precedents of 3146, please."))

    report = _reported(run)
    assert "3204" in report and "stops here" in report, report


def test_THE_SAME_CALL_BACK_WITH_THE_SAME_RESULT_TWICE_DOES_NOT_RUN_A_THIRD_TIME() -> None:
    """**The live loop, in small**: `ls('/')` again and again. Two run; the third does not, and the tier answers."""
    agent, _, model = _agent(*[_call("ls", {"path": "/"}, f"l{n}") for n in range(3)],
                             AIMessage(content="There is nothing on file for that."))

    run = asyncio.run(start_run(agent, _a_context(), message="What is on file for 3146?"))

    assert _ran(model, "ls") == 2
    assert "`ls`" in _told(model, -1) and "same" in _told(model, -1), _told(model, -1)
    assert run.state["messages"][-1].content == "There is nothing on file for that."


def test_THE_SAME_CALL_REPEATED_AFTER_BEING_TOLD_ENDS_THE_TIER() -> None:
    agent, _, _ = _agent(*[_call("ls", {"path": "/"}, f"l{n}") for n in range(4)])

    run = asyncio.run(start_run(agent, _a_context(), message="What is on file for 3146?"))

    final = str(run.state["messages"][-1].content)
    assert "`ls`" in final and "stops here" in final, final


class Polling(PrecedentSurface):
    """A job whose status changes while the run watches it."""

    def build(self, context: Any, resources: Any, *, only: Any = None) -> list[Any]:
        surface = self

        @tool
        def job_status(job: str) -> dict:
            """The status of a running job."""
            surface.ran.append("job_status")
            return {"job": job, "done": len(surface.ran)}

        return [job_status] if only is None or "product.job_status" in set(only) else []

    @property
    def exposed_names(self) -> set[str]:
        return {"product.job_status"}


def test_A_CALL_WHOSE_RESULT_CHANGES_RUNS_EVERY_TIME() -> None:
    """On a worker, which holds the product's tools (the chat-manager holds none, ADR-0160)."""
    import dataclasses

    from rag_wright.harness import build_chat_agent, worker_spec
    from tests.harness.fabric import FabricFindings, _fabric, _resources, _settings
    from tests.harness.test_harness_unoffered_tools import Seeing
    from tests.harness.precedents import _Script

    surface = Polling()

    def watcher(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("job_worker", "Watches a running job.", "You watch jobs.",
                           surface.build(context, resources), FabricFindings, ledger=ledger, definition=definition)

    definition = dataclasses.replace(_fabric(), surface=surface, workers=(watcher,), routing=None,
                                     repeatable=frozenset(), question_argument={})
    model = Seeing(messages=_Script((
        _delegate(), _call("task", {"description": "Watch job j1.", "subagent_type": "job_worker"}, "t1"),
        *[_call("job_status", {"job": "j1"}, f"j{n}") for n in range(4)],
        _call("FabricFindings", {"status": "done", "need": "", "swatches": []}, "r1"),
        AIMessage(content="Job j1 is done."), AIMessage(content="Job j1 is done."))))
    model.offered, model.shown = [], []
    agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=definition, model=model)

    run = asyncio.run(start_run(agent, _a_context(), message="Watch job j1."))

    assert surface.ran == ["job_status"] * 4
    assert run.state["messages"][-1].content == "Job j1 is done."


def test_AN_EMPTY_RESULT_IS_NOT_SOMETHING_THAT_CAME_BACK() -> None:
    messages = [_delegate(), ToolMessage(content="", tool_call_id="d1", name="task")]

    assert _what_came_back(messages, latest=False) == []
