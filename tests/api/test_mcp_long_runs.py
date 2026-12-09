"""CR-7 (ADR-0162): typed inputs and long runs on the direct capability server.

A `subgraph`/`model` capability whose manifest names an input contract gets a typed tool: the contract's JSON Schema,
and inputs that do not fit refused before anything runs. An agent capability's run outlasts the call as on the
harness's server: MCP progress per run event, its tools served as MCP tasks, and `wait: false`, which returns
`running` at once and is followed with `<slug>_status`; on a paywalled server such a run is held for before it
leaves (refused at once when the caller cannot pay) and charged once, when it ends.
"""

from __future__ import annotations

import asyncio

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from pydantic import BaseModel

from rag_wright.api import InMemoryLedger, Paywall, build_capability_mcp
from rag_wright.capabilities import manifests as m
from rag_wright.pack_sdk import Pricing
from tests.harness.test_harness_agent_capability import SCRIPT, _call, _register, catalog  # noqa: F401

SEEN: list = []
TOP_UP = "https://portal.example.com/credits"


class TagRequest(BaseModel):
    text: str
    limit: int = 3


def _tagger(resources, inputs):
    SEEN.append(inputs)
    return [{"tag": inputs["text"][: inputs["limit"]]}]


def _typed_tagger() -> None:
    SEEN.clear()
    m.register_capability(m.CapabilityManifest(
        slug="typed_tagger", kind="model", display_name="Typed tagger", description="A typed test model.",
        representative_queries=("tag a text", "run a typed model"), impl_ref="tests.api.test_mcp_long_runs:_tagger",
        input_contract="tests.api.test_mcp_long_runs:TagRequest"))


async def test_A_CAPABILITY_WITH_AN_INPUT_CONTRACT_GETS_A_TYPED_TOOL() -> None:
    _typed_tagger()
    async with Client(build_capability_mcp("typed_tagger", resources="ws")) as client:
        (tool,) = await client.list_tools()
        schema = tool.inputSchema
        done = (await client.call_tool("typed_tagger", {"inputs": {"text": "poplin"}})).data
        with pytest.raises(ToolError):
            await client.call_tool("typed_tagger", {"inputs": {"limit": "many"}})

    inputs = schema["properties"]["inputs"]
    contract = schema.get("$defs", {}).get("TagRequest") or inputs
    assert set(contract["properties"]) == {"text", "limit"} and contract["required"] == ["text"]
    assert done == {"result": [{"tag": "pop"}]} and SEEN == [{"text": "poplin", "limit": 3}], "nothing else ran"


def test_ONLY_A_SUBGRAPH_OR_A_MODEL_NAMES_AN_INPUT_CONTRACT() -> None:
    with pytest.raises(ValueError, match="input_contract"):
        m.CapabilityManifest(slug="a_method", kind="agent_skill", display_name="A method", description="A method.",
                             representative_queries=("do a thing", "do another"),
                             input_contract="tests.api.test_mcp_long_runs:TagRequest")


async def _until(check) -> None:
    for _ in range(200):
        if await check():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("the run did not end")


async def test_WAIT_FALSE_RETURNS_RUNNING_AND_THE_RUN_IS_FOLLOWED_TO_ITS_END() -> None:
    _register("swatch_planner", "orchestrator_agent", entry="orchestrator")
    SCRIPT[:] = [_call("match_compositions", {"requirements": "poplin"}, "o1"), _call_free("Poplin-a fits.")]
    async with Client(build_capability_mcp("swatch_planner", resources=None)) as client:
        started = (await client.call_tool("swatch_planner", {"inputs": {"requirements": "poplin"}, "wait": False})).data
        assert started["status"] == "running" and started["run_id"]
        last: dict = {}

        async def ended() -> bool:
            last.update((await client.call_tool("swatch_planner_status", {"run_id": started["run_id"]})).data)
            return last["status"] != "running"

        await _until(ended)
    assert last["status"] == "done" and last["output"] == {"swatches": ["Poplin-a fits."]}


def _call_free(text: str):
    from langchain_core.messages import AIMessage

    return AIMessage(content=text)


