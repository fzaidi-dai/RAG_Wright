"""PS-32 live: a chat run on the engine's harness tier, with an interrupt and a resume, on a real model.

The product is the conformance test's fabric product (a three-part scope, its own tools, prompts and retry set), so
the run proves the tier drives a product that is not the one it was separated from. The model comes from an engine
profile id; the checkpointer and the memory store are the caller's. A handful of cheap OpenRouter calls.
"""
from __future__ import annotations

import dataclasses
import uuid
from types import SimpleNamespace

import pytest

from rag_wright.api import measure_usage
from rag_wright.harness import RunOutcome, build_chat_agent, read_run, resume_run, start_run
from tests.harness.test_greenfield_conformance import _a_context, _fabric, _resources

pytestmark = pytest.mark.model

MODEL = "qwen3.8-27b-modal-or"


async def test_a_chat_run_waits_on_a_person_and_resumes_to_an_answer():
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.store.memory import InMemoryStore

    definition = dataclasses.replace(_fabric(), model_id_for=lambda settings: MODEL)
    context = _a_context()
    agent = build_chat_agent(context, _resources(), SimpleNamespace(), definition=definition,
                             checkpointer=InMemorySaver(), store=InMemoryStore())

    with measure_usage() as usage:
        first = await start_run(
            agent, context, run_id=str(uuid.uuid4()),
            message=("Before doing anything else, call ask_the_user to ask me which season I mean. "
                     "Do not call any other tool and do not answer yet."))
        # The outcome is read back from the checkpoint, the way a product's view reads a run it did not start.
        waiting = await read_run(agent, context, run_id=first.run_id)
        assert waiting.outcome == RunOutcome.WAITING_ON_A_PERSON, waiting.outcome

        second = await resume_run(agent, context, run_id=first.run_id,
                                  answer="Spring/summer 2026. Reply with one short sentence confirming it.")
    done = await read_run(agent, context, run_id=first.run_id)
    assert done.outcome == RunOutcome.COMPLETE, done.outcome
    assert second.run_id == first.run_id
    assert usage.calls >= 2  # every turn went through the engine's metered model
    print(f"\nlive harness run: {usage.calls} calls, ${usage.cost_usd:.5f}")


async def test_OPENROUTER_reports_a_REAL_cost_and_the_recorder_finds_it():
    """**The one assertion no fake can make** (ported from RuleWright under PS-48g). LangChain drops OpenRouter's
    cost on the streaming path, so the recorder reads it back itself -- but only if `usage: {include: true}` reached
    the provider and the field is where `real_cost_of` looks. If this fails, agent runs silently price from
    Langfuse's table instead. One call, one word."""
    from rag_wright.harness.models import GenerationRecorder, agent_chat_model
    from rag_wright.api import profile_for

    if profile_for(MODEL).backend != "openrouter":
        pytest.skip("not OpenRouter: a per-second-billed deployment reports no per-call cost, by design")

    recorder = GenerationRecorder(SimpleNamespace(), MODEL)
    answer = await agent_chat_model(SimpleNamespace(), MODEL).ainvoke(
        "Reply with the single word: ready.", config={"callbacks": [recorder]})

    assert answer.content, "the model returned nothing, so there is no call to price"
    assert recorder.costs and recorder.costs[0] > 0.0, (
        "OpenRouter reported no per-call cost: `usage: {include: true}` is not reaching the provider, or the "
        "field moved"
    )
    print(f"\nlive cost read back: ${recorder.costs[0]:.6f}")


@pytest.mark.parametrize("entry", ["orchestrator", "chat_manager"])
async def test_AN_AGENT_OVER_MCP_IS_ASKED_BACK_AND_ANSWERS_ON_A_REAL_MODEL(entry):
    """MCP-1 live: the agent served over MCP, opened at either tier by configuration, pauses on a question and
    finishes on the caller's answer."""
    from fastmcp import Client

    from rag_wright.harness import AgentDoor, build_agent_mcp

    door = AgentDoor(definition=dataclasses.replace(_fabric(), model_id_for=lambda settings: MODEL),
                     resources_for=lambda context: _resources(), settings=SimpleNamespace(), entry=entry)
    server = build_agent_mcp(door, scope_for=lambda token: _a_context())

    with measure_usage() as usage:
        async with Client(server) as client:
            paused = (await client.call_tool("ask", {"message": (
                "Before doing anything else, call ask_the_user to ask me which season I mean. "
                "Do not call any other tool and do not answer yet.")})).data
            assert paused["outcome"] == "waiting_on_a_person", paused
            done = (await client.call_tool("answer", {"run_id": paused["run_id"], "answer": (
                "Spring/summer 2026. Reply with one short sentence confirming it.")})).data
    assert done["outcome"] == "complete" and done["answer"], done
    print(f"\nlive MCP door ({entry}): asked {paused['waiting_on']['question']!r}; answered {done['answer']!r}; "
          f"{usage.calls} calls, ${usage.cost_usd:.5f}")


