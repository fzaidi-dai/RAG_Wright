"""MCP-3 (ADR-0159): runs that outlast a call.

A run's events stream from the resumed half as from the first; a surface can start a run in the background and
read whether it is still going, from a run registry that a second server process sharing the same Valkey sees too;
and over MCP a run reports progress, can be started without waiting, or runs as an MCP task for a client that
speaks the tasks protocol.
"""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest
from langchain_core.messages import AIMessage

from rag_wright.harness.door import AgentDoor, RunBusy
from rag_wright.harness.liveness import InMemoryRuns, ValkeyRuns
from rag_wright.harness.runs import RunOutcome
from tests.harness.fabric import FabricContext, _fabric, _resources, _settings, scripted, slow_from

VALKEY_URL = os.environ.get("RAG_TEST_VALKEY_URL", "redis://127.0.0.1:6380/0")


def _context() -> FabricContext:
    return FabricContext(account="acme-mills", season="ss26", collection="resort")


def _asks_then_answers() -> list[AIMessage]:
    return [AIMessage(content="", tool_calls=[{"name": "ask_the_user", "args": {"question": "Which season?"},
                                               "id": "q1", "type": "tool_call"}]),
            AIMessage(content="Using ss26.")]


def _door(model, *, entry: str = "chat_manager", runs=None) -> AgentDoor:
    return AgentDoor(definition=_fabric(), resources_for=lambda context: _resources(), settings=_settings(),
                     entry=entry, model=model, runs=runs or InMemoryRuns())


async def _until(predicate, *, within: float = 10.0) -> None:
    for _ in range(int(within / 0.05)):
        if await predicate():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("the condition never held")


# --- the harness: a resume streams like a start ----------------------------------------------------------


async def test_A_RESUMED_RUN_STREAMS_ITS_EVENTS_AND_FINISHES() -> None:
    events: list = []
    door = _door(scripted(*_asks_then_answers()))
    paused = await door.ask(_context(), "Find me a jersey.", on_event=events.append)

    assert paused.outcome == RunOutcome.WAITING_ON_A_PERSON
    assert any(e.name == "waiting" for e in events), [e.name for e in events]

    events.clear()
    done = await door.answer(_context(), paused.run_id, "ss26", on_event=events.append)

    assert done.outcome == RunOutcome.COMPLETE
    assert events, "the resumed half emitted nothing"


# --- the door: background runs and whether a run is still going -----------------------------------------


async def test_A_RUN_STARTED_IN_THE_BACKGROUND_READS_AS_RUNNING_THEN_FINISHED() -> None:
    door = _door(slow_from(1, 0.5, AIMessage(content="Here are three jerseys.")))

    run_id = await door.start(_context(), "Find me a jersey.")

    assert (await door.live(_context(), run_id)).running
    await _until(lambda: _finished(door, run_id))
    assert (await door.read(_context(), run_id)).outcome == RunOutcome.COMPLETE


async def _finished(door: AgentDoor, run_id: str) -> bool:
    return not (await door.live(_context(), run_id)).running


async def test_A_RUN_THAT_IS_STILL_GOING_CANNOT_BE_ASKED_OR_ANSWERED_AGAIN() -> None:
    door = _door(slow_from(1, 0.5, AIMessage(content="Here are three jerseys.")))
    run_id = await door.start(_context(), "Find me a jersey.")

    with pytest.raises(RunBusy):
        await door.ask(_context(), "And a twill?", run_id=run_id)
    await _until(lambda: _finished(door, run_id))


async def test_A_BACKGROUND_RUN_THAT_FAILS_SAYS_SO() -> None:
    door = _door(scripted())  # a model with nothing to say: the first call raises

    run_id = await door.start(_context(), "Find me a jersey.")
    await _until(lambda: _finished(door, run_id))

    live = await door.live(_context(), run_id)
    assert not live.running and live.error, live