async def test_A_LONG_RUN_REPORTS_PROGRESS_AND_RUNS_AS_AN_MCP_TASK() -> None:
    _register("swatch_planner", "orchestrator_agent", entry="orchestrator")
    SCRIPT[:] = [_call_free("Poplin-a fits."), _call_free("Poplin-b fits.")]
    progress: list = []

    async def on_progress(value, total, message):
        progress.append(message)

    async with Client(build_capability_mcp("swatch_planner", resources=None)) as client:
        waited = (await client.call_tool("swatch_planner", {"inputs": {"requirements": "poplin"}},
                                         progress_handler=on_progress)).data
        task = await client.call_tool("swatch_planner", {"inputs": {"requirements": "jersey"}}, task=True)
        tasked = (await task.result()).data

    assert waited["status"] == "done" and progress, "each run event is reported as progress"
    assert tasked["status"] == "done" and tasked["output"] == {"swatches": ["Poplin-b fits."]}


def _paid_server(ledger):
    from tests.harness.fabric import FabricContext

    return build_capability_mcp(
        "swatch_planner", resources_for=lambda tenant: None,
        scope_for=lambda token: FabricContext(account="acme-mills", season="ss26", collection="resort"),
        paywall=Paywall(ledger=ledger, credits_per_usd=1000, top_up_url=TOP_UP))


def _priced_planner() -> None:
    import dataclasses

    _register("swatch_planner", "orchestrator_agent", entry="orchestrator")
    m.MANIFEST_SPECS["swatch_planner"] = dataclasses.replace(
        m.MANIFEST_SPECS["swatch_planner"], pricing=Pricing(per_call=10, metered=True, maximum=40))


async def test_A_BACKGROUND_RUN_THE_CALLER_CANNOT_PAY_FOR_IS_REFUSED_AT_ONCE() -> None:
    _priced_planner()
    ledger = InMemoryLedger()
    await ledger.grant("acme-mills", 5, key="buy-1")
    SCRIPT[:] = [_call_free("Poplin-a fits.")]
    async with Client(_paid_server(ledger)) as client:
        refused = await client.call_tool("swatch_planner", {"inputs": {"requirements": "poplin"}, "wait": False},
                                         raise_on_error=False)
    assert refused.is_error and TOP_UP in refused.content[0].text
    assert (await ledger.balance("acme-mills")).available == 5 and SCRIPT, "nothing ran"


async def test_A_BACKGROUND_RUN_IS_HELD_FOR_BEFORE_IT_LEAVES_AND_CHARGED_ONCE_WHEN_IT_ENDS() -> None:
    _priced_planner()
    ledger = InMemoryLedger()
    await ledger.grant("acme-mills", 100, key="buy-1")
    SCRIPT[:] = [_call_free("Poplin-a fits.")]
    async with Client(_paid_server(ledger)) as client:
        started = (await client.call_tool("swatch_planner", {"inputs": {"requirements": "poplin"}, "wait": False})).data

        async def ended() -> bool:
            status = (await client.call_tool("swatch_planner_status", {"run_id": started["run_id"]})).data
            return status["status"] != "running" and (await ledger.balance("acme-mills")).held == 0

        await _until(ended)

    charges = [e for e in await ledger.history("acme-mills") if e.kind == "charge"]
    assert [(e.credits, e.run_id) for e in charges] == [(10, started["run_id"])], "per_call once, at the run's end"


async def test_A_RUN_AS_AN_MCP_TASK_IS_CHARGED_ONCE_WHERE_IT_RUNS() -> None:
    _priced_planner()
    ledger = InMemoryLedger()
    await ledger.grant("acme-mills", 100, key="buy-1")
    SCRIPT[:] = [_call_free("Poplin-a fits.")]
    async with Client(_paid_server(ledger)) as client:
        task = await client.call_tool("swatch_planner", {"inputs": {"requirements": "poplin"}}, task=True)
        done = (await task.result()).data

    charges = [e for e in await ledger.history("acme-mills") if e.kind == "charge"]
    assert done["status"] == "done" and [(e.credits, e.run_id) for e in charges] == [(10, done["run_id"])]
    assert (await ledger.balance("acme-mills")).held == 0
