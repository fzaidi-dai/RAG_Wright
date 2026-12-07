"""MCP-1 (ADR-0159): one door over a product's agent, opened at the tier configuration names, and the same agent
served over MCP for other agents to call.

Driven through the fabric product (a three-part scope, its own worker and tools) with a scripted model, so each
assertion is about the mechanism: a pause comes back as a question, the answer resumes the run, and nothing a caller
sends can name the scope.
"""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage

from rag_wright.harness.door import ENTRIES, AgentDoor, NoSuchRun, NotWaiting
from rag_wright.harness.runs import RunOutcome
from tests.harness.fabric import FabricContext, FabricToolSurface, _fabric, _resources, _settings, scripted


def _context(collection: str = "resort") -> FabricContext:
    return FabricContext(account="acme-mills", season="ss26", collection=collection)


def _asks_then_answers() -> list[AIMessage]:
    return [AIMessage(content="", tool_calls=[{"name": "ask_the_user", "args": {"question": "Which season?"},
                                               "id": "q1", "type": "tool_call"}]),
            AIMessage(content="Using ss26.")]


def _door(entry: str, *messages: AIMessage) -> AgentDoor:
    return AgentDoor(definition=_fabric(), resources_for=lambda context: _resources(), settings=_settings(),
                     entry=entry, model=scripted(*messages))


# a worker never asks a person (it reports a need, AR-16), so only the tiers that hold a conversation pause
@pytest.mark.parametrize("entry", sorted(set(ENTRIES) - {"worker"}))
async def test_EITHER_ENTRY_TIER_PAUSES_ON_A_QUESTION_AND_THE_ANSWER_FINISHES_THE_RUN(entry: str) -> None:
    door = _door(entry, *_asks_then_answers())

    paused = await door.ask(_context(), "Find me a jersey.")

    assert paused.outcome == RunOutcome.WAITING_ON_A_PERSON
    assert paused.waiting_on.question == "Which season?"

    done = await door.answer(_context(), paused.run_id, "ss26")

    assert done.outcome == RunOutcome.COMPLETE and done.waiting_on is None
    assert done.state["messages"][-1].content == "Using ss26."
    assert door._carried == {}, "a run that no longer waits keeps no records in the door"


def test_AN_ENTRY_THAT_IS_NOT_A_TIER_IS_REFUSED_WHEN_THE_DOOR_IS_MADE() -> None:
    with pytest.raises(ValueError, match="chat_manager"):
        _door("workers")


async def test_ANOTHER_SCOPE_CANNOT_READ_OR_ANSWER_A_RUN() -> None:
    door = _door("chat_manager", *_asks_then_answers())
    paused = await door.ask(_context(), "Find me a jersey.")

    with pytest.raises(NoSuchRun):
        await door.read(_context("cruise"), paused.run_id)
    with pytest.raises(NoSuchRun):
        await door.answer(_context("cruise"), paused.run_id, "ss26")


async def test_A_RUN_THAT_ASKED_NOTHING_CANNOT_BE_ANSWERED() -> None:
    door = _door("chat_manager", AIMessage(content="Here are three jerseys."))
    done = await door.ask(_context(), "Find me a jersey.")

    assert done.outcome == RunOutcome.COMPLETE
    with pytest.raises(NotWaiting):
        await door.answer(_context(), done.run_id, "ss26")


# --- over MCP -------------------------------------------------------------------------------------------


def _server(door: AgentDoor, scopes: list):
    from rag_wright.harness.mcp import build_agent_mcp

    def scope_for(token):
        scopes.append(token)
        return _context()

    return build_agent_mcp(door, scope_for=scope_for)


async def test_AN_AGENT_OVER_MCP_ASKS_IS_ASKED_BACK_AND_ANSWERS() -> None:
    from fastmcp import Client

    scopes: list = []
    async with Client(_server(_door("orchestrator", *_asks_then_answers()), scopes)) as client:
        paused = (await client.call_tool("ask", {"message": "Find me a jersey."})).data
        assert paused["outcome"] == "waiting_on_a_person"
        assert paused["waiting_on"]["question"] == "Which season?" and paused["answer"] is None

        done = (await client.call_tool("answer", {"run_id": paused["run_id"], "answer": "ss26"})).data
        again = (await client.call_tool("status", {"run_id": paused["run_id"]})).data

    assert done["outcome"] == "complete" and done["answer"] == "Using ss26." and done["waiting_on"] is None
    assert again == done
    assert len(scopes) == 3, "the scope is resolved on every call, the resume included"


