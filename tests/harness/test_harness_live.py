"""PS-32 live: a chat run on the engine's harness tier, with an interrupt and a resume, on a real model.

The product is the conformance test's fabric product (a three-part scope, its own tools, prompts and retry set), so
the run proves the tier drives a product that is not the one it was separated from. The model comes from an engine
profile id; the checkpointer and the memory store are the caller's. A handful of cheap OpenRouter calls.
"""
from __future__ import annotations

import dataclasses
import re
import uuid
from types import SimpleNamespace

import pytest

from rag_wright.models.profiles import ModelRole, model_for
from pydantic import BaseModel

from rag_wright.api import measure_usage
from rag_wright.harness import RunOutcome, build_chat_agent, read_run, resume_run, start_run
from tests.harness.test_greenfield_conformance import _a_context, _fabric, _resources

pytestmark = pytest.mark.model

MODEL = model_for(ModelRole.GENERAL)  # the engine default (PS-99: deepseek-flash)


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


async def test_A_CHAT_ONLY_CHAT_MANAGER_DELEGATES_A_DATA_QUESTION_AND_ASKS_BACK_A_VAGUE_ONE():
    """CM-1 (ADR-0160) on a real model: the chat-manager holds no product tool, so a question the record answers is
    delegated and answered from the worker's tool (only `list_mills` knows mill-a and mill-b), and a request missing a
    detail is asked back rather than guessed."""
    from langchain_core.messages import AIMessage
    from langgraph.checkpoint.memory import InMemorySaver

    definition = dataclasses.replace(_fabric(), model_id_for=lambda settings: MODEL)
    context = _a_context()

    def built():
        return build_chat_agent(context, _resources(), SimpleNamespace(), definition=definition,
                                checkpointer=InMemorySaver())

    with measure_usage() as usage:
        listing_agent, vague_agent = built(), built()
        listing = await start_run(listing_agent, context, run_id=str(uuid.uuid4()),
                                  message="Which mills can we order from?")
        vague = await start_run(vague_agent, context, run_id=str(uuid.uuid4()), message="Match it for me.")

    handed = [call["name"] for m in listing.state["messages"] if isinstance(m, AIMessage) for call in m.tool_calls]
    answer = str(listing.state["messages"][-1].content)
    asked_back = await read_run(vague_agent, context, run_id=vague.run_id)
    print(f"\nCM-1 live: {handed} -> {answer[:100]!r}; 'Match it for me.' -> {asked_back.outcome}; "
          f"{usage.calls} calls, ${usage.cost_usd:.5f}")
    assert "task" in handed, f"the chat-manager did not delegate: {handed}"
    assert "mill-a" in answer and "mill-b" in answer, answer
    assert asked_back.outcome == RunOutcome.WAITING_ON_A_PERSON, asked_back.outcome


@pytest.mark.parametrize("mode", ["codeact", "ptc"])
async def test_A_WORKER_ACTING_BY_CODE_ANSWERS_FROM_CALLS_ITS_PROGRAM_MADE(mode):
    """AG-C1 (ADR-0161) on a real model, and the measurement behind its profile's `code_modes`. A `codeact` worker has
    only `eval`, so the mills reach the answer only through a program that called `list_mills`; a `ptc` worker may
    call it either way, and the call is on the run's record whichever it chose."""
    from langgraph.checkpoint.memory import InMemorySaver

    from rag_wright.harness import CodeActing, WhatTheRunCalled, agent_chat_model, worker_spec
    from tests.harness.fabric import FabricFindings, FabricToolSurface

    def coder(context, resources, ledger=None):
        return worker_spec("composition_worker", "Lists the mills this account orders from, and finds fabric "
                           "compositions matching a requirement set.", "You list mills and match compositions. "
                           "Report what you found.", FabricToolSurface().build(context, resources), FabricFindings,
                           ledger=ledger, definition=_fabric(), code=CodeActing(mode=mode))

    definition = dataclasses.replace(_fabric(), workers=(coder,), model_id_for=lambda settings: MODEL)
    context, seen = _a_context(), WhatTheRunCalled()
    agent = build_chat_agent(context, _resources(), SimpleNamespace(), definition=definition,
                             checkpointer=InMemorySaver(), seen=seen,
                             model=agent_chat_model(SimpleNamespace(), MODEL))  # passed in: no profile gates it
    with measure_usage() as usage:
        run = await start_run(agent, context, run_id=str(uuid.uuid4()), message="Which mills can we order from?")

    called = [c.tool for r in seen.tiers.get("composition_worker", {}).values() for c in r.calls]
    answer = str(run.state["messages"][-1].content)
    print(f"\nAG-C1 live ({mode}): worker called {called}; answer {answer[:100]!r}; {usage.calls} calls, ${usage.cost_usd:.5f}")
    assert "list_mills" in called and (mode == "ptc" or "eval" in called), called
    # written as the model chooses ("mill-a", "Mill A"): only `list_mills` knows them
    assert re.search(r"mill[- ]?a\b", answer, re.I) and re.search(r"mill[- ]?b\b", answer, re.I), answer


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


