"""CV-1, CV-2 (ADR-0166): a product's views go on its agent definition, keyed by the name a tool is called by, so the
views its MCP server shows in Claude are the ones its own chat shows; a viewed tool's result reaches the client as a
`view` run event, never through the model."""
import asyncio
import dataclasses
import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import ToolMessage

from rag_wright.api import HtmlView, PrefabView
from rag_wright.harness import AgentDoor
from rag_wright.harness.events import translate
from rag_wright.harness.shown import ShowTheViews
from rag_wright.harness.tiers import refuse_unworked
from tests.harness.fabric import _a_context, _fabric, _resources, _settings
from tests.harness.precedents import _call, recording

PAGE = HtmlView(html="<!doctype html><title>mills</title>")


def _table(output: dict):
    from prefab_ui.components import Text

    return Text(content=", ".join(output["mills"]))


def test_a_definition_has_no_views_by_default():
    assert dict(_fabric().views) == {}


def test_a_view_is_keyed_by_the_name_its_tool_is_called_by():
    definition = dataclasses.replace(_fabric(), views={"list_mills": PAGE})
    refuse_unworked(definition, _a_context())  # a worker holds `list_mills`
    assert definition.views["list_mills"] is PAGE


def test_a_view_no_workers_tool_is_called_by_is_refused_when_the_agent_is_built():
    definition = dataclasses.replace(_fabric(), views={"fabric.list_mills": PAGE})
    with pytest.raises(ValueError, match="fabric.list_mills"):
        refuse_unworked(definition, _a_context())


def test_a_view_must_be_a_view():
    with pytest.raises(TypeError, match="HtmlView or PrefabView"):
        dataclasses.replace(_fabric(), views={"list_mills": "<html>"})


def test_a_prefab_view_without_the_apps_extra_is_refused_with_the_definition(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "prefab_ui", None)
    with pytest.raises(ImportError, match=r"rag-wright\[apps\]"):
        dataclasses.replace(_fabric(), views={"list_mills": PrefabView(render=_table)})


async def test_the_operations_server_serves_the_definitions_views():
    from fastmcp import Client

    from rag_wright.harness.mcp import build_operations_mcp

    definition = dataclasses.replace(_fabric(), views={"list_mills": PAGE})
    server = build_operations_mcp(definition.surface, only={"fabric.list_mills"}, scope_for=lambda token: None,
                                  resources_for=lambda scope: None, name="fabric", views=definition.views)
    async with Client(server) as client:
        listed = {tool.name: tool.meta for tool in await client.list_tools()}
    assert listed["list_mills"]["ui"]["resourceUri"] == "ui://fabric/list_mills.html"


# --- CV-2: the view event --------------------------------------------------------------------------------------


def _request(name: str, written: list) -> SimpleNamespace:
    return SimpleNamespace(tool_call={"name": name, "args": {"season": "ss26"}, "id": "call-1"},
                           runtime=SimpleNamespace(stream_writer=written.append))


def _answered(content: str, status: str = "success"):
    return lambda request: ToolMessage(content=content, name=request.tool_call["name"], tool_call_id="call-1",
                                       status=status)


def test_a_viewed_tools_result_is_written_for_the_client_and_returned_unchanged():
    written: list = []
    returned = ShowTheViews({"list_mills": PAGE}).wrap_tool_call(_request("list_mills", written),
                                                                 _answered('{"mills": ["mill-a"]}'))

    assert returned.content == '{"mills": ["mill-a"]}'
    assert written == [{"view": {"tool": "list_mills", "call_id": "call-1", "input": {"season": "ss26"},
                                 "kind": "html", "output": {"mills": ["mill-a"]}, "text": '{"mills": ["mill-a"]}'}}]


def test_a_prefab_view_is_drawn_and_has_its_text():
    written: list = []
    view = PrefabView(render=_table, text=lambda output: f"{len(output['mills'])} mills")
    ShowTheViews({"list_mills": view}).wrap_tool_call(_request("list_mills", written),
                                                      _answered('{"mills": ["mill-a", "mill-b"]}'))

    shown = written[0]["view"]
    assert shown["kind"] == "prefab" and shown["text"] == "2 mills"
    assert "mill-a, mill-b" in json.dumps(shown["output"])


def test_an_unviewed_tool_or_a_failed_call_shows_nothing():
    written: list = []
    shows = ShowTheViews({"list_mills": PAGE})
    shows.wrap_tool_call(_request("match_compositions", written), _answered("{}"))
    shows.wrap_tool_call(_request("list_mills", written), _answered("mill feed is down", status="error"))
    assert written == []


def test_a_view_that_fails_to_draw_costs_the_view_not_the_answer():
    written: list = []

    def broken(output):
        raise KeyError("nope")

    returned = ShowTheViews({"list_mills": PrefabView(render=broken)}).wrap_tool_call(
        _request("list_mills", written), _answered('{"mills": []}'))
    assert returned.content == '{"mills": []}' and written == []


def test_the_stream_turns_a_written_view_into_a_view_event():
    [event] = translate(("tools:abc",), "custom", {"view": {"tool": "list_mills"}})
    assert (event.name, event.data, event.namespace) == ("view", {"tool": "list_mills"}, "tools:abc")


def test_a_run_tells_its_client_the_view_and_the_model_its_text():
    model, _offered = recording(_call("list_mills", {}, "c1"),
                               _call("FabricFindings", {"status": "done", "swatches": [], "mills": ["mill-a"]}, "c2"))
    door = AgentDoor(definition=dataclasses.replace(_fabric(), views={"list_mills": PAGE}), settings=_settings(),
                     resources_for=lambda context: _resources(), entry="worker", worker="composition_worker",
                     model=model)
    events: list = []
    done = asyncio.run(door.ask(_a_context(), "Which mills?", on_event=events.append))

    [view] = [event for event in events if event.name == "view"]
    assert view.data["tool"] == "list_mills" and view.data["output"] == {"mills": ["mill-a", "mill-b"]}
    [told] = [m for m in done.state["messages"] if isinstance(m, ToolMessage) and m.name == "list_mills"]
    assert json.loads(told.content) == {"mills": ["mill-a", "mill-b"]}  # the model is told what it was before


def test_a_worker_under_the_orchestrator_tells_the_client_its_view_in_its_own_namespace():
    from langchain_core.messages import AIMessage

    from tests.harness.precedents import _delegate

    model, _offered = recording(
        _delegate("Which mills can we order from?"),
        _call("task", {"description": "List the mills.", "subagent_type": "composition_worker"}, "t1"),
        _call("list_mills", {}, "c1"),
        _call("FabricFindings", {"status": "done", "swatches": [], "mills": ["mill-a", "mill-b"]}, "r1"),
        AIMessage(content="Mill A and mill B."), AIMessage(content="Mill A and mill B."))
    door = AgentDoor(definition=dataclasses.replace(_fabric(), views={"list_mills": PAGE}, routing=None),
                     settings=_settings(), resources_for=lambda context: _resources(), model=model)
    events: list = []
    asyncio.run(door.ask(_a_context(), "Which mills?", on_event=events.append))

    [view] = [event for event in events if event.name == "view"]
    assert view.data["output"] == {"mills": ["mill-a", "mill-b"]} and view.namespace.count("tools:") == 2