async def test_NO_TOOL_OF_THE_AGENT_SERVER_TAKES_A_SCOPE() -> None:
    """A model cannot name a tenant when no tool has a parameter to name it with (ADR-0099, ADR-0139)."""
    from fastmcp import Client

    async with Client(_server(_door("chat_manager"), [])) as client:
        arguments = {t.name: set(t.inputSchema.get("properties", {})) for t in await client.list_tools()}

    assert arguments == {"ask": {"message", "run_id", "wait"}, "answer": {"run_id", "answer", "wait"},
                         "status": {"run_id"}}


async def test_A_BLOCKED_WORKERS_NEED_REACHES_THE_CALLER_THROUGH_THE_ORCHESTRATOR_ENTRY() -> None:
    """**The case the door exists for**: no chat-manager, a worker that cannot finish without a person, and its need
    returned to the calling agent as the run's question; the answer reaches the orchestrator, which finishes."""
    import dataclasses

    from rag_wright.harness import WorkerReport

    def blocked_worker(context, resources, ledger=None):
        return {"name": "composition_worker", "description": "Finds compositions.", "system_prompt": "w",
                "tools": FabricToolSurface().build(context, resources),
                "response_format": WorkerReport,
                "model": scripted(AIMessage(content="", tool_calls=[{
                    "name": "WorkerReport", "id": "r1", "type": "tool_call",
                    "args": {"status": "blocked", "need": "Organic cotton only?"}}]))}

    door = AgentDoor(definition=dataclasses.replace(_fabric(), workers=(blocked_worker,)),
                     resources_for=lambda context: _resources(), settings=_settings(), entry="orchestrator",
                     model=scripted(
                         AIMessage(content="", tool_calls=[{"name": "task", "id": "t1", "type": "tool_call", "args": {
                             "description": "jersey", "subagent_type": "composition_worker"}}]),
                         AIMessage(content="Organic jerseys: two found.")))

    paused = await door.ask(_context(), "Find me a jersey.")

    assert paused.outcome == RunOutcome.WAITING_ON_A_PERSON
    assert paused.waiting_on.needs == ("Organic cotton only?",)

    done = await door.answer(_context(), paused.run_id, "yes")

    assert done.outcome == RunOutcome.COMPLETE
    assert "yes" in " ".join(str(m.content) for m in done.state["messages"]), "the answer never reached the tier"


# --- MCP-2: asked inline when the client can ------------------------------------------------------------


def _answers(reply, asked: list):
    async def handler(message, response_type, params, context):
        asked.append(message)
        return reply
    return handler


async def test_A_CLIENT_THAT_CAN_BE_ASKED_IS_ASKED_INLINE_AND_THE_ONE_CALL_FINISHES() -> None:
    from fastmcp import Client

    asked: list = []
    async with Client(_server(_door("orchestrator", *_asks_then_answers()), []),
                      elicitation_handler=_answers("ss26", asked)) as client:
        done = (await client.call_tool("ask", {"message": "Find me a jersey."})).data

    assert asked == ["Which season?"]
    assert done["outcome"] == "complete" and done["answer"] == "Using ss26."


async def test_A_DECLINED_QUESTION_LEAVES_THE_RUN_WAITING_FOR_A_LATER_ANSWER() -> None:
    from fastmcp import Client
    from fastmcp.client.elicitation import ElicitResult

    asked: list = []
    async with Client(_server(_door("chat_manager", *_asks_then_answers()), []),
                      elicitation_handler=_answers(ElicitResult(action="decline"), asked)) as client:
        paused = (await client.call_tool("ask", {"message": "Find me a jersey."})).data
        assert paused["outcome"] == "waiting_on_a_person" and asked == ["Which season?"]
        done = (await client.call_tool("answer", {"run_id": paused["run_id"], "answer": "ss26"})).data

    assert done["outcome"] == "complete"


async def test_A_SERVER_SET_NOT_TO_ASK_INLINE_RETURNS_THE_PAUSE_EVEN_TO_A_CLIENT_THAT_CAN_BE_ASKED() -> None:
    from fastmcp import Client

    from rag_wright.harness.mcp import build_agent_mcp

    asked: list = []
    server = build_agent_mcp(_door("chat_manager", *_asks_then_answers()), scope_for=lambda token: _context(),
                             ask_inline=False)
    async with Client(server, elicitation_handler=_answers("ss26", asked)) as client:
        paused = (await client.call_tool("ask", {"message": "Find me a jersey."})).data

    assert paused["outcome"] == "waiting_on_a_person" and asked == []