@pytest.mark.store
async def test_OPERATIONS_OVER_MCP_REACH_EACH_CALLERS_OWN_WORKSPACE_BESIDE_A_LIVE_AGENT():
    """MCP-4 live: over HTTP with bearer tokens, a product operation served as a typed MCP tool counts the entities in
    the caller's own workspace (one ArcadeDB database per account), mounted beside the agent, which answers on a real
    model."""
    import os
    from contextlib import ExitStack

    from fastmcp import Client
    from fastmcp.server.auth.providers.jwt import StaticTokenVerifier
    from fastmcp.utilities.tests import run_server_async
    from langchain_core.tools import tool

    from rag_wright.api import EngineConfig, KgNode, StoreConfig, kg_count, kg_write, temporary_workspace
    from rag_wright.harness import AgentDoor, build_agent_mcp, build_operations_mcp
    from tests.harness.fabric import FabricContext

    config = EngineConfig(store=StoreConfig(
        host=os.environ["ARCADEDB_HOST"], port=os.environ["ARCADEDB_PORT"], user=os.environ["ARCADEDB_USER"],
        password=os.environ["ARCADEDB_PASSWORD"], protocol=os.getenv("ARCADEDB_PROTOCOL", "http")))

    def count_entities(context, workspaces):
        @tool
        def count_entities() -> dict:
            """How many entities the caller's workspace holds."""
            return {"entities": kg_count(workspaces[context.account], "Entity")}
        return count_entities

    class Surface:
        def build(self, context, resources, *, only=None):
            return [count_entities(context, resources)] if only is None or "kg.count_entities" in only else []

        @property
        def exposed_names(self):
            return {"kg.count_entities"}

    with ExitStack() as stack:
        workspaces = {account: stack.enter_context(temporary_workspace(config, prefix="ragwright_mcp4"))
                      for account in ("acme", "bolt")}
        kg_write(workspaces["acme"], [KgNode("Entity", "entity_id", {"entity_id": f"e{i}", "name": "x"})
                                      for i in range(3)])
        kg_write(workspaces["bolt"], [KgNode("Entity", "entity_id", {"entity_id": "e1", "name": "y"})])

        auth = StaticTokenVerifier(tokens={"a": {"client_id": "acme", "scopes": []},
                                           "b": {"client_id": "bolt", "scopes": []}})

        def scope_for(token):
            return FabricContext(account=token.client_id, season="ss26", collection="resort")

        door = AgentDoor(definition=dataclasses.replace(_fabric(), model_id_for=lambda settings: MODEL),
                         resources_for=lambda context: _resources(), settings=SimpleNamespace())
        server = build_agent_mcp(door, scope_for=scope_for, auth=auth)
        server.mount(build_operations_mcp(Surface(), only={"kg.count_entities"}, scope_for=scope_for,
                                          resources_for=lambda context: workspaces, auth=auth), namespace="kg")
        async with run_server_async(server) as url:
            async with Client(url, auth="a") as a, Client(url, auth="b") as b:
                mine = (await a.call_tool("kg_count_entities", {})).structured_content
                theirs = (await b.call_tool("kg_count_entities", {})).structured_content
                asked = (await a.call_tool("ask", {"message": "Say hello in five words. Do not call any tool."})).data
    assert (mine, theirs) == ({"entities": 3}, {"entities": 1}), (mine, theirs)
    assert asked["outcome"] == "complete", asked
    print(f"\nlive operations over MCP: acme {mine}, bolt {theirs}; agent: {asked['answer']!r}")


