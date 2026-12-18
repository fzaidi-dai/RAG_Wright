"""CV-2 live (ADR-0166): on the engine's default model, a chat run's worker calls a viewed tool and the client is sent
its view, from the worker's namespace, while the answer is still composed from the tool's text."""
from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import pytest

from rag_wright.api import HtmlView, measure_usage
from rag_wright.harness import AgentDoor, RunOutcome
from rag_wright.models.profiles import ModelRole, model_for
from tests.harness.fabric import _a_context, _fabric, _resources
from tests.harness.test_harness_mcp_surface import mill  # noqa: F401 (the fixture)

pytestmark = pytest.mark.model

MODEL = model_for(ModelRole.GENERAL)


async def test_a_chat_runs_viewed_tool_reaches_the_client_as_a_view():
    definition = dataclasses.replace(_fabric(), model_id_for=lambda settings: MODEL,
                                     views={"list_mills": HtmlView(html="<!doctype html><title>mills</title>")})
    door = AgentDoor(definition=definition, resources_for=lambda context: _resources(), settings=SimpleNamespace())
    events: list = []

    with measure_usage() as usage:
        done = await door.ask(_a_context(), "Which mills can this account order from?", on_event=events.append)

    views = [event for event in events if event.name == "view"]
    print(f"\nlive view run: {usage.calls} calls, ${usage.cost_usd:.5f}, events "
          f"{[event.name for event in events if event.name != 'token']}")
    assert done.outcome == RunOutcome.COMPLETE, done.outcome
    assert views, "the worker's list_mills call sent no view"
    assert views[0].data["tool"] == "list_mills" and views[0].data["output"] == {"mills": ["mill-a", "mill-b"]}
    assert "tools:" in views[0].namespace  # from the worker, not the chat-manager
    assert "mill-a" in done.state["messages"][-1].content.lower().replace(" ", "-")


async def test_a_worker_uses_a_served_mcp_tool_with_the_callers_credentials_and_shows_its_view(mill):  # noqa: F811 (the fixture)
    """CV-5 live: a real model dispatches a worker whose only tool is served by an MCP server over HTTP."""
    from rag_wright.harness import CombinedSurface, McpToolSurface
    from tests.harness.fabric import FabricToolSurface
    from tests.harness.test_harness_mcp_surface import _mill_worker, _token

    served = await McpToolSurface.connect({"mill": mill}, headers_for=_token)
    fabric = _fabric()
    definition = dataclasses.replace(
        fabric, surface=CombinedSurface(FabricToolSurface(), served), workers=(*fabric.workers, _mill_worker(served)),
        views=dict(served.views), model_id_for=lambda settings: MODEL)
    door = AgentDoor(definition=definition, resources_for=lambda context: _resources(), settings=SimpleNamespace(),
                     entry="orchestrator")
    events: list = []

    with measure_usage() as usage:
        done = await door.ask(_a_context(), "Ask the mill how many rolls of poplin are in stock.",
                              on_event=events.append)

    views = [event for event in events if event.name == "view"]
    print(f"\nlive MCP surface run: {usage.calls} calls, ${usage.cost_usd:.5f}")
    assert done.outcome == RunOutcome.COMPLETE, done.outcome
    assert views and views[0].data["output"]["for"] == "Bearer acme-mills"
    assert "12" in done.state["messages"][-1].content
