"""CV-5 (ADR-0166): MCP servers as a tool surface. A worker calls a served tool as one of its own, with the run's own
credentials; the tool's view comes with it; a tool only a view may call is never the model's. Against a real FastMCP
server over HTTP on localhost."""
from __future__ import annotations

import asyncio
import dataclasses
import socket

import pytest
from fastmcp import FastMCP
from fastmcp.server.dependencies import get_http_headers

from rag_wright.api import HtmlView, ViewCSP, add_views
from rag_wright.harness import AgentDoor, CombinedSurface, McpToolSurface
from rag_wright.harness.tiers import refuse_unworked
from tests.harness.fabric import FabricToolSurface, _a_context, _fabric, _resources, _settings
from tests.harness.precedents import _call, recording

PAGE = "<!doctype html><title>rolls</title>"


def _mill_server() -> FastMCP:
    mill = FastMCP(name="mill")

    @mill.tool
    def count_rolls(fabric: str) -> dict:
        """Count the rolls of a fabric in stock for the caller's account."""
        return {"fabric": fabric, "rolls": 12, "for": get_http_headers(include={"authorization"}).get("authorization", "nobody")}

    @mill.tool
    def reserve_roll(fabric: str) -> dict:
        """Reserve one roll (from the view's button only)."""
        return {"reserved": fabric, "for": get_http_headers(include={"authorization"}).get("authorization", "nobody")}

    return add_views(mill, {"count_rolls": HtmlView(html=PAGE, csp=ViewCSP(connect_domains=["https://mill.example"]),
                                                    permissions=["clipboard_write"]),
                            "reserve_roll": HtmlView(html=PAGE, page="count_rolls", visibility=["app"])})


@pytest.fixture
async def mill():
    """The mill's server on a free local port, and its connection."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    task = asyncio.create_task(_mill_server().run_http_async(show_banner=False, host="127.0.0.1", port=port,
                                                             log_level="warning"))
    for _ in range(100):
        try:
            _reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.close()
            break
        except OSError:
            await asyncio.sleep(0.05)
    yield {"transport": "streamable_http", "url": f"http://127.0.0.1:{port}/mcp"}
    task.cancel()


def _token(context) -> dict:
    return {"authorization": f"Bearer {context.account}"}


async def test_a_servers_tools_are_a_surface_and_each_call_carries_the_runs_credentials(mill):
    surface = await McpToolSurface.connect({"mill": mill}, headers_for=_token)

    assert surface.exposed_names == {"mill.count_rolls"}  # `reserve_roll` is the view's only
    [tool] = surface.build(_a_context(), None)
    result = await tool.ainvoke({"type": "tool_call", "name": "count_rolls", "args": {"fabric": "poplin"}, "id": "1"})
    assert result.artifact["structured_content"] == {"fabric": "poplin", "rolls": 12, "for": "Bearer acme-mills"}


async def test_a_served_tools_view_comes_with_it(mill):
    surface = await McpToolSurface.connect({"mill": mill}, headers_for=_token)

    view = surface.views["count_rolls"]
    assert view.html == PAGE and view.csp.connect_domains == ["https://mill.example"]
    assert view.permissions == ["clipboard_write"]
    assert set(surface.views) == {"count_rolls"}  # a view-only tool's view is never shown: no run calls it


async def test_a_caller_with_no_credentials_gets_no_tools(mill):
    surface = await McpToolSurface.connect({"mill": mill}, headers_for=lambda context: None)
    with pytest.raises(PermissionError, match="no credentials"):
        surface.build(_a_context(), None)


async def test_two_servers_serving_one_tool_name_are_refused(mill):
    with pytest.raises(ValueError, match="count_rolls"):
        await McpToolSurface.connect({"mill": mill, "again": mill}, headers_for=_token)


def _mill_worker(surface):
    from rag_wright.harness import WorkerReport, worker_spec

    class RollCount(WorkerReport):
        rolls: int = 0

    def mill_worker(context, resources, ledger=None):
        return worker_spec("mill_worker", "Counts rolls in stock at the mill.", "Count the rolls asked about.",
                           surface.build(context, resources, only=["mill.count_rolls"]), RollCount, ledger=ledger)

    return mill_worker


async def test_a_worker_calls_a_served_tool_and_the_client_sees_its_view(mill):
    served = await McpToolSurface.connect({"mill": mill}, headers_for=_token)
    combined = CombinedSurface(FabricToolSurface(), served)
    fabric = _fabric()
    definition = dataclasses.replace(fabric, surface=combined, workers=(*fabric.workers, _mill_worker(served)),
                                     views=dict(served.views))
    model, _offered = recording(_call("count_rolls", {"fabric": "poplin"}, "c1"),
                                _call("RollCount", {"status": "done", "rolls": 12}, "c2"))
    refuse_unworked(definition, _a_context())  # the served views pass the agent build's check
    door = AgentDoor(definition=definition, settings=_settings(), resources_for=lambda context: _resources(),
                     entry="worker", worker="mill_worker", model=model, name="fabric")
    events: list = []
    await door.ask(_a_context(), "How many poplin rolls?", on_event=events.append)

    [view] = [event for event in events if event.name == "view"]
    assert view.data["output"] == {"fabric": "poplin", "rolls": 12, "for": "Bearer acme-mills"}
    assert door.view_resource("count_rolls")["text"] == PAGE
    # the view's button reaches the tool the model is never offered, with the caller's credentials
    reserved = await door.call_from_view(_a_context(), "reserve_roll", {"fabric": "poplin"})
    assert reserved["isError"] is False and "Bearer acme-mills" in reserved["content"][0]["text"]