class SwatchBrief(BaseModel):
    request: str


class SwatchesFound(BaseModel):
    swatches: list[str]


class SeasonConfirmed(BaseModel):
    season: str


def live_swatch_finder(resources):
    """AG-2 live: a `worker`-entry agent capability's factory."""
    from rag_wright.harness import AgentCapability, AgentDoor

    door = AgentDoor(definition=dataclasses.replace(_fabric(), model_id_for=lambda settings: MODEL),
                     resources_for=lambda context: _resources(), settings=SimpleNamespace(), entry="worker",
                     worker="composition_worker")
    return AgentCapability(door, _a_context(), output=SwatchesFound, message_for=lambda brief: brief.request)


_PLANNER_DOOR: dict = {}


def live_season_planner(resources):
    """AG-2 live: an `orchestrator`-entry agent capability that pauses; one door, so its resume finds the run."""
    from rag_wright.harness import AgentCapability, AgentDoor

    door = _PLANNER_DOOR.setdefault("door", AgentDoor(
        definition=dataclasses.replace(_fabric(), model_id_for=lambda settings: MODEL),
        resources_for=lambda context: _resources(), settings=SimpleNamespace(), entry="orchestrator"))
    return AgentCapability(door, _a_context(), output=SeasonConfirmed, message_for=lambda brief: brief.request)


async def test_AN_AGENT_CAPABILITY_IS_INVOKED_BY_NAME_AND_PAUSES_AND_RESUMES(monkeypatch):
    """AG-2 live (ADR-0161): two agent capabilities invoked by name through `rag_wright.api.ainvoke_agent`. A worker
    entry returns its report as the typed output; an orchestrator entry pauses on a question, is resumed with the
    answer, and its last answer is put into the output contract by one structured call."""
    from rag_wright.api import CapabilityManifest, ainvoke_agent, register_canonical_slugs, register_capability
    from rag_wright.capabilities import manifests, registry
    from rag_wright.pack_sdk import AgentBoundary

    monkeypatch.setattr(manifests, "MANIFEST_SPECS", {})
    monkeypatch.setattr(registry, "_canonical_slugs", set(registry.ENGINE_CAPABILITY_SLUGS))
    here = "tests.harness.test_harness_live"
    for slug, factory, output, boundary in (
            ("swatch_finder", "live_swatch_finder", "SwatchesFound",
             {"entry": "worker", "worker": "composition_worker", "degrade": {"swatches": []}}),
            ("season_planner", "live_season_planner", "SeasonConfirmed", {"may_pause": True})):
        register_canonical_slugs([slug])
        register_capability(CapabilityManifest(
            slug=slug, kind="agent", display_name=slug, description="A fabric agent.",
            representative_queries=("find swatches for a brief", "plan a season's swatches"),
            impl_ref=f"{here}:{factory}",
            agent=AgentBoundary(input_contract=f"{here}:SwatchBrief", output_contract=f"{here}:{output}", **boundary)))

    with measure_usage() as usage:
        found = await ainvoke_agent("swatch_finder", {"request": "Which compositions match a cotton poplin brief?"},
                                    resources=None)
        asked = await ainvoke_agent("season_planner", {"request": (
            "Before doing anything else, call ask_the_user to ask me which season I mean. Do not call any other tool "
            "and do not answer yet.")}, resources=None)
        done = await ainvoke_agent("season_planner", {}, resources=None, run_id=asked.run_id, answer=(
            "Spring/summer 2026. Reply with one short sentence confirming the season."))

    print(f"\nlive agent capabilities: finder {found.status} {found.output}; planner asked {asked.question!r}, then "
          f"{done.status} {done.output}; {usage.calls} calls, ${usage.cost_usd:.5f}")
    assert found.status == "done" and isinstance(found.output, SwatchesFound), found
    assert asked.status == "suspended" and asked.question, asked
    assert done.status == "done" and re.search(r"2026|SS26|spring", done.output.season, re.I), done


_INNER_DOOR: dict = {}


