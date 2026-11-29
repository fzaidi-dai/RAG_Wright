"""A tool the model was not offered never runs, and a tier cannot loop on it (PS-93).

**TexWright's report**: under concurrent requests a spent orchestrator made about twenty identical replies with no
text until `Model call limits exceeded: run limit (25/25)` was the run's answer. Reproduced with no provider at all: an
orchestrator past its dispatches, offered no tools, whose model calls `write_todos` anyway. The call RAN, twenty-two
times, until the cap. Every middleware that takes a tool away (`OnlySoManyDispatches`, `TheReportIsTheAnswer`,
`TheModelWasTold`, the budget past its tool share) narrows what the model is SHOWN; langchain sends every call in the
reply to a tool node that holds all the tier's tools. Which provider serves the model changes how often it calls a
tool it was not offered, never whether that call runs.

So a call to a tool the model call was not offered is dropped and never runs; the tier is asked once more, told the
call did not run; a second such reply ends the tier with what came back.

Driven through `build_chat_agent` and `start_run` with one scripted model, shared by every tier.
"""

from __future__ import annotations

import asyncio
import dataclasses
from typing import Any

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from rag_wright.harness import RunBudget, build_chat_agent, start_run, worker_spec
from tests.harness.fabric import FabricFindings, _a_context, _fabric, _resources, _settings
from tests.harness.test_harness_answered_by_dispatch import REPORT, PrecedentSurface, _call, _delegate, _Script

WORKER = "composition_worker"
TODOS = {"todos": [{"content": "Search all record types", "status": "in_progress"}]}


class Seeing(GenericFakeChatModel):
    """A scripted model for every tier that keeps, per call, the tools it was offered and the messages it was shown."""

    offered: list[list[str]] = []
    shown: list[list[Any]] = []

    def bind_tools(self, tools: Any, **_kwargs: Any) -> Any:
        self.offered.append(sorted(getattr(t, "name", None) or t.get("name", "") for t in tools))
        return self

    def bind(self, **_kwargs: Any) -> Any:
        self.offered.append([])
        return self

    def _generate(self, messages: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any) -> Any:
        self.shown.append(list(messages))
        return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)


