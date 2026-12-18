"""EP-RT-2 (ADR-0117): the GENERIC capability->MCP adapter. One function turns any catalogued invokable capability
(subgraph/model) into a FastMCP server, driven entirely by its ARD manifest -- no bespoke per-capability server code.

Hermetic: FastMCP's in-memory Client calls the tool; the invoker's adapter is stubbed (monkeypatched into
`api.invoke.capability_impl`), so the full path (index lookup -> kind validation -> invoker ->
JSON) runs with no ArcadeDB / encoders / LLM. Mirrors the bespoke servers' in-memory test pattern. The tests register
their own neutral capabilities (`neutral_retrieval`, `neutral_tagger`, `neutral_retrieval_mcp`) into a copy of the
catalog, so no domain pack is needed."""
from __future__ import annotations

import asyncio

import pytest
from fastmcp import Client

from rag_wright.api import EngineConfig, StoreConfig, WorkspaceHandle
from rag_wright.api import invoke as _invoke
from rag_wright.api.mcp import build_capability_mcp
from rag_wright.capabilities import manifests as m
from rag_wright.capabilities.manifests import CapabilityManifest, register_capability


async def _neutral_retrieval(resources, inputs):
    return {"retrieval": {"query": inputs["query"], "results": []}}


def _neutral_tagger(resources, inputs):
    return []


_NEUTRAL_CAPS = (
    CapabilityManifest(slug="neutral_retrieval", kind="subgraph", display_name="Neutral retrieval",
                       description="A test subgraph capability that retrieves nothing for a query.",
                       representative_queries=("find passages for a query", "run a test retrieval"),
                       impl_ref="tests.api.test_mcp:_neutral_retrieval"),
    CapabilityManifest(slug="neutral_tagger", kind="model", display_name="Neutral tagger",
                       description="A test model capability that tags a text.",
                       representative_queries=("tag a text", "run a test model"),
                       impl_ref="tests.api.test_mcp:_neutral_tagger"),
    CapabilityManifest(slug="neutral_retrieval_mcp", kind="mcp_tool", display_name="Neutral retrieval MCP tool",
                       description="A test capability that is already an MCP tool.",
                       representative_queries=("call the retrieval tool", "run a test MCP tool")),
)


@pytest.fixture(autouse=True)
def _neutral_catalog(monkeypatch):
    # register into a COPY of the runtime catalog so the global one is untouched
    monkeypatch.setattr(m, "MANIFEST_SPECS", dict(m.MANIFEST_SPECS))
    for cap in _NEUTRAL_CAPS:
        register_capability(cap)


def _handle():
    return WorkspaceHandle(store=object(),
                           config=EngineConfig(store=StoreConfig(host="h", port="1", user="u", password="p")),
                           corpus="c")


def _call(mcp, tool_name: str, args: dict):
    async def _run():
        async with Client(mcp) as client:
            tools = await client.list_tools()
            result = await client.call_tool(tool_name, args)
            return {t.name: t for t in tools}, result

    return asyncio.run(_run())


def test_subgraph_capability_exposed_as_an_mcp_tool_named_for_the_capability(monkeypatch):
    seen = {}

    async def _stub(resources, inputs):
        seen["inputs"] = inputs
        return {"retrieval": {"query": inputs["query"], "results": []}}

    monkeypatch.setattr(_invoke, "capability_impl", lambda name: _stub)  # EP-CORE-2: impl resolved via capability_impl
    tools, result = _call(build_capability_mcp("neutral_retrieval", resources=_handle()),
                          "neutral_retrieval", {"inputs": {"query": "liability cap"}})
    assert "neutral_retrieval" in tools
    assert tools["neutral_retrieval"].description  # the ARD manifest description is the tool description
    assert seen["inputs"] == {"query": "liability cap"}       # inputs dispatched straight to the invoker
    assert result.data["result"]["retrieval"]["query"] == "liability cap"  # subgraph state under the uniform envelope


def test_model_capability_exposed_as_an_mcp_tool(monkeypatch):
    def _stub(resources, inputs):
        return [{"dimension": "resolution_method", "value": "ESCALATION", "confidence": "EXTRACTED"}]

    monkeypatch.setattr(_invoke, "capability_impl", lambda name: _stub)  # EP-CORE-2: impl resolved via capability_impl
    _, result = _call(build_capability_mcp("neutral_tagger", resources=_handle()),
                      "neutral_tagger", {"inputs": {"text": "...", "functions": ["Incident Response"]}})
    assert result.data["result"][0]["dimension"] == "resolution_method"  # the model's soft tags under the envelope


def test_rejects_a_non_invokable_kind():
    with pytest.raises(ValueError):  # a skill with no SKILL.md to serve (no skill_ref); one with it is served (ADR-0166)
        build_capability_mcp("rlm_chunking", resources=_handle())
    with pytest.raises(ValueError):  # an mcp_tool is already an MCP tool
        build_capability_mcp("neutral_retrieval_mcp", resources=_handle())


def test_rejects_an_unknown_capability():
    with pytest.raises(KeyError):
        build_capability_mcp("not_a_capability", resources=_handle())


_TENANT_ARGUMENTS = {"tenant", "tenant_id", "database", "db", "corpus", "workspace", "store", "namespace", "org", "org_id"}


def test_NO_MCP_TOOL_TAKES_A_TENANT_FROM_THE_MODEL():
    """ADR-0099 (restored in GR-4): the store is bound when the server is built, from the product's workspace; a tool
    never takes a tenant, database or workspace from the calling model. Checked over every invokable capability in
    the catalog, so a future tool that adds such an argument fails the build."""

    async def arguments(slug):
        async with Client(build_capability_mcp(slug, resources=_handle())) as client:
            return {t.name: set(t.inputSchema.get("properties", {})) for t in await client.list_tools()}

    slugs = [slug for slug, spec in m.MANIFEST_SPECS.items() if spec.kind in ("subgraph", "model")]
    assert slugs
    offending = {slug: {tool: args & _TENANT_ARGUMENTS for tool, args in asyncio.run(arguments(slug)).items()
                        if args & _TENANT_ARGUMENTS}
                 for slug in slugs}
    assert {s: o for s, o in offending.items() if o} == {}
