"""WP-1 and WP-1b live: two real workers dispatched in one turn, and two nested agents, are held to one budget.

The planning tiers are scripted, so both workers start at once every time; the workers run on the engine's default
model. With room, both finish. With one call left, one real call is made. About 12 model calls in all.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from pydantic import BaseModel

from rag_wright.harness import RunBudget, WhatTheRunSpent, build_chat_agent, start_run, thread_for, worker_spec
from rag_wright.models.profiles import ModelRole, model_for
from tests.harness.fabric import FabricFindings, FabricToolSurface, _a_context, _fabric, _resources, _settings, scripted
from tests.harness.precedents import _delegate

pytestmark = pytest.mark.model

NAMES = ("worker_1", "worker_2")


def _named(name: str) -> Any:
    return lambda context, resources, ledger=None: worker_spec(
        name, "Finds fabric compositions matching a requirement set.",
        "Call match_compositions once with the requirement, then report the matching ids in `swatches`.",
        FabricToolSurface().build(context, resources), FabricFindings, ledger=ledger, definition=_fabric(),
        model_id=model_for(ModelRole.GENERAL))


@pytest.mark.parametrize(("model_calls", "all_finish"), [(30, True), (7, False)])
def test_TWO_REAL_WORKERS_TOGETHER_STAY_WITHIN_THE_SHARE(model_calls: int, all_finish: bool) -> None:
    both = AIMessage(content="", tool_calls=[
        {"name": "task", "id": f"t-{name}", "type": "tool_call",
         "args": {"description": "Match: cotton poplin, 120 gsm.", "subagent_type": name}} for name in NAMES])
    definition = dataclasses.replace(_fabric(), workers=tuple(_named(name) for name in NAMES), routing=None,
                                     budget=RunBudget(model_calls=model_calls, reserve=2))
    spent = WhatTheRunSpent()
    agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=definition, spent=spent,
                             model=scripted(_delegate("Match poplin."), both, AIMessage(content="Matched."),
                                            AIMessage(content="Matched.")))

    run = asyncio.run(start_run(agent, _a_context(), message="Match poplin twice."))

    workers = [spent.of(thread_for(_a_context(), run.run_id)).of(name) for name in NAMES]
    print(json.dumps([dataclasses.asdict(worker) for worker in workers]))
    calls = sum(worker.model_calls for worker in workers)
    if all_finish:
        assert calls >= 4 and not any(worker.stopped_by_budget for worker in workers), workers
    else:
        assert calls == 1 and any(worker.stopped_by_budget for worker in workers), workers
    assert all(worker.input_tokens for worker in workers if worker.model_calls), workers


@pytest.mark.parametrize(("model_calls", "nested_calls"), [(30, 4), (8, 3)])
def test_TWO_REAL_NESTED_AGENTS_TOGETHER_STAY_WITHIN_THEIR_CALLERS_SHARE(
        model_calls: int, nested_calls: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """WP-1b: the calling worker is scripted, each agent it invokes is a whole harness on the real model. Each needs two
    calls; in the second case the caller's share leaves the two of them three."""
    from rag_wright.capabilities import manifests, registry
    from rag_wright.harness import AgentDoor, agent_tool
    from rag_wright.pack_sdk import AgentBoundary

    here = "tests.harness.test_harness_run_budget_live"
    monkeypatch.setattr(manifests, "MANIFEST_SPECS", {})
    monkeypatch.setattr(registry, "_canonical_slugs", set(registry.ENGINE_CAPABILITY_SLUGS))
    registry.register_canonical_slugs(["swatch_finder"])
    manifests.register_capability(manifests.CapabilityManifest(
        slug="swatch_finder", kind="agent", display_name="Swatch finder", description="Finds swatches for a brief.",
        representative_queries=("find swatches for a brief", "which swatches match"), impl_ref=f"{here}:swatch_finder",
        agent=AgentBoundary(input_contract=f"{here}:Brief", output_contract=f"{here}:Found",
                            degrade={"swatches": []})))

    def planner(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("planner", "Plans.", "You plan.", [agent_tool("swatch_finder", resources)], FabricFindings,
                           ledger=ledger, definition=_fabric())

    both = AIMessage(content="", tool_calls=[
        {"name": "swatch_finder", "id": f"t{n}", "type": "tool_call",
         "args": {"request": f"Match for order {n}: cotton poplin, 120 gsm."}} for n in (1, 2)])
    report = AIMessage(content="", tool_calls=[{"name": "FabricFindings", "id": "r", "type": "tool_call",
                                                "args": {"status": "done", "swatches": ["x"]}}])
    door = AgentDoor(definition=dataclasses.replace(_fabric(), workers=(planner,), routing=None,
                                                    budget=RunBudget(model_calls=model_calls, reserve=1)),
                     settings=_settings(), resources_for=lambda _context: _resources(), entry="worker",
                     worker="planner", model=scripted(both, report))
    door._agent(_a_context(), "live")  # opens the run's tally, held here: a finished run's is dropped
    thread = thread_for(_a_context(), "live")
    spent = door._carried[thread]["spent"].of(thread).of("planner")

    result = asyncio.run(door.ask(_a_context(), "Plan it.", run_id="live"))

    replies = [str(m.content) for m in result.state["messages"] if getattr(m, "name", "") == "swatch_finder"]
    print(json.dumps({"planner": dataclasses.asdict(spent), "replies": replies}))
    assert spent.model_calls == 1 + nested_calls + 1 and spent.input_tokens > 0, spent
    assert len(replies) == 2 and result.state["structured_response"].status == "done"


class Brief(BaseModel):
    request: str


class Found(BaseModel):
    swatches: list[str]


def swatch_finder(resources: Any) -> Any:
    from rag_wright.harness import AgentCapability, AgentDoor

    definition = dataclasses.replace(_fabric(), workers=(_named("worker_1"),), routing=None,
                                     budget=RunBudget(model_calls=20, reserve=1))
    return AgentCapability(AgentDoor(definition=definition, settings=_settings(), entry="worker", worker="worker_1",
                                     resources_for=lambda _context: _resources()), _a_context(), output=Found)


def test_A_REAL_WORKER_CUT_OFF_BY_ITS_CAP_READS_BACK_AS_PARTIAL() -> None:
    """WP-1c: capped at one model call, the worker has its tool's result and no call left to report it with."""
    from rag_wright.harness import AgentDoor, RunOutcome

    def capped(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("capped", "Finds fabric compositions matching a requirement set.",
                           "Call match_compositions once with the requirement, then report the matching ids.",
                           FabricToolSurface().build(context, resources), FabricFindings, ledger=ledger,
                           definition=_fabric(), model_id=model_for(ModelRole.GENERAL), model_calls=1)

    door = AgentDoor(definition=dataclasses.replace(_fabric(), workers=(capped,), routing=None), settings=_settings(),
                     resources_for=lambda _context: _resources(), entry="worker", worker="capped")

    run = asyncio.run(door.ask(_a_context(), "Match: cotton poplin, 120 gsm."))

    print(json.dumps({"outcome": str(run.outcome), "last": run.state["messages"][-1].content}))
    assert run.outcome is RunOutcome.PARTIAL and "cotton-poplin" in run.state["messages"][-1].content
