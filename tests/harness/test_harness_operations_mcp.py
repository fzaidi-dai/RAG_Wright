"""MCP-4 (ADR-0159): a product's operations served as typed MCP tools, beside its agent.

The tools are the product's own `ToolSurface` tools, built per request for the caller's scope exactly as an agent
run builds them: typed from their own signatures, the same objects (so the same answers) as the agent's, and with no
parameter through which a caller could name a scope.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.harness.fabric import FabricContext, _fabric, _resources, _settings, scripted


def _context(account: str = "acme-mills") -> FabricContext:
    return FabricContext(account=account, season="ss26", collection="resort")


def _whose(context: Any, resources: Any) -> Any:
    from langchain_core.tools import tool

    @tool
    def whose_swatches(colour: str, limit: int = 3) -> dict:
        """The swatches of one colour in the caller's own collection."""
        return {"account": context.account, "colour": colour, "limit": limit}

    return whose_swatches


def _write(context: Any, resources: Any) -> Any:
    from langchain_core.tools import tool

    @tool
    def order_swatch(swatch: str) -> dict:
        """Order a swatch (a write)."""
        return {"ordered": swatch}

    return order_swatch

OPERATIONS = {"shop.whose_swatches": _whose, "shop.order_swatch": _write}


class ShopSurface:
    def build(self, context: Any, resources: Any, *, only: Any = None) -> list[Any]:
        return [make(context, resources) for name, make in OPERATIONS.items() if only is None or name in set(only)]

    @property
    def exposed_names(self) -> set[str]:
        return set(OPERATIONS)


def _server(*, only=("shop.whose_swatches",), auth=None, scope_for=None):
    from rag_wright.harness.mcp import build_operations_mcp

    return build_operations_mcp(ShopSurface(), only=only, resources_for=lambda context: _resources(),
                                scope_for=scope_for or (lambda token: _context()), auth=auth)


async def test_ONLY_THE_NAMED_OPERATIONS_ARE_SERVED_AND_EACH_IS_TYPED_FROM_ITS_SIGNATURE() -> None:
    from fastmcp import Client

    async with Client(_server()) as client:
        tools = {t.name: t.inputSchema for t in await client.list_tools()}

    assert set(tools) == {"whose_swatches"}, "a write that was not named must not be served"
    assert set(tools["whose_swatches"]["properties"]) == {"colour", "limit"}
    assert tools["whose_swatches"]["required"] == ["colour"]


async def test_A_CALL_RETURNS_WHAT_THE_AGENTS_OWN_TOOL_RETURNS() -> None:
    from fastmcp import Client

    (agents_tool,) = ShopSurface().build(_context(), _resources(), only=["shop.whose_swatches"])
    async with Client(_server()) as client:
        served = (await client.call_tool("whose_swatches", {"colour": "indigo"})).structured_content

    assert served == await agents_tool.ainvoke({"colour": "indigo"})


def test_AN_OPERATION_THE_SURFACE_DOES_NOT_EXPOSE_IS_REFUSED_WHEN_THE_SERVER_IS_BUILT() -> None:
    with pytest.raises(ValueError, match="shop.refund"):
        _server(only=("shop.whose_swatches", "shop.refund"))


async def test_EACH_CALLER_GETS_ITS_OWN_SCOPE_AND_NO_TOOL_TAKES_ONE() -> None:
    from fastmcp import Client
    from fastmcp.server.auth.providers.jwt import StaticTokenVerifier
    from fastmcp.utilities.tests import run_server_async

    auth = StaticTokenVerifier(tokens={"a": {"client_id": "acme-mills", "scopes": []},
                                       "b": {"client_id": "bolt-weavers", "scopes": []}})
    server = _server(auth=auth, scope_for=lambda token: _context(token.client_id))
    async with run_server_async(server) as url:
        async with Client(url, auth="a") as a, Client(url, auth="b") as b:
            schema = {t.name: set(t.inputSchema["properties"]) for t in await a.list_tools()}
            mine = (await a.call_tool("whose_swatches", {"colour": "indigo"})).structured_content
            theirs = (await b.call_tool("whose_swatches", {"colour": "indigo"})).structured_content

    assert (mine["account"], theirs["account"]) == ("acme-mills", "bolt-weavers")
    assert not schema["whose_swatches"] & {"scope", "tenant", "account", "workspace", "corpus", "context"}


async def test_WITH_AUTH_A_CALL_WITHOUT_A_TOKEN_IS_REFUSED() -> None:
    from fastmcp import Client
    from fastmcp.exceptions import ToolError
    from fastmcp.server.auth.providers.jwt import StaticTokenVerifier

    auth = StaticTokenVerifier(tokens={"a": {"client_id": "acme-mills", "scopes": []}})
    async with Client(_server(auth=auth, scope_for=lambda token: _context(token.client_id))) as client:
        with pytest.raises(ToolError, match="authenticated"):
            await client.call_tool("whose_swatches", {"colour": "indigo"})


async def test_THE_OPERATIONS_MOUNT_BESIDE_THE_AGENT_ON_ONE_SERVER() -> None:
    from fastmcp import Client
    from langchain_core.messages import AIMessage

    from rag_wright.harness import AgentDoor, build_agent_mcp

    door = AgentDoor(definition=_fabric(), resources_for=lambda context: _resources(), settings=_settings(),
                     model=scripted(AIMessage(content="Three jerseys.")))
    server = build_agent_mcp(door, scope_for=lambda token: _context())
    server.mount(_server(), namespace="shop")
    async with Client(server) as client:
        names = {t.name for t in await client.list_tools()}
        served = (await client.call_tool("shop_whose_swatches", {"colour": "indigo"})).structured_content
        asked = (await client.call_tool("ask", {"message": "Find me a jersey."})).data

    assert names == {"ask", "answer", "status", "shop_whose_swatches"}
    assert served["colour"] == "indigo" and asked["outcome"] == "complete"


async def test_AN_OPERATION_WITH_A_PREFAB_VIEW_IS_RENDERED_AND_STILL_METERED() -> None:
    """MA-1 (ADR-0164): the view is added inside the metering, so the call's usage still reaches its result."""
    from fastmcp import Client
    from prefab_ui.components import Metric

    from rag_wright.api import USAGE_META, PrefabView
    from rag_wright.harness.mcp import build_operations_mcp

    view = PrefabView(render=lambda out: Metric(label=out["colour"], value=out["limit"]),
                      text=lambda out: f"{out['limit']} {out['colour']} swatches")
    server = build_operations_mcp(ShopSurface(), only=("shop.whose_swatches",), resources_for=lambda c: _resources(),
                                  scope_for=lambda token: _context(), name="shop", views={"whose_swatches": view})
    async with Client(server) as client:
        [tool] = await client.list_tools()
        result = await client.call_tool("whose_swatches", {"colour": "indigo"})

    assert tool.meta["ui"] == {"resourceUri": "ui://shop/prefab.html"}
    assert [c.text for c in result.content] == ["3 indigo swatches"] and "$prefab" in result.structured_content
    assert USAGE_META in result.meta