async def test_A_PAUSED_BACKGROUND_RUN_IS_ANSWERED_IN_THE_BACKGROUND() -> None:
    door = _door(scripted(*_asks_then_answers()))
    run_id = await door.start(_context(), "Find me a jersey.")
    await _until(lambda: _finished(door, run_id))
    assert (await door.read(_context(), run_id)).waiting_on.question == "Which season?"

    await door.resume(_context(), run_id, "ss26")
    await _until(lambda: _finished(door, run_id))

    assert (await door.read(_context(), run_id)).outcome == RunOutcome.COMPLETE


# --- the registry: one contract, in memory and on Valkey -------------------------------------------------


def _registries():
    yield pytest.param(lambda: InMemoryRuns(), id="memory")
    yield pytest.param(lambda: ValkeyRuns(VALKEY_URL, prefix=f"test-{uuid.uuid4().hex}", ttl_s=2),
                       id="valkey", marks=pytest.mark.valkey)


@pytest.mark.parametrize("make", _registries())
async def test_THE_REGISTRY_HOLDS_ONE_RUN_AT_A_TIME_AND_KEEPS_ITS_FAILURE(make) -> None:
    runs = make()

    assert await runs.begin("t1") is True
    assert await runs.begin("t1") is False, "a second begin on a running run must be refused"
    assert (await runs.live("t1")).running

    await runs.end("t1", error="ModelTooSlow: no answer")

    live = await runs.live("t1")
    assert not live.running and live.error == "ModelTooSlow: no answer"
    assert await runs.begin("t1") is True and (await runs.live("t1")).error is None, "a new start clears it"
    await runs.end("t1")


@pytest.mark.valkey
async def test_A_RUN_WHOSE_PROCESS_DIED_STOPS_READING_AS_RUNNING() -> None:
    """No heartbeat, no liveness: a process that died mid-run leaves a key that expires, never a run that reads as
    running forever."""
    runs = ValkeyRuns(VALKEY_URL, prefix=f"test-{uuid.uuid4().hex}", ttl_s=1)
    assert await runs.begin("t1")

    await asyncio.sleep(1.5)

    assert not (await runs.live("t1")).running


@pytest.mark.valkey
async def test_A_SECOND_PROCESS_SHARING_VALKEY_SEES_THE_RUN_GOING() -> None:
    prefix = f"test-{uuid.uuid4().hex}"
    here, there = ValkeyRuns(VALKEY_URL, prefix=prefix), ValkeyRuns(VALKEY_URL, prefix=prefix)

    await here.begin("t1")
    assert (await there.live("t1")).running and await there.begin("t1") is False
    await here.end("t1")
    assert not (await there.live("t1")).running


# --- over MCP ------------------------------------------------------------------------------------------


def _server(door: AgentDoor):
    from rag_wright.harness.mcp import build_agent_mcp

    return build_agent_mcp(door, scope_for=lambda token: _context())


async def test_A_CALL_THAT_WAITS_IS_SENT_PROGRESS() -> None:
    from fastmcp import Client

    progress: list = []

    async def on_progress(value, total, message):
        progress.append(message)

    async with Client(_server(_door(scripted(AIMessage(content="Here are three jerseys."))))) as client:
        done = (await client.call_tool("ask", {"message": "Find me a jersey."}, progress_handler=on_progress)).data

    assert done["outcome"] == "complete"
    assert progress, "the run produced events and the caller was told none of them"


async def test_A_CALL_THAT_DOES_NOT_WAIT_RETURNS_RUNNING_AND_STATUS_FOLLOWS_IT() -> None:
    from fastmcp import Client

    door = _door(slow_from(1, 0.5, AIMessage(content="Here are three jerseys.")))
    async with Client(_server(door)) as client:
        started = (await client.call_tool("ask", {"message": "Find me a jersey.", "wait": False})).data
        assert started["outcome"] == "running" and started["run_id"]

        async def complete() -> bool:
            return (await client.call_tool("status", {"run_id": started["run_id"]})).data["outcome"] == "complete"

        await _until(complete)


