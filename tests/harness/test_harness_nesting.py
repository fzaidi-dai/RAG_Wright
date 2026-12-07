"""AG-3 (ADR-0161): harnesses nest. A worker invokes another agent capability by name, through `agent_tool`.

The nested agent runs under the caller's scope, on a thread keyed under the caller's run, one level deeper, within the
caller's deadline and what the calling worker has left of its model calls; its spend is the worker's; its question
pauses the caller's run, and the answer resumes it with no step made twice. A fake child port records what it was
given, so each of these is read back; the live test nests a whole harness.
"""

from __future__ import annotations

import asyncio
import dataclasses
import time
import uuid
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from pydantic import BaseModel

from rag_wright.api import MAX_AGENT_DEPTH, AgentLimits, AgentTurn, ainvoke_agent
from rag_wright.capabilities import manifests as m
from rag_wright.capabilities import registry as r
from rag_wright.harness import (NESTED_AGENT, AgentCapability, AgentDoor, WhatTheRunSpent, agent_tool,
                                build_chat_agent, start_run, worker_spec)
from rag_wright.pack_sdk import AgentBoundary
from tests.harness.fabric import FabricFindings, _a_context, _fabric, _resources, _settings
from tests.harness.precedents import recording

HERE = "tests.harness.test_harness_nesting"


class Brief(BaseModel):
    request: str


class Found(BaseModel):
    swatches: list[str]


class FakeChild:
    """A child agent's port: records the limits and calls it is given; asks once when `asks`."""

    asks = False
    calls: list[tuple[str, Any]] = []

    async def ask(self, inputs: Any, *, run_id: str | None = None, limits: Any = None) -> AgentTurn:
        FakeChild.calls.append(("ask", limits))
        if FakeChild.asks:
            return AgentTurn(run_id or "child", question="Which season?", spent={"model_calls": 2})
        return AgentTurn(run_id or "child", output={"swatches": ["poplin-a"]},
                         spent={"model_calls": 3, "input_tokens": 30, "output_tokens": 7})

    async def answer(self, run_id: str, answer: Any, *, limits: Any = None) -> AgentTurn:
        FakeChild.calls.append(("answer", answer))
        return AgentTurn(run_id, output={"swatches": [f"poplin-{answer}"]}, spent={"model_calls": 1})


class NoOperations:
    """The workers bring their own tools; the product exposes no operation."""

    def build(self, context: Any, resources: Any, *, only: Any = None) -> list[Any]:
        return []

    @property
    def exposed_names(self) -> set[str]:
        return set()


def fake_child(resources: Any) -> FakeChild:
    return FakeChild()