def live_inner_finder(resources):
    """AG-3 live: the inner agent, a whole harness (its own orchestrator and workers), one door per process."""
    from rag_wright.harness import AgentCapability, AgentDoor

    door = _INNER_DOOR.setdefault("door", AgentDoor(
        definition=dataclasses.replace(_fabric(), model_id_for=lambda settings: MODEL),
        resources_for=lambda context: _resources(), settings=SimpleNamespace(), entry="orchestrator"))
    return AgentCapability(door, _a_context(), output=SwatchesFound, message_for=lambda brief: brief.request)


class _NoOperations:
    def build(self, context, resources, *, only=None):
        return []

    @property
    def exposed_names(self):
        return set()


async def test_TWO_LEVELS_OF_HARNESS_THE_INNER_ONE_INVOKED_BY_NAME_FROM_A_WORKER(monkeypatch):
    """AG-3 live (ADR-0161): an outer harness whose worker invokes, by name, an inner agent capability that is itself
    a whole harness. The inner run is under the outer scope and thread, within the worker's share, and its spend is
    the worker's."""
    from rag_wright.api import CapabilityManifest, register_canonical_slugs, register_capability
    from rag_wright.capabilities import manifests, registry
    from rag_wright.harness import AgentDoor, WhatTheRunSpent, agent_tool, worker_spec
    from rag_wright.pack_sdk import AgentBoundary
    from tests.harness.fabric import FabricFindings

    monkeypatch.setattr(manifests, "MANIFEST_SPECS", {})
    monkeypatch.setattr(registry, "_canonical_slugs", set(registry.ENGINE_CAPABILITY_SLUGS))
    here = "tests.harness.test_harness_live"
    register_canonical_slugs(["swatch_finder"])
    register_capability(CapabilityManifest(
        slug="swatch_finder", kind="agent", display_name="Swatch finder",
        description="Finds the fabric compositions that match a brief, with its own planner and workers.",
        representative_queries=("find compositions for a brief", "which swatches match a brief"),
        impl_ref=f"{here}:live_inner_finder",
        agent=AgentBoundary(input_contract=f"{here}:SwatchBrief", output_contract=f"{here}:SwatchesFound",
                            degrade={"swatches": []})))

    def season_planner(context, resources, ledger=None):
        return worker_spec("season_planner", "Plans a season's fabrics by asking the swatch finder.",
                           "You plan a season's fabrics. Use swatch_finder to find the matching compositions, then report "
                           "their ids in `swatches`.",
                           [agent_tool("swatch_finder", resources)], FabricFindings, ledger=ledger,
                           definition=_fabric())

    spent = WhatTheRunSpent()
    outer = AgentDoor(definition=dataclasses.replace(_fabric(), surface=_NoOperations(), workers=(season_planner,),
                                                     routing=None, model_id_for=lambda settings: MODEL),
                      resources_for=lambda context: _resources(), settings=SimpleNamespace(), entry="worker",
                      worker="season_planner")
    original = outer._agent

    def keeping(context, run_id, budget=None):
        agent = original(context, run_id, budget)
        spent.runs.update(outer._carried[next(iter(outer._carried))]["spent"].runs)
        return agent

    monkeypatch.setattr(outer, "_agent", keeping)
    from rag_wright.harness import AgentCapability

    inner_calls, real_ask = [], AgentCapability.ask

    async def counted(self, inputs, **kwargs):
        turn = await real_ask(self, inputs, **kwargs)
        inner_calls.append((getattr(inputs, "request", inputs), turn.outcome, turn.spent, turn.output))
        print(f"[nesting] inner call {len(inner_calls)}: {inner_calls[-1]}", flush=True)
        return turn

    monkeypatch.setattr(AgentCapability, "ask", counted)
    with measure_usage() as usage:
        result = await outer.ask(_a_context(), "Which compositions match a cotton poplin brief for SS26?")
    called = [(c["name"], c["args"]) for m in result.state["messages"] for c in getattr(m, "tool_calls", None) or []]
    print(f"[nesting] outer worker's tool calls: {called}", flush=True)

    report = result.state.get("structured_response")
    planner = next(iter(spent.runs.values())).tiers["season_planner"]
    print(f"\nlive nesting: outer report {report}; season_planner counted {planner.model_calls} model calls "
          f"(its own and the inner harness's); {usage.calls} calls in all, ${usage.cost_usd:.5f}")
    assert report is not None and report.swatches, result.state.keys()
    assert planner.model_calls > 3, "the inner harness's calls are counted as the worker's"


