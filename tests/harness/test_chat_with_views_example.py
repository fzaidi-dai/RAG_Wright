"""`examples/chat_with_views.py` is a working host, not a sketch (CV-4, ADR-0166): its back end streams a run's view
events, serves each view's page and runs the tools a view calls, here with a scripted model."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from tests.harness.fabric import scripted

EXAMPLE = Path(__file__).parents[2] / "examples" / "chat_with_views.py"


def _example():
    spec = importlib.util.spec_from_file_location("chat_with_views_example", EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _call(name: str, args: dict, ident: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": ident, "type": "tool_call"}])


def _client(model=None) -> tuple[TestClient, object]:
    example = _example()
    door = example.desk_door(model=model)
    return TestClient(example.build_app(door, example.desk.DeskContext("acme", "site-1"))), example


def test_a_turn_streams_the_workers_view_then_the_answer():
    model = scripted(
        _call("task", {"description": "Which tickets are open?", "subagent_type": "orchestrator"}, "c1"),
        _call("task", {"description": "List the open tickets.", "subagent_type": "ticket_worker"}, "o1"),
        _call("list_open_tickets", {}, "w1"),
        _call("OpenTickets", {"status": "done", "open": ["pump P-3 leaking", "door sensor stuck"]}, "w2"),
        AIMessage(content="Two are open."), AIMessage(content="Two tickets are open at site-1."))
    client, _ = _client(model)

    with client.stream("POST", "/ask", json={"question": "Which tickets are open?"}) as reply:
        frames = [json.loads(line.removeprefix("data: ")) for line in reply.iter_lines() if line.startswith("data: ")]

    [view] = [frame for frame in frames if frame["name"] == "view"]
    assert view["data"]["tool"] == "list_open_tickets" and view["data"]["kind"] == "prefab"
    assert view["data"]["text"] == "2 open at site-1" and "pump P-3 leaking" in json.dumps(view["data"]["output"])
    assert frames[-1]["name"] == "answer" and frames[-1]["data"]["text"] == "Two tickets are open at site-1."


def test_the_chat_serves_each_views_page_and_its_sandbox_settings():
    client, _ = _client()

    faults = client.get("/views/find_similar_faults").json()
    assert faults["uri"] == "ui://desk/find_similar_faults.html" and "callServerTool" in faults["text"]
    assert faults["_meta"]["ui"]["csp"] == {"resourceDomains": ["https://cdn.jsdelivr.net"]}
    assert client.get("/views/list_open_tickets").json()["uri"] == "ui://desk/prefab.html"
    assert client.get("/views/nothing").status_code == 404
    assert "AppBridge" in client.get("/").text


def test_a_view_calls_a_tool_for_the_callers_scope():
    client, _ = _client()

    found = client.post("/tools/find_similar_faults", json={"arguments": {"symptom": "pump leaking"}}).json()
    assert found["structuredContent"]["similar"] == {"site-1": ["pump P-3 leaking"],
                                                    "site-2": ["pump P-7 leaking"]}
    assert client.post("/tools/list_open_tickets", json={"arguments": {}}).json()["content"][0]["text"] == \
        "2 open at site-1"
    assert client.post("/tools/not_a_tool", json={"arguments": {}}).status_code == 403


def test_a_turn_that_stops_on_a_question_says_it_and_the_next_message_answers_it():
    model = scripted(
        _call("ask_the_user", {"question": "Which site?"}, "c1"),
        AIMessage(content="Two tickets are open at site-1."))
    client, _ = _client(model)

    def frames(body: dict) -> list:
        with client.stream("POST", "/ask", json=body) as reply:
            return [json.loads(line.removeprefix("data: ")) for line in reply.iter_lines() if line.startswith("data: ")]

    asked = frames({"question": "Which tickets are open?"})
    assert asked[-1]["name"] == "question" and asked[-1]["data"]["text"] == "Which site?"
    answered = frames({"question": "site-1", "run_id": asked[-1]["data"]["run_id"], "answering": True})
    assert answered[-1] == {"name": "answer", "data": {"text": "Two tickets are open at site-1.",
                                                        "run_id": asked[-1]["data"]["run_id"]}}
