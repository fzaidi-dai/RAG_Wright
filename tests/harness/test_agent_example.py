"""`examples/agent_quickstart.py` is a working product, not a sketch: run here with a scripted model (AG-5).

The worker's program really runs in QuickJS over all 1,941 plates, so its count is the data's; the orchestrator's
answer is put into the output contract by a stubbed `answer_as` (the live eval runs the real one).
"""

from __future__ import annotations

import asyncio
import dataclasses
from types import SimpleNamespace

import pytest
from fastmcp import Client
from langchain_core.messages import AIMessage

import examples.agent_quickstart as desk
import rag_wright.api as api
from rag_wright.capabilities import manifests as m
from rag_wright.capabilities import registry as r
from rag_wright.harness import AgentDoor
from tests.harness.precedents import recording

BUMPS = sum(1 for plate in desk.plates() if plate["fault"] == "Bumps")


def _call(name: str, args: dict, ident: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": ident, "type": "tool_call"}])


@pytest.fixture(autouse=True)
def registered(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(m, "MANIFEST_SPECS", {})
    monkeypatch.setattr(r, "_canonical_slugs", set(r.ENGINE_CAPABILITY_SLUGS))
    desk.register()
    desk.DOORS.clear()
    monkeypatch.setattr(api, "answer_as", lambda contract, text, *, model_id: {"answer": text, "value": float(BUMPS)})


def _scripted(*script: AIMessage) -> None:
    model, _offered = recording(*script)
    desk.DOORS["desk"] = AgentDoor(definition=desk.DEFINITION, resources_for=lambda context: None,
                                   settings=SimpleNamespace(agent_model="scripted"), entry="orchestrator", model=model)


def _computes_bumps() -> list[AIMessage]:
    program = "const rows = await tools.readPlates({}); rows.filter(p => p.fault === 'Bumps').length"
    return [_call("task", {"description": "Count plates with Bumps.", "subagent_type": "inspection_worker"}, "o1"),
            _call("eval", {"code": program}, "w1"),
            _call("PlateFindings", {"status": "done", "answer": f"{BUMPS} plates have Bumps.", "value": BUMPS}, "w2"),
            AIMessage(content=f"{BUMPS} plates have the Bumps fault.")]


def test_THE_WORKERS_PROGRAM_COMPUTES_OVER_EVERY_PLATE_AND_RETURNS_ONLY_THE_RESULT() -> None:
    program = "const rows = await tools.readPlates({}); rows.filter(p => p.fault === 'Bumps').length"
    model, _offered = recording(_call("eval", {"code": program}, "w1"),
                                _call("PlateFindings", {"status": "done", "answer": "402 plates.", "value": 402}, "w2"))
    door = AgentDoor(definition=desk.DEFINITION, resources_for=lambda context: None, entry="worker",
                     worker="inspection_worker", settings=SimpleNamespace(agent_model="scripted"), model=model)
    run = asyncio.run(door.ask(desk.inspection_desk(None).context, "How many plates have the Bumps fault?"))

    (shown,) = [str(msg.content) for msg in run.state["messages"] if getattr(msg, "name", "") == "eval"]
    assert "402" in shown and len(shown) < 200, f"the program returned the count, not the rows: {shown[:200]}"
    assert BUMPS == 402


def test_THE_DESK_IS_INVOKED_BY_NAME_WITH_TYPED_INPUT_AND_OUTPUT() -> None:
    _scripted(*_computes_bumps())
    result = asyncio.run(api.ainvoke_agent(desk.SLUG, {"question": "How many plates have the Bumps fault?"},
                                           resources=None))

    assert result.status == "done" and result.output.value == BUMPS, result


def test_AN_OPEN_QUESTION_IS_ASKED_BACK_AND_ANSWERED() -> None:
    _scripted(_call("ask_the_user", {"question": "Worst by count or by area?"}, "o0"), *_computes_bumps())
    asked = asyncio.run(api.ainvoke_agent(desk.SLUG, {"question": "Which fault is worst?"}, resources=None))
    assert asked.status == "suspended" and "count" in asked.question, asked

    done = asyncio.run(api.ainvoke_agent(desk.SLUG, {}, resources=None, run_id=asked.run_id, answer="by count"))
    assert done.status == "done" and done.output.value == BUMPS, done


def test_THE_DESK_IS_SERVED_OVER_MCP() -> None:
    async def tools() -> set[str]:
        async with Client(desk.serve()) as client:
            return {tool.name for tool in await client.list_tools()}

    assert asyncio.run(tools()) == {desk.SLUG, f"{desk.SLUG}_answer", f"{desk.SLUG}_status"}


def test_A_PROGRAMS_REPEATED_CALL_GETS_THE_VALUE_NOT_A_SERVED_REMINDER(monkeypatch: pytest.MonkeyPatch) -> None:
    """Found live (AG-5): each program reads the plates afresh, and a repeat of a `repeatable` tool was served from the
    run's record as a reminder sentence with the rows as text -- the program parsed it and counted 120 plates. A call
    made from code always runs; it is still on the record."""
    monkeypatch.setattr(desk, "DEFINITION", dataclasses.replace(desk.DEFINITION, repeatable=frozenset({"read_plates"})))
    program = "const rows = await tools.readPlates({}); Array.isArray(rows) ? rows.length : 'not rows'"
    model, _offered = recording(_call("eval", {"code": program}, "w1"), _call("eval", {"code": program}, "w2"),
                                _call("PlateFindings", {"status": "done", "answer": "1941.", "value": 1941}, "w3"))
    door = AgentDoor(definition=desk.DEFINITION, resources_for=lambda context: None, entry="worker",
                     worker="inspection_worker", settings=SimpleNamespace(agent_model="scripted"), model=model)
    run = asyncio.run(door.ask(desk.inspection_desk(None).context, "How many plates?"))

    shown = [str(msg.content) for msg in run.state["messages"] if getattr(msg, "name", "") == "eval"]
    assert len(shown) == 2 and all("1941" in reply for reply in shown), shown