async def test_A_CLIENT_THAT_SPEAKS_THE_TASKS_PROTOCOL_GETS_A_TASK() -> None:
    from fastmcp import Client

    door = _door(scripted(*_asks_then_answers()))
    async with Client(_server(door)) as client:
        task = await client.call_tool("ask", {"message": "Find me a jersey."}, task=True)
        paused = (await task.result()).data
        assert paused["outcome"] == "waiting_on_a_person"

        task = await client.call_tool("answer", {"run_id": paused["run_id"], "answer": "ss26"}, task=True)
        done = (await task.result()).data

    assert done["outcome"] == "complete" and done["answer"] == "Using ss26."


# --- the scope from an authenticated request, waiting or as a task --------------------------------------


def _authenticated_server(door: AgentDoor, seen: list):
    from fastmcp.server.auth.providers.jwt import StaticTokenVerifier

    from rag_wright.harness.mcp import build_agent_mcp

    def scope_for(token):
        seen.append(token.client_id)
        return FabricContext(account=token.client_id, season="ss26", collection="resort")

    auth = StaticTokenVerifier(tokens={"alice-token": {"client_id": "alice", "scopes": []},
                                       "bob-token": {"client_id": "bob", "scopes": []}})
    return build_agent_mcp(door, scope_for=scope_for, auth=auth)


async def test_EACH_CALL_RUNS_UNDER_ITS_OWN_TOKEN_WAITING_OR_AS_A_TASK() -> None:
    """Over real HTTP with bearer tokens: a task-protocol call resolves the caller's own scope in the task worker, and
    another caller cannot read the run."""
    from fastmcp import Client
    from fastmcp.exceptions import ToolError
    from fastmcp.utilities.tests import run_server_async

    seen: list = []
    server = _authenticated_server(_door(scripted(*_asks_then_answers())), seen)
    async with run_server_async(server) as url:
        async with Client(url, auth="alice-token") as alice, Client(url, auth="bob-token") as bob:
            task = await alice.call_tool("ask", {"message": "Find me a jersey."}, task=True)
            paused = (await task.result()).data
            assert paused["outcome"] == "waiting_on_a_person"

            with pytest.raises(ToolError, match="no run"):
                await bob.call_tool("status", {"run_id": paused["run_id"]})
            done = (await alice.call_tool("answer", {"run_id": paused["run_id"], "answer": "ss26"})).data

    assert done["outcome"] == "complete"
    assert seen == ["alice", "bob", "alice"], seen


async def test_A_SERVER_WITH_AUTH_REFUSES_A_CALL_THAT_CARRIES_NO_TOKEN() -> None:
    """A token that does not arrive (a transport without auth, a task whose snapshot was lost) must not fall back to
    any scope: with `auth=` set, no token means no run."""
    from fastmcp import Client
    from fastmcp.exceptions import ToolError

    seen: list = []
    async with Client(_authenticated_server(_door(scripted(AIMessage(content="x"))), seen)) as client:
        with pytest.raises(ToolError, match="authenticated"):
            await client.call_tool("ask", {"message": "Find me a jersey."})
    assert seen == []


async def test_A_TASK_ASKS_ITS_QUESTION_INLINE_AND_FINISHES() -> None:
    """A task-protocol client that can be asked gets the question while the task runs (`input_required`), and the
    task finishes on its answer."""
    from fastmcp import Client

    asked: list = []

    async def person(message, response_type, params, context):
        asked.append(message)
        return "ss26"

    async with Client(_server(_door(scripted(*_asks_then_answers()))), elicitation_handler=person) as client:
        task = await client.call_tool("ask", {"message": "Find me a jersey."}, task=True)
        done = (await task.result()).data

    assert asked == ["Which season?"] and done["outcome"] == "complete", (asked, done)


