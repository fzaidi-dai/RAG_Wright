"""AG-4 (ADR-0161): an agent capability served over MCP, from its manifest, through `build_capability_mcp`.

Its tool takes the input contract as typed arguments and returns its `AgentResult`; an agent that may pause has
`<slug>_answer`, and every agent `<slug>_status`. Driven by an MCP client in memory over AG-2's scripted agents.
"""

from __future__ import annotations

import asyncio

from fastmcp import Client
from langchain_core.messages import AIMessage

from rag_wright.api import build_capability_mcp
from tests.harness.test_harness_agent_capability import SCRIPT, _call, _register, catalog  # noqa: F401


def _served(slug: str):
    return build_capability_mcp(slug, resources=None)


def test_AN_AGENTS_TOOL_TAKES_ITS_INPUT_CONTRACT_AND_RETURNS_ITS_RESULT() -> None:
    _register("swatch_finder", "worker_agent")
    SCRIPT[:] = [_call("match_compositions", {"requirements": "poplin"}, "w1"),
                 _call("FabricFindings", {"status": "done", "swatches": ["poplin-a"]}, "w2")]

    async def go():
        async with Client(_served("swatch_finder")) as client:
            tools = {tool.name: tool for tool in await client.list_tools()}
            done = (await client.call_tool("swatch_finder", {"inputs": {"requirements": "poplin"}})).data
            return tools, done

    tools, done = asyncio.run(go())
    schema = tools["swatch_finder"].inputSchema
    assert "requirements" in str(schema) and set(tools) == {"swatch_finder", "swatch_finder_status"}, tools
    assert done["status"] == "done" and done["output"] == {"swatches": ["poplin-a"]}, done


def test_A_SUSPENDED_AGENT_IS_ANSWERED_AND_READ_BACK_OVER_MCP() -> None:
    _register("swatch_planner", "orchestrator_agent", entry="orchestrator", may_pause=True)
    SCRIPT[:] = [_call("ask_the_user", {"question": "Which season?"}, "o1"), AIMessage(content="poplin-ss26")]

    async def go():
        async with Client(_served("swatch_planner")) as client:
            asked = (await client.call_tool("swatch_planner", {"inputs": {"requirements": "poplin"}})).data
            waiting = (await client.call_tool("swatch_planner_status", {"run_id": asked["run_id"]})).data
            done = (await client.call_tool("swatch_planner_answer", {"run_id": asked["run_id"], "answer": "SS26"})).data
            return asked, waiting, done

    asked, waiting, done = asyncio.run(go())
    assert asked["status"] == "suspended" and "season" in asked["question"].lower(), asked
    assert waiting["status"] == "suspended" and waiting["run_id"] == asked["run_id"], waiting
    assert done["status"] == "done" and done["output"] == {"swatches": ["poplin-ss26"]}, done
