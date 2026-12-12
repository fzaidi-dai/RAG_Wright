"""OD-15 (ADR-0163 decision 6): the review loop as three capabilities, invoked by name and served over MCP with
their input contracts: `ontology_flag` puts a term in the queue, `ontology_flags` lists it, `ontology_term_update`
applies a decision. Hermetic: the in-memory store of the OD-14 tests and a fake embedder; no decision-model call
(the first flag has nothing to merge with, and the decision gives the parent)."""

from __future__ import annotations

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from rag_wright.api import ainvoke_subgraph, build_catalog_mcp, engine_capabilities
from tests.ontology_derivation.test_update import NS, SITE, SPANS, _seed, _Store

SLUGS = ("ontology_flags", "ontology_flag", "ontology_term_update")


class _Embedder:
    def encode_batch(self, texts):
        return [[1.0, 0.0] for _ in texts], None


class _Ws:
    def __init__(self):
        self._store, self.embedder = _Store(SPANS), _Embedder()


FLAG = {"kind": "class", "label": "Borehole", "source": "agent", "documents": ["d1"],
        "evidence": [{"unit_id": "0", "span_id": "d1#c0#0", "quote": "the borehole", "chunk_id": "d1#c0"}]}


def test_EACH_IS_A_REGISTERED_SUBGRAPH_WITH_ITS_INPUT_CONTRACT() -> None:
    by_slug = {m.slug: m for m in engine_capabilities()}
    for slug in SLUGS:
        m = by_slug[slug]
        assert m.kind == "subgraph" and m.input_contract.startswith("rag_wright.contracts.ontology_derivation:")
        assert len(m.representative_queries) >= 3


async def test_FLAG_LIST_AND_UPDATE_BY_NAME(tmp_path) -> None:
    ws = _Ws()
    written = await ainvoke_subgraph("ontology_flag", {"flags": [FLAG]}, resources=ws)
    assert [f["key"] for f in written["flags"]] == ["concept:borehole"]
    (entry,) = (await ainvoke_subgraph("ontology_flags", {}, resources=ws))["flags"]
    assert entry["source"] == "agent" and entry["status"] == "pending"
    out = await ainvoke_subgraph("ontology_term_update", {
        "decision": {"id": "concept:borehole", "action": "accept", "parent": SITE},
        "seed": _seed(tmp_path), "namespace": NS}, resources=ws)
    assert out["delta"]["version"] == 1 and out["delta"]["term"] == NS + "Borehole"
    assert (await ainvoke_subgraph("ontology_flags", {"status": "accepted"}, resources=ws))["flags"][0]["decision"]
    assert (await ainvoke_subgraph("ontology_flags", {}, resources=ws))["flags"] == []


async def test_THEY_ARE_MCP_TOOLS_THAT_REFUSE_INPUTS_OUTSIDE_THEIR_CONTRACT() -> None:
    ws = _Ws()
    async with Client(build_catalog_mcp(list(SLUGS), resources=ws)) as client:
        assert {t.name for t in await client.list_tools()} == set(SLUGS)
        await client.call_tool("ontology_flag", {"inputs": {"flags": [FLAG]}})
        listed = (await client.call_tool("ontology_flags", {"inputs": {"status": "pending"}})).data["result"]
        assert [f["label"] for f in listed["flags"]] == ["Borehole"]
        with pytest.raises(ToolError):
            await client.call_tool("ontology_flags", {"inputs": {"status": "maybe"}})
        with pytest.raises(ToolError):
            await client.call_tool("ontology_term_update", {"inputs": {"decision": {"id": "x", "action": "accept"}}})