async def test_AN_AGENT_CAPABILITY_SERVED_OVER_MCP_PAUSES_AND_FINISHES_ON_A_REAL_MODEL(monkeypatch):
    """AG-4 live (ADR-0161): the season planner served from its manifest over MCP -- its typed tool, then status and
    answer -- and its card published with its contracts as JSON Schema."""
    import json
    import tempfile
    from pathlib import Path

    from fastmcp import Client

    from rag_wright.api import (CapabilityManifest, build_capability_mcp, publish, register_canonical_slugs,
                                register_capability)
    from rag_wright.capabilities import manifests, registry
    from rag_wright.pack_sdk import AgentBoundary

    monkeypatch.setattr(manifests, "MANIFEST_SPECS", {})
    monkeypatch.setattr(registry, "_canonical_slugs", set(registry.ENGINE_CAPABILITY_SLUGS))
    _PLANNER_DOOR.clear()
    here = "tests.harness.test_harness_live"
    register_canonical_slugs(["season_planner"])
    register_capability(CapabilityManifest(
        slug="season_planner", kind="agent", display_name="Season planner", description="Plans a season's fabrics.",
        representative_queries=("plan a season's fabrics", "which season do I mean"),
        impl_ref=f"{here}:live_season_planner",
        agent=AgentBoundary(input_contract=f"{here}:SwatchBrief", output_contract=f"{here}:SeasonConfirmed",
                            may_pause=True)))
    card = json.loads(publish("season_planner", root=Path(tempfile.mkdtemp())).read_text())

    with measure_usage() as usage:
        async with Client(build_capability_mcp("season_planner", resources=None)) as client:
            asked = (await client.call_tool("season_planner", {"inputs": {"request": (
                "Before doing anything else, call ask_the_user to ask me which season I mean. Do not call any other "
                "tool and do not answer yet.")}})).data
            waiting = (await client.call_tool("season_planner_status", {"run_id": asked["run_id"]})).data
            done = (await client.call_tool("season_planner_answer", {"run_id": asked["run_id"], "answer": (
                "Spring/summer 2026. Reply with one short sentence confirming the season.")})).data

    print(f"\nlive agent over MCP: card {card['envelope']['type']} with {sorted(card['agent']['outputSchema']['properties'])};"
          f" asked {asked['question']!r}; status {waiting['status']}; then {done['status']} {done['output']}; "
          f"{usage.calls} calls, ${usage.cost_usd:.5f}")
    assert card["agent"]["inputSchema"]["properties"]["request"]["type"] == "string"
    assert asked["status"] == "suspended" and waiting["status"] == "suspended", (asked, waiting)
    assert done["status"] == "done" and re.search(r"2026|SS26|spring", done["output"]["season"], re.I), done


async def test_A_WORKER_ENTRY_THAT_REPORTS_IS_COMPLETE_AND_ITS_REPORT_READS_BACK_STRICTLY():
    """PS-108 live: a real model drives a worker entry to its report; the run reads `complete`, and the report comes
    back as the product's own type from a saver in LangGraph's strict checkpoint mode."""
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    from rag_wright.harness import AgentDoor

    definition = dataclasses.replace(_fabric(), model_id_for=lambda settings: MODEL)
    strict = InMemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=None))
    door = AgentDoor(definition=definition, resources_for=lambda context: _resources(), settings=SimpleNamespace(),
                     entry="worker", worker="composition_worker", checkpointer=strict)

    with measure_usage() as usage:
        done = await door.ask(_a_context(), "Which mills can this account order from?")

    report = done.state.get("structured_response")
    print(f"\nworker entry live: {usage.calls} calls, ${usage.cost_usd:.5f}, {done.outcome}, "
          f"{type(report).__name__}: {report!r:.200}")
    assert done.outcome == RunOutcome.COMPLETE, done.outcome
    assert type(report).__name__ == "FabricFindings" and report.status in ("done", "blocked")