@pytest.fixture(autouse=True)
def catalog(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(m, "MANIFEST_SPECS", {})
    monkeypatch.setattr(r, "_canonical_slugs", set(r.ENGINE_CAPABILITY_SLUGS))
    r.register_canonical_slugs(["swatch_finder"])
    m.register_capability(m.CapabilityManifest(
        slug="swatch_finder", kind="agent", display_name="Swatch finder", description="Finds swatches for a brief.",
        representative_queries=("find swatches for a brief", "which swatches match"), impl_ref=f"{HERE}:fake_child",
        agent=AgentBoundary(input_contract=f"{HERE}:Brief", output_contract=f"{HERE}:Found", may_pause=True,
                            degrade={"swatches": []})))
    FakeChild.asks, FakeChild.calls = False, []


def _call(name: str, args: dict, ident: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": ident, "type": "tool_call"}])


def _outer(*script: AIMessage) -> tuple[AgentDoor, Any]:
    """A worker-entry agent whose worker holds `agent_tool("swatch_finder")`."""
    def planner(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("season_planner", "Plans a season's swatches.", "You plan.",
                           [agent_tool("swatch_finder", resources)], FabricFindings, ledger=ledger, definition=_fabric())

    model, _offered = recording(*script)
    door = AgentDoor(definition=dataclasses.replace(_fabric(), surface=NoOperations(), workers=(planner,)),
                     settings=_settings(),
                     resources_for=lambda context: _resources(), entry="worker", worker="season_planner", model=model)
    return door, door._carried


def _asks_the_child_then_reports() -> list[AIMessage]:
    return [_call("swatch_finder", {"request": "poplin"}, "t1"),
            _call("FabricFindings", {"status": "done", "swatches": ["from-child"]}, "t2")]


def test_A_NESTED_AGENT_RUNS_UNDER_THE_CALLERS_SCOPE_ONE_LEVEL_DEEPER_WITHIN_ITS_SHARE() -> None:
    door, _ = _outer(*_asks_the_child_then_reports())
    result = asyncio.run(door.ask(_a_context(), "Plan it.", run_id="outer-1"))

    ((kind, limits),) = FakeChild.calls
    assert kind == "ask"
    assert limits.depth == 1 and limits.scope == _a_context() and limits.chain == ("swatch_finder",), limits
    assert limits.parent_run.endswith("outer-1") and 0 < limits.model_calls <= _fabric().budget.model_calls, limits
    assert result.state["structured_response"].swatches == ["from-child"]


def test_A_NESTED_AGENTS_SPEND_IS_THE_CALLING_WORKERS() -> None:
    def planner(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("season_planner", "Plans a season's swatches.", "You plan.",
                           [agent_tool("swatch_finder", resources)], FabricFindings, ledger=ledger, definition=_fabric())

    model, _offered = recording(_call("task", {"description": "Plan.", "subagent_type": "orchestrator"}, "c1"),
                                _call("task", {"description": "Plan.", "subagent_type": "season_planner"}, "o1"),
                                *_asks_the_child_then_reports(), AIMessage(content="done."), AIMessage(content="done."))
    spent = WhatTheRunSpent()
    agent = build_chat_agent(_a_context(), _resources(), _settings(), model=model, spent=spent,
                             definition=dataclasses.replace(_fabric(), surface=NoOperations(), workers=(planner,),
                                                                routing=None))
    asyncio.run(start_run(agent, _a_context(), message="Plan.", run_id=uuid.uuid4().hex))

    (run,) = spent.runs.values()
    planner_spent = run.tiers["season_planner"]
    assert planner_spent.model_calls >= 3 + 2 and planner_spent.input_tokens >= 30, planner_spent


def test_A_NESTED_AGENTS_QUESTION_PAUSES_THE_CALLER_AND_THE_ANSWER_RESUMES_IT_WITH_NO_STEP_TWICE() -> None:
    FakeChild.asks = True
    door, _ = _outer(*_asks_the_child_then_reports())
    context = _a_context()

    paused = asyncio.run(door.ask(context, "Plan it.", run_id="outer-3"))
    assert paused.waiting_on is not None and paused.waiting_on.kind == NESTED_AGENT, paused.waiting_on
    assert paused.waiting_on.question == "Which season?"

    done = asyncio.run(door.answer(context, "outer-3", "ss26"))
    assert [call[0] for call in FakeChild.calls] == ["ask", "answer"], "the replay is served the first step"
    assert FakeChild.calls[1][1] == "ss26" and done.waiting_on is None, done


def test_PAST_THE_DEPTH_CAP_A_NESTED_AGENT_IS_DEGRADED_NOT_RUN() -> None:
    result = asyncio.run(ainvoke_agent("swatch_finder", {"request": "poplin"}, resources=None,
                                       limits=AgentLimits(depth=MAX_AGENT_DEPTH + 1)))

    assert result.status == "degraded" and result.outcome == "too_deep" and result.output == Found(swatches=[])
    assert FakeChild.calls == []


def _real_child(**door: Any) -> AgentCapability:
    model, _offered = recording(*[_call("FabricFindings", {"status": "done", "swatches": ["x"]}, f"c{i}")
                                  for i in range(2)])
    return AgentCapability(AgentDoor(definition=_fabric(), settings=_settings(), resources_for=lambda c: _resources(),
                                     entry="worker", worker="composition_worker", model=model, **door),
                           _a_context(), output=Found)


def test_A_PASSED_DEADLINE_OR_A_SPENT_BUDGET_IS_AN_OUTCOME_NOT_AN_EXCEPTION() -> None:
    late = asyncio.run(_real_child().ask(Brief(request="x"), limits=AgentLimits(depth=1, deadline=time.time() - 1)))
    broke = asyncio.run(_real_child().ask(Brief(request="x"), limits=AgentLimits(depth=1, model_calls=2)))

    assert late.outcome == "deadline" and late.output is None, late
    assert broke.outcome == "budget" and broke.output is None, broke


def test_A_SMALLER_SHARE_BECOMES_THE_NESTED_RUNS_BUDGET(monkeypatch: pytest.MonkeyPatch) -> None:
    child, given = _real_child(), []
    real_ask = child.door.ask

    async def ask(*args: Any, budget: Any = None, **kwargs: Any) -> Any:
        given.append(budget)
        return await real_ask(*args, budget=budget, **kwargs)

    monkeypatch.setattr(child.door, "ask", ask)
    asyncio.run(child.ask(Brief(request="x"), limits=AgentLimits(depth=1, model_calls=9)))
    asyncio.run(child.ask(Brief(request="x"), limits=AgentLimits(depth=1, model_calls=10_000)))

    assert given[0].model_calls == 9 and given[1] is None, given


def test_A_NESTED_AGENT_THAT_MAY_NOT_PAUSE_TELLS_ITS_CALLER_WHAT_IT_NEEDED() -> None:
    """Measured live: an inner harness that asked a question it may not pause for came back only as `degraded`, and
    the calling worker reworded its brief blind and called again -- several times. Its question comes back now."""
    m.MANIFEST_SPECS["swatch_finder"] = dataclasses.replace(
        m.MANIFEST_SPECS["swatch_finder"], agent=m.MANIFEST_SPECS["swatch_finder"].agent.model_copy(
            update={"may_pause": False}))
    FakeChild.asks = True
    door, _ = _outer(*_asks_the_child_then_reports())

    result = asyncio.run(door.ask(_a_context(), "Plan it.", run_id="outer-4"))

    reply = next(m for m in result.state["messages"] if getattr(m, "name", "") == "swatch_finder")
    assert "Which season?" in str(reply.content) and "paused" in str(reply.content), reply.content
    assert result.waiting_on is None, "the caller's run does not pause for an agent that may not"