def _agent(*replies: Any, budget: RunBudget = RunBudget(), repeatable: frozenset[str] = frozenset()
           ) -> tuple[Any, PrecedentSurface, Seeing]:
    surface = PrecedentSurface()

    def worker(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec(WORKER, "Finds the earlier cases closest to one.", "You find precedents.",
                           surface.build(context, resources, only=["product.find_precedents"]), FabricFindings,
                           ledger=ledger, definition=definition)

    definition = dataclasses.replace(
        _fabric(), surface=surface, planning={"product.find_precedents": "compares across cases"}, workers=(worker,),
        routing=None, repeatable=repeatable, question_argument={}, budget=budget)
    model = Seeing(messages=_Script(replies))
    model.offered, model.shown = [], []
    return build_chat_agent(_a_context(), _resources(), _settings(), definition=definition, model=model), surface, model


def _ran(model: Seeing, tool: str) -> int:
    """How many results of `tool` any call was shown: a call that ran comes back as one."""
    return max((sum(1 for m in shown if isinstance(m, ToolMessage) and m.name == tool) for shown in model.shown),
               default=0)


def _reported(run: Any) -> str:
    (report,) = [str(m.content) for m in run.state["messages"] if isinstance(m, ToolMessage) and m.name == "task"]
    return report


#: Up to the orchestrator's one allowed dispatch coming back with the worker's report.
DISPATCHED = (_delegate(),
              _call("task", {"description": "The precedents of 3146.", "subagent_type": WORKER}, "t1"),
              _call("find_precedents", {"case": "3146"}, "w1"),
              _call("FabricFindings", {"status": "done", "need": "", "swatches": ["3204"]}, "r1"))


def test_A_SPENT_ORCHESTRATOR_THAT_KEEPS_CALLING_A_TOOL_ENDS_WITH_ITS_REPORTS_NOT_ON_THE_CAP() -> None:
    """**TexWright's loop, in small**: offered no tools, it calls `write_todos` twice; neither runs and the tier ends
    with what its worker returned, two calls after the signpost."""
    agent, _, model = _agent(*DISPATCHED, _call("write_todos", TODOS, "o2"), _call("write_todos", TODOS, "o3"),
                             AIMessage(content="3204."), budget=RunBudget(dispatches=1))

    run = asyncio.run(start_run(agent, _a_context(), message="The precedents of 3146, please."))

    assert _ran(model, "write_todos") == 0, "a tool the spent orchestrator was not offered ran"
    report = _reported(run)
    assert "3204" in report and "limit" not in report, report
    assert "write_todos" in report, "the tier does not say why it stopped"
    assert run.state["messages"][-1].content == "3204."


def test_A_REASK_ANSWERED_IN_TEXT_IS_THE_REPORT() -> None:
    agent, _, model = _agent(*DISPATCHED, _call("write_todos", TODOS, "o2"),
                             AIMessage(content="The closest precedent of 3146 is 3204."), AIMessage(content="3204."),
                             budget=RunBudget(dispatches=1))

    run = asyncio.run(start_run(agent, _a_context(), message="The precedents of 3146, please."))

    assert _reported(run) == "The closest precedent of 3146 is 3204."
    told = [str(m.content) for m in model.shown[-2] if isinstance(m, HumanMessage)][-1]
    assert "write_todos" in told and "did not run" in told, told
    # measured live: told only that the tool "is not available", the chat-manager said its delegation never happened
    # and the orchestrator's report was not real
    assert "earlier" in told and "stands" in told, told
    assert _ran(model, "write_todos") == 0


def test_THE_CHAT_MANAGER_NARROWED_TO_ITS_QUESTION_DOES_NOT_RUN_A_DIRECT_TOOL() -> None:
    """After a report the chat-manager is offered only `ask_the_user` (PS-76); a direct read it calls anyway does not
    run, and its answer comes from the report."""
    agent, surface, _ = _agent(_delegate(), REPORT, _call("case_dossier", {"case": "3146"}, "c1"),
                               AIMessage(content="SDF 3204 is the closest."))

    run = asyncio.run(start_run(agent, _a_context(), message="Which earlier development is closest to SDF 3146?"))

    assert surface.ran == [], "a direct tool the narrowed chat-manager was not offered ran"
    assert run.state["messages"][-1].content == "SDF 3204 is the closest."


def test_A_REPEAT_AFTER_THE_MODEL_WAS_TOLD_DOES_NOT_RUN() -> None:
    """Served twice, the tier's next call has no tools (PS-74); a repeat it makes anyway is not served a third time."""
    again = [_call("case_dossier", {"case": "3146"}, f"c{n}") for n in range(4)]
    agent, surface, model = _agent(*again, AIMessage(content="3146 finished at 420 GSM."),
                                   repeatable=frozenset({"case_dossier"}))

    run = asyncio.run(start_run(agent, _a_context(), message="What GSM did 3146 finish at?"))

    assert model.offered[3] == [], "the told call still offered tools: the precondition moved"
    assert _ran(model, "case_dossier") == 3 and surface.ran == ["case_dossier"]
    assert run.state["messages"][-1].content == "3146 finished at 420 GSM."


def test_A_TIER_PAST_ITS_SHARE_OF_TOOL_CALLS_DOES_NOT_RUN_ONE_MORE() -> None:
    reads = [_call("case_dossier", {"case": f"31{n}"}, f"c{n}") for n in range(6)]
    agent, surface, model = _agent(*reads, budget=RunBudget(model_calls=50, tool_calls=5, reserve=2))

    run = asyncio.run(start_run(agent, _a_context(), message="Read the dossiers of 3140 to 3145."))

    assert model.offered[5] == [] and surface.ran == ["case_dossier"] * 5, surface.ran
    final = str(run.state["messages"][-1].content)
    assert "case_dossier" in final and "420" in final, final



def test_A_TOLD_WORKER_DOES_NOT_RUN_ITS_HIDDEN_TOOL_AND_ITS_REPORT_IS_STILL_TAKEN() -> None:
    """Served twice, the worker is offered only its report tool (PS-74); the repeat it calls anyway does not run, and
    its report tool, which langchain adds after every middleware, is not taken for an unoffered one."""
    again = [_call("find_precedents", {"case": "3146"}, f"w{n}") for n in range(4)]
    agent, surface, model = _agent(
        _delegate(), _call("task", {"description": "The precedents of 3146.", "subagent_type": WORKER}, "t1"), *again,
        _call("FabricFindings", {"status": "done", "need": "", "swatches": ["3204"]}, "r1"),
        AIMessage(content="The closest precedent of 3146 is 3204."), AIMessage(content="3204."),
        repeatable=frozenset({"find_precedents"}))

    run = asyncio.run(start_run(agent, _a_context(), message="The precedents of 3146, please."))

    assert model.offered[5] == ["FabricFindings"], "the told worker still offered its tool: the precondition moved"
    assert _ran(model, "find_precedents") == 3 and surface.ran == ["find_precedents"]
    assert run.state["messages"][-1].content == "3204."