async def test_A_CLIENT_THAT_KNOWS_NOTHING_OF_TASKS_IS_SERVED_BOTH_WAYS() -> None:
    """The plain MCP SDK client, declaring no task support (tasks left the MCP specification; they are expected back
    as an extension): a call that waits finishes, and `wait: false` then `status` follows a run to its answer."""
    import json

    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client
    from fastmcp.utilities.tests import run_server_async

    door = _door(slow_from(2, 0.3, AIMessage(content="Three jerseys."), AIMessage(content="Two twills.")))
    async with run_server_async(_server(door)) as url:
        async with streamablehttp_client(url) as (read, write, _), ClientSession(read, write) as session:
            declared = await session.initialize()
            assert session._task_handlers.build_capability() is None, "this client must declare no task support"
            assert declared.capabilities.tools is not None

            def data(result):
                return json.loads(result.content[0].text)

            waited = data(await session.call_tool("ask", {"message": "Find me a jersey."}))
            started = data(await session.call_tool("ask", {"message": "And a twill?", "wait": False}))
            assert started["outcome"] == "running"

            async def complete() -> bool:
                followed = data(await session.call_tool("status", {"run_id": started["run_id"]}))
                return followed["outcome"] == "complete"

            await _until(complete)

    assert waited["outcome"] == "complete" and waited["answer"] == "Three jerseys."


# --- MA-3 (ADR-0164): the run view -----------------------------------------------------------------------


async def test_THE_AGENT_SERVER_CAN_SHOW_ITS_RUNS_IN_ONE_VIEW() -> None:
    """`view=True` links `ask`, `answer` and `status` to one engine page, which loads the MCP Apps SDK it declares."""
    from fastmcp import Client

    from rag_wright.harness.mcp import RUN_VIEW_SDK, build_agent_mcp

    server = build_agent_mcp(_door(scripted(AIMessage(content="Here are three jerseys."))),
                             scope_for=lambda token: _context(), name="desk", view=True)
    async with Client(server) as client:
        links = {t.name: (t.meta or {}).get("ui") for t in await client.list_tools()}
        [page] = await client.read_resource("ui://desk/run.html")
        done = await client.call_tool("ask", {"message": "Find me a jersey."})

    assert links == {name: {"resourceUri": "ui://desk/run.html"} for name in ("ask", "answer", "status")}
    assert page.mimeType == "text/html;profile=mcp-app" and RUN_VIEW_SDK in page.text
    assert page.meta["ui"]["csp"] == {"resourceDomains": ["https://cdn.jsdelivr.net"]}
    assert done.structured_content["outcome"] == "complete"  # the view reads the same envelope


async def test_THE_RUN_VIEW_USES_ONLY_WHAT_THE_SDK_PROVIDES() -> None:
    """The page's calls, checked against `@modelcontextprotocol/ext-apps` 2.1.0's `App` (grounded 2026-12-17), and
    the tools it calls are the server's own."""
    from importlib.resources import files

    page = files("rag_wright.harness").joinpath("views/run.html").read_text()
    for used in ("new App(", "app.ontoolresult", "app.onhostcontextchanged", "app.callServerTool(", "app.openLink(",
                 "app.sendMessage(", "applyHostStyleVariables(", "applyDocumentTheme(", "app.connect("):
        assert used in page, used
    for tool in ('call("status"', 'call("answer"'):
        assert tool in page, tool


def test_WITHOUT_A_VIEW_THE_AGENT_SERVER_IS_UNCHANGED() -> None:
    import asyncio

    from fastmcp import Client

    async def links():
        async with Client(_server(_door(scripted(AIMessage(content="Hi."))))) as client:
            return [(t.meta or {}).get("ui") for t in await client.list_tools()], await client.list_resources()

    tools, resources = asyncio.run(links())
    assert tools == [None, None, None] and resources == []
