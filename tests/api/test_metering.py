"""CR-1 (ADR-0162): every call served over MCP is metered.

A `UsageRecord` per call -- who, under which scope, which capability, which run, what it spent -- goes to the
product's `UsageSink` and back to the caller in the result's `_meta`. An agent run is metered where the door runs
it, segment by segment, so a run in the background or an MCP task is counted as fully as one a caller waits on; a
direct tool call is metered by the server's middleware. A record made inside another is marked `nested`, so
summing the records that are not nested counts every call once.
"""

from __future__ import annotations

import asyncio

import pytest
from fastmcp import Client

from rag_wright.api.metering import USAGE_META, UsageRecord, collected, metered
from rag_wright.models.usage import record_sandbox_seconds, record_usage
from tests.harness.test_harness_agent_capability import SCRIPT, _call, _register, catalog  # noqa: F401 (isolates the catalogue)


class Sink:
    def __init__(self, *, fails: bool = False) -> None:
        self.records: list[UsageRecord] = []
        self.fails = fails

    async def record(self, record: UsageRecord) -> None:
        if self.fails:
            raise RuntimeError("the ledger is down")
        self.records.append(record)


async def test_A_METERED_CALL_RECORDS_WHAT_WAS_SPENT_INSIDE_IT() -> None:
    sink = Sink()
    async with metered(sink, scope=("acme",), caller="ana", capability="desk", run_id="r1"):
        record_usage("m", input_tokens=10, output_tokens=5, cost=0.002)
        record_usage("m", input_tokens=1, output_tokens=1, cost=None)
        record_sandbox_seconds(1.5)

    (rec,) = sink.records
    assert (rec.scope, rec.caller, rec.capability, rec.run_id, rec.outcome) == (("acme",), "ana", "desk", "r1", "ok")
    assert (rec.model_calls, rec.input_tokens, rec.output_tokens, rec.calls_without_cost) == (2, 11, 6, 1)
    assert rec.cost_usd == pytest.approx(0.002) and rec.sandbox_seconds == 1.5 and not rec.nested
    assert rec.by_model["m"]["calls"] == 2 and rec.wall_ms >= 0 and rec.call_id


async def test_A_CALL_THAT_RAISES_IS_STILL_RECORDED_AND_A_SINK_THAT_FAILS_NEVER_FAILS_THE_CALL() -> None:
    sink = Sink()
    with pytest.raises(ValueError):
        async with metered(sink, scope=("acme",), caller=None, capability="desk", run_id=None):
            record_usage("m", cost=0.01)
            raise ValueError("boom")
    assert sink.records[0].outcome == "error" and sink.records[0].model_calls == 1

    async with metered(Sink(fails=True), scope=("acme",), caller=None, capability="desk", run_id=None):
        pass  # no exception escapes: accounting is never the reason work does not happen


async def test_A_RECORD_INSIDE_ANOTHER_IS_NESTED_AND_THE_OUTER_ONE_COUNTS_EVERYTHING() -> None:
    sink = Sink()
    async with metered(sink, scope=("acme",), caller=None, capability="outer", run_id="a"):
        record_usage("m", cost=0.01)
        async with metered(sink, scope=("acme",), caller=None, capability="inner", run_id="b"):
            record_usage("m", cost=0.02)

    inner, outer = sink.records
    assert inner.nested and not outer.nested
    assert outer.cost_usd == pytest.approx(0.03) and inner.cost_usd == pytest.approx(0.02)


async def test_THE_RECORDS_OF_A_CALL_ARE_COLLECTED_FOR_ITS_META_WITH_NO_SINK() -> None:
    with collected() as records:
        async with metered(None, scope=("acme",), caller=None, capability="desk", run_id="r1"):
            record_usage("m", cost=0.01)
    assert [r.capability for r in records] == ["desk"]
    assert records[0].as_meta()["cost_usd"] == pytest.approx(0.01)


# --- the direct capability server -----------------------------------------------------------------------


def _priced_tagger(resources, inputs):
    record_usage("m", input_tokens=3, output_tokens=2, cost=0.004)
    return []


