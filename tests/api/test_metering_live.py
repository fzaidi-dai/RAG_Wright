"""CR-1 live (ADR-0162): a real agent capability's call over MCP is metered to what it really spent."""

from __future__ import annotations

import asyncio

import pytest
from fastmcp import Client

import examples.agent_quickstart as desk
from rag_wright.api import USAGE_META, build_capability_mcp, measure_usage
from rag_wright.capabilities import manifests as m
from rag_wright.capabilities import registry as r

pytestmark = pytest.mark.model


class Sink:
    def __init__(self) -> None:
        self.records = []

    async def record(self, record) -> None:
        self.records.append(record)


def test_A_REAL_AGENT_CALL_OVER_MCP_IS_METERED_TO_WHAT_IT_SPENT(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(m, "MANIFEST_SPECS", {})
    monkeypatch.setattr(r, "_canonical_slugs", set(r.ENGINE_CAPABILITY_SLUGS))
    monkeypatch.setenv("DESK_AGENT_MODEL", "qwen3.8-27b-modal-or")
    desk.register()
    desk.DOORS.clear()
    sink = Sink()

    async def go():
        # opened before the client, so the in-memory server's task (started with the client) is inside it
        with measure_usage() as truth:
            async with Client(build_capability_mcp(desk.SLUG, resources=None, usage=sink)) as client:
                result = await client.call_tool(desk.SLUG, {"inputs": {"question": "How many plates have the Bumps fault?"}})
        return result, truth

    result, truth = asyncio.run(go())
    (rec,) = [r for r in sink.records if not r.nested]
    print(f"[live] {result.data['status']} {result.data['output']}; record: {rec.model_calls} calls, "
          f"{rec.input_tokens}+{rec.output_tokens} tokens, ${rec.cost_usd:.5f} "
          f"({rec.calls_without_cost} unpriced), {rec.wall_ms / 1000:.1f}s; truth: {truth.calls} calls ${truth.cost_usd:.5f}",
          flush=True)
    assert rec.model_calls == truth.calls > 0 and rec.cost_usd == pytest.approx(truth.cost_usd) and rec.cost_usd > 0
    assert (rec.input_tokens, rec.output_tokens) == (truth.input_tokens, truth.output_tokens)
    assert rec.run_id == result.data["run_id"] and rec.capability == desk.SLUG
    assert rec.call_id in {r["call_id"] for r in result.meta[USAGE_META]}