async def test_A_CLIENT_THAT_CAN_BE_ASKED_IS_ASKED_INLINE_ON_A_REAL_MODEL():
    """MCP-2 live: the orchestrator's question goes to the client inside the one `ask` call, and the call finishes."""
    from fastmcp import Client

    from rag_wright.harness import AgentDoor, build_agent_mcp

    door = AgentDoor(definition=dataclasses.replace(_fabric(), model_id_for=lambda settings: MODEL),
                     resources_for=lambda context: _resources(), settings=SimpleNamespace(), entry="orchestrator")
    asked = []

    async def person(message, response_type, params, context):
        asked.append(message)
        return "Spring/summer 2026. Reply with one short sentence confirming it."

    with measure_usage() as usage:
        async with Client(build_agent_mcp(door, scope_for=lambda token: _a_context()),
                          elicitation_handler=person) as client:
            done = (await client.call_tool("ask", {"message": (
                "Before doing anything else, call ask_the_user to ask me which season I mean. "
                "Do not call any other tool and do not answer yet.")})).data
    assert asked and done["outcome"] == "complete" and done["answer"], (asked, done)
    print(f"\nlive inline ask: asked {asked}; answered {done['answer']!r}; {usage.calls} calls, ${usage.cost_usd:.5f}")


@pytest.mark.valkey
async def test_LONG_RUNS_OVER_MCP_ON_A_REAL_MODEL_WITH_VALKEY(monkeypatch):
    """MCP-3 live: on a real model, with the task queue and the run registry on Valkey, a waiting call is sent
    progress, a task-protocol call finishes as a task, and a call that does not wait is followed to its answer."""
    import asyncio
    import os

    import fastmcp
    from fastmcp import Client

    from rag_wright.harness import AgentDoor, ValkeyRuns, build_agent_mcp

    url = os.environ.get("RAG_TEST_VALKEY_URL", "redis://127.0.0.1:6380/0")
    monkeypatch.setattr(fastmcp.settings.docket, "url", url)
    monkeypatch.setattr(fastmcp.settings.docket, "name", f"rag-wright-live-{uuid.uuid4().hex}")
    door = AgentDoor(definition=dataclasses.replace(_fabric(), model_id_for=lambda settings: MODEL),
                     resources_for=lambda context: _resources(), settings=SimpleNamespace(), entry="orchestrator",
                     runs=ValkeyRuns(url, prefix=f"live-{uuid.uuid4().hex}"))
    question = "Say in one short sentence what you can help with. Do not call any tool."
    progress = []

    async def on_progress(value, total, message):
        progress.append(message)

    with measure_usage() as usage:
        async with Client(build_agent_mcp(door, scope_for=lambda token: _a_context())) as client:
            waited = (await client.call_tool("ask", {"message": question}, progress_handler=on_progress)).data
            task = await client.call_tool("ask", {"message": question}, task=True)
            tasked = (await task.result()).data
            started = (await client.call_tool("ask", {"message": question, "wait": False})).data
            for _ in range(240):
                followed = (await client.call_tool("status", {"run_id": started["run_id"]})).data
                if followed["outcome"] != "running":
                    break
                await asyncio.sleep(0.5)
    assert waited["outcome"] == "complete" and progress, (waited, progress)
    assert tasked["outcome"] == "complete", tasked
    assert started["outcome"] == "running" and followed["outcome"] == "complete", (started, followed)
    print(f"\nlive long runs: {len(progress)} progress notes; task: {tasked['answer']!r}; background: "
          f"{followed['answer']!r}; {usage.calls} calls, ${usage.cost_usd:.5f}")