async def test_A_DIRECT_CAPABILITY_CALL_IS_METERED_TO_THE_SINK_AND_IN_ITS_META(monkeypatch) -> None:
    from rag_wright.api import build_capability_mcp
    from rag_wright.capabilities import manifests as m
    from tests.api.test_mcp import _handle

    monkeypatch.setattr(m, "MANIFEST_SPECS", dict(m.MANIFEST_SPECS))
    slug, sink = "priced_tagger", Sink()
    m.register_capability(m.CapabilityManifest(
        slug=slug, kind="model", display_name="Priced tagger", description="A test model capability that spends.",
        representative_queries=("tag a text", "run a priced model"), impl_ref="tests.api.test_metering:_priced_tagger"))
    async with Client(build_capability_mcp(slug, resources=_handle(), usage=sink)) as client:
        result = await client.call_tool(slug, {"inputs": {"text": "t"}})

    (rec,) = sink.records
    assert rec.capability == slug and rec.model_calls == 1 and rec.cost_usd == pytest.approx(0.004)
    assert result.meta[USAGE_META][0]["call_id"] == rec.call_id


# --- the harness: operations and agent runs --------------------------------------------------------------


def _metered_model(*messages):
    """A scripted model metered as a real one is (`_AgentCallMeter`), so its calls reach the usage scope."""
    from rag_wright.models.seam import _AgentCallMeter
    from tests.harness.fabric import scripted

    model = scripted(*messages)
    model.callbacks = [_AgentCallMeter("scripted", trace=False)]
    return model


def _door(model, sink):
    from rag_wright.harness.door import AgentDoor
    from tests.harness.fabric import _fabric, _resources, _settings

    return AgentDoor(definition=_fabric(), resources_for=lambda context: _resources(), settings=_settings(),
                     model=model, usage=sink, name="fabric-desk")


def _context():
    from tests.harness.fabric import FabricContext

    return FabricContext(account="acme-mills", season="ss26", collection="resort")


async def test_AN_AGENT_RUN_ASKED_OVER_MCP_IS_METERED_AND_ITS_RECORD_RETURNED() -> None:
    from langchain_core.messages import AIMessage

    from rag_wright.harness.mcp import build_agent_mcp

    sink = Sink()
    door = _door(_metered_model(AIMessage(content="Three jerseys.")), sink)
    async with Client(build_agent_mcp(door, scope_for=lambda token: _context())) as client:
        result = await client.call_tool("ask", {"message": "Find me a jersey."})

    (rec,) = sink.records
    assert rec.capability == "fabric-desk" and rec.model_calls == 1 and rec.run_id == result.data["run_id"]
    assert rec.scope == _context().scope and not rec.nested
    assert result.meta[USAGE_META][0]["call_id"] == rec.call_id


async def test_A_RUN_IN_THE_BACKGROUND_IS_METERED_WHEN_IT_FINISHES() -> None:
    from langchain_core.messages import AIMessage

    sink = Sink()
    door = _door(_metered_model(AIMessage(content="Three jerseys.")), sink)
    run_id = await door.start(_context(), "Find me a jersey.")
    for _ in range(200):
        if sink.records:
            break
        await asyncio.sleep(0.05)

    (rec,) = sink.records
    assert rec.run_id == run_id and rec.model_calls == 1 and not rec.nested


async def test_AN_OPERATION_CALL_IS_METERED_UNDER_THE_CALLERS_SCOPE() -> None:
    from rag_wright.harness.mcp import build_operations_mcp
    from tests.harness.fabric import _resources
    from tests.harness.test_harness_operations_mcp import ShopSurface

    sink = Sink()
    server = build_operations_mcp(ShopSurface(), only=("shop.whose_swatches",), resources_for=lambda c: _resources(),
                                  scope_for=lambda token: _context(), usage=sink)
    async with Client(server) as client:
        await client.call_tool("whose_swatches", {"colour": "navy"})

    (rec,) = sink.records
    assert rec.capability == "whose_swatches" and rec.scope == _context().scope and rec.outcome == "ok"


async def test_AN_AGENT_CAPABILITYS_FIRST_CALL_IS_RECORDED_UNDER_THE_RUN_IT_STARTED() -> None:
    from rag_wright.api import build_capability_mcp

    _register("swatch_finder", "worker_agent")
    SCRIPT[:] = [_call("match_compositions", {"requirements": "poplin"}, "w1"),
                 _call("FabricFindings", {"status": "done", "swatches": ["poplin-a"]}, "w2")]
    sink = Sink()
    async with Client(build_capability_mcp("swatch_finder", resources=None, usage=sink)) as client:
        done = (await client.call_tool("swatch_finder", {"inputs": {"requirements": "poplin"}})).data

    assert sink.records[-1].run_id == done["run_id"] and not sink.records[-1].nested
