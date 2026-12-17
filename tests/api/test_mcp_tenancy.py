"""CR-2 (ADR-0162): the direct capability server serves many tenants and many capabilities.

As the harness's servers do (ADR-0159), it takes `auth=` and `scope_for(access_token)`: each call's scope comes from
its token, never from an argument; with `auth=` a call that carries no token is refused. Each scope gets its own
resources (`resources_for(scope)`), and an agent capability runs, is answered and is read back under the caller's
scope, so one tenant cannot read another's run. `build_catalog_mcp` serves several capabilities from one server.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

import fastmcp.server.dependencies as deps
from rag_wright.api import build_capability_mcp, build_catalog_mcp
from rag_wright.capabilities import manifests as m
from tests.harness.test_harness_agent_capability import SCRIPT, _call, _register, catalog  # noqa: F401

SEEN: list = []


def _tagger(resources, inputs):
    SEEN.append(resources)
    return [{"tag": resources}]


@dataclass(frozen=True)
class Tenant:
    scope: tuple[str, ...]
    shared_scope: tuple[str, ...] | None = None


def _as(monkeypatch, subject: str | None) -> None:
    token = None if subject is None else SimpleNamespace(subject=subject, claims={"sub": subject}, client_id="c")
    monkeypatch.setattr(deps, "get_access_token", lambda: token)


def _tagger_registered() -> None:
    SEEN.clear()
    m.register_capability(m.CapabilityManifest(
        slug="tenant_tagger", kind="model", display_name="Tenant tagger", description="A test model capability.",
        representative_queries=("tag a text", "run a test model"), impl_ref="tests.api.test_mcp_tenancy:_tagger"))


def _scoped(**kwargs):
    return dict(scope_for=lambda token: Tenant((token.subject,)), resources_for=lambda tenant: f"ws-{tenant.scope[0]}",
                **kwargs)


async def test_EACH_CALLER_GETS_THE_RESOURCES_OF_ITS_OWN_SCOPE(monkeypatch) -> None:
    _tagger_registered()
    server = build_capability_mcp("tenant_tagger", auth=object(), **_scoped())
    async with Client(server) as client:
        _as(monkeypatch, "acme")
        await client.call_tool("tenant_tagger", {"inputs": {"text": "t"}})
        _as(monkeypatch, "globex")
        await client.call_tool("tenant_tagger", {"inputs": {"text": "t"}})

    assert SEEN == ["ws-acme", "ws-globex"]


async def test_WITH_AUTH_A_CALL_WITHOUT_A_TOKEN_IS_REFUSED_AND_NOTHING_RUNS(monkeypatch) -> None:
    _tagger_registered()
    _as(monkeypatch, None)
    async with Client(build_capability_mcp("tenant_tagger", auth=object(), **_scoped())) as client:
        with pytest.raises(ToolError, match="token"):
            await client.call_tool("tenant_tagger", {"inputs": {"text": "t"}})
    assert SEEN == []


def test_A_SERVER_THAT_CANNOT_SCOPE_ITS_CALLERS_IS_REFUSED_WHEN_BUILT() -> None:
    _tagger_registered()
    with pytest.raises(ValueError, match="scope_for"):
        build_capability_mcp("tenant_tagger", resources_for=lambda tenant: "ws", auth=object())
    with pytest.raises(ValueError, match="resources"):
        build_capability_mcp("tenant_tagger", resources="ws", resources_for=lambda tenant: "ws")


async def test_THE_USAGE_RECORD_CARRIES_THE_CALLERS_SCOPE_AND_SUBJECT(monkeypatch) -> None:
    _tagger_registered()
    records = []

    class Sink:
        async def record(self, record):
            records.append(record)

    _as(monkeypatch, "acme")
    async with Client(build_capability_mcp("tenant_tagger", auth=object(), usage=Sink(), **_scoped())) as client:
        await client.call_tool("tenant_tagger", {"inputs": {"text": "t"}})
    assert (records[0].scope, records[0].caller) == (("acme",), "acme")


async def test_ONE_SERVER_SERVES_SEVERAL_CAPABILITIES() -> None:
    _tagger_registered()
    _register("swatch_planner", "orchestrator_agent", entry="orchestrator", may_pause=True)
    async with Client(build_catalog_mcp(["tenant_tagger", "swatch_planner"], resources="ws")) as client:
        names = {tool.name for tool in await client.list_tools()}
    assert names == {"tenant_tagger", "swatch_planner", "swatch_planner_answer", "swatch_planner_status"}


async def test_AN_AGENT_RUN_IS_THE_CALLERS_AND_ANOTHER_TENANT_CANNOT_READ_OR_ANSWER_IT(monkeypatch) -> None:
    from tests.harness.fabric import FabricContext

    _register("swatch_planner", "orchestrator_agent", entry="orchestrator", may_pause=True)
    SCRIPT[:] = [_call("ask_the_user", {"question": "Which season?"}, "o1")]
    server = build_capability_mcp(
        "swatch_planner", auth=object(), resources_for=lambda tenant: None,
        scope_for=lambda token: FabricContext(account=token.subject, season="ss26", collection="resort"))
    async with Client(server) as client:
        _as(monkeypatch, "acme")
        asked = (await client.call_tool("swatch_planner", {"inputs": {"requirements": "poplin"}})).data
        assert asked["status"] == "suspended"
        assert (await client.call_tool("swatch_planner_status", {"run_id": asked["run_id"]})).data["status"] == "suspended"

        _as(monkeypatch, "globex")
        with pytest.raises(ToolError):
            await client.call_tool("swatch_planner_status", {"run_id": asked["run_id"]})
        with pytest.raises(ToolError):
            await client.call_tool("swatch_planner_answer", {"run_id": asked["run_id"], "answer": "SS26"})


async def test_A_CATALOG_TOOL_CAN_HAVE_A_VIEW() -> None:
    """MA-1 (ADR-0164)."""
    from rag_wright.api import HtmlView

    _tagger_registered()
    server = build_catalog_mcp(["tenant_tagger"], resources="ws", name="desk",
                               views={"tenant_tagger": HtmlView(html="<p>tags</p>")})
    async with Client(server) as client:
        [tool] = await client.list_tools()
        [page] = await client.read_resource("ui://desk/tenant_tagger.html")
    assert tool.meta["ui"] == {"resourceUri": "ui://desk/tenant_tagger.html"} and page.text == "<p>tags</p>"
