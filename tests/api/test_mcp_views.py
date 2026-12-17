"""MA-1 (ADR-0164): a product gives a served tool a view (MCP Apps): Prefab components or its own HTML.

The engine registers the view's `ui://` resource, puts `_meta.ui` on the tool, and for a Prefab view returns the
rendered components with the product's own text answer (never FastMCP's `[Rendered Prefab UI]` placeholder).
"""
from __future__ import annotations

import json
import sys

import pytest
from fastmcp import Client, FastMCP

from rag_wright.api import HtmlView, PrefabView, ViewCSP, add_views

_HTML = "<!doctype html><html><body><div id=app></div></body></html>"


def _server() -> FastMCP:
    mcp = FastMCP(name="desk")

    @mcp.tool
    def suppliers() -> dict:
        """The suppliers."""
        return {"rows": [{"name": "Acme"}, {"name": "Birch"}]}

    @mcp.tool
    def refresh() -> dict:
        """Refresh the suppliers."""
        return {"ok": True}

    @mcp.tool
    def plain() -> dict:
        """No view."""
        return {"n": 1}

    return mcp


def _table(output: dict):
    from prefab_ui.components import DataTable, DataTableColumn

    return DataTable(columns=[DataTableColumn(key="name", header="Name")], rows=output["rows"])


async def _tools(mcp: FastMCP) -> dict:
    async with Client(mcp) as client:
        return {t.name: t for t in await client.list_tools()}


async def test_AN_HTML_VIEW_IS_SERVED_AS_AN_MCP_APP_RESOURCE_AND_LINKED_FROM_ITS_TOOL() -> None:
    mcp = _server()
    add_views(mcp, {"suppliers": HtmlView(html=_HTML, csp=ViewCSP(connect_domains=["https://api.example.com"]),
                                          permissions=["clipboard_write"], prefers_border=True),
                    "refresh": HtmlView(html=_HTML, visibility=["app"])})
    tools = await _tools(mcp)
    assert tools["suppliers"].meta["ui"] == {"resourceUri": "ui://desk/suppliers.html"}
    assert tools["refresh"].meta["ui"] == {"resourceUri": "ui://desk/refresh.html", "visibility": ["app"]}
    assert "ui" not in (tools["plain"].meta or {})
    async with Client(mcp) as client:
        [page] = await client.read_resource("ui://desk/suppliers.html")
        result = await client.call_tool("suppliers", {})
    assert page.mimeType == "text/html;profile=mcp-app" and page.text == _HTML
    assert page.meta["ui"] == {"csp": {"connectDomains": ["https://api.example.com"]},
                               "permissions": {"clipboardWrite": {}}, "prefersBorder": True}
    assert result.structured_content == {"rows": [{"name": "Acme"}, {"name": "Birch"}]}  # an HTML view gets the data


async def test_A_PREFAB_VIEW_RENDERS_THE_OUTPUT_AND_KEEPS_A_REAL_TEXT_ANSWER() -> None:
    mcp = _server()
    add_views(mcp, {"suppliers": PrefabView(render=_table, text=lambda out: f"{len(out['rows'])} suppliers")})
    tools = await _tools(mcp)
    assert tools["suppliers"].meta["ui"] == {"resourceUri": "ui://desk/prefab.html"}
    async with Client(mcp) as client:
        result = await client.call_tool("suppliers", {})
        [page] = await client.read_resource("ui://desk/prefab.html")
    assert [c.text for c in result.content] == ["2 suppliers"]
    assert "$prefab" in result.structured_content and "Acme" in json.dumps(result.structured_content)
    assert page.mimeType == "text/html;profile=mcp-app"
    assert page.meta["ui"]["csp"]["resourceDomains"] == ["https://cdn.jsdelivr.net"]  # the renderer's CDN (MA-0)


async def test_A_PREFAB_VIEW_WITHOUT_ITS_OWN_TEXT_ANSWERS_WITH_THE_OUTPUT_AS_JSON() -> None:
    mcp = _server()
    add_views(mcp, {"suppliers": PrefabView(render=_table)})
    async with Client(mcp) as client:
        result = await client.call_tool("suppliers", {})
    assert json.loads(result.content[0].text) == {"rows": [{"name": "Acme"}, {"name": "Birch"}]}


async def test_THE_BUNDLED_PREFAB_RENDERER_NEEDS_NO_DOMAIN(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PREFAB_BUNDLED_RENDERER", "1")
    mcp = _server()
    add_views(mcp, {"suppliers": PrefabView(render=_table)})
    async with Client(mcp) as client:
        [page] = await client.read_resource("ui://desk/prefab.html")
    assert not page.meta.get("ui", {}).get("csp", {}).get("resourceDomains")


async def test_A_FAILED_CALL_IS_NOT_RENDERED() -> None:
    mcp = FastMCP(name="desk")

    @mcp.tool
    def broken() -> dict:
        """Fails."""
        raise ValueError("no suppliers today")

    add_views(mcp, {"broken": PrefabView(render=_table)})
    async with Client(mcp) as client:
        result = await client.call_tool("broken", {}, raise_on_error=False)
    assert result.is_error and "no suppliers today" in result.content[0].text


def test_A_PREFAB_VIEW_WITHOUT_THE_EXTRA_FAILS_WHEN_THE_SERVER_IS_BUILT(monkeypatch: pytest.MonkeyPatch) -> None:
    for module in [m for m in sys.modules if m == "prefab_ui" or m.startswith("prefab_ui.")]:
        monkeypatch.setitem(sys.modules, module, None)  # as if `rag-wright[apps]` were not installed
    monkeypatch.setitem(sys.modules, "prefab_ui", None)
    with pytest.raises(ImportError, match=r"rag-wright\[apps\]"):
        add_views(_server(), {"suppliers": PrefabView(render=_table)})
    add_views(_server(), {"suppliers": HtmlView(html=_HTML)})  # an HTML view never needs it


def test_A_VIEW_SHOWN_TO_NOBODY_IS_REFUSED() -> None:
    with pytest.raises(ValueError, match="visibility"):
        HtmlView(html=_HTML, visibility=[])


def test_A_SERVER_NAME_THAT_CANNOT_BE_A_URI_IS_REFUSED() -> None:
    with pytest.raises(ValueError, match="ui://"):
        add_views(FastMCP(name="my desk"), {"suppliers": HtmlView(html=_HTML)})


async def test_A_TOOL_WITH_AN_HTML_VIEW_STILL_ANSWERS_IN_TEXT() -> None:
    """MA-2: a host without MCP Apps shows the text; FastMCP writes the typed output as JSON when a tool gives none."""
    mcp = _server()
    add_views(mcp, {"suppliers": HtmlView(html=_HTML)})
    async with Client(mcp) as client:
        result = await client.call_tool("suppliers", {})
    assert json.loads(result.content[0].text) == {"rows": [{"name": "Acme"}, {"name": "Birch"}]}


async def test_PREFABS_PLACEHOLDER_IS_REFUSED_AS_AN_ANSWER() -> None:
    """MA-2: a tool registered with FastMCP's own `app=True` answers `[Rendered Prefab UI]`, which tells a host
    without views (and the model) nothing; on a server with views it is refused, naming the fix."""
    mcp = _server()

    @mcp.tool(app=True)
    def chart():
        """A chart."""
        return _table({"rows": [{"name": "Acme"}]})

    add_views(mcp, {"suppliers": HtmlView(html=_HTML)})
    async with Client(mcp) as client:
        result = await client.call_tool("chart", {}, raise_on_error=False)
    assert result.is_error and "PrefabView" in result.content[0].text


async def test_A_CALLER_WITHOUT_A_SCOPE_CANNOT_REACH_A_VIEW_ONLY_TOOL() -> None:
    """MA-2: `visibility=["app"]` hides a tool from the model, but the tool keeps its own checks."""
    from rag_wright.harness.mcp import build_operations_mcp
    from tests.harness.fabric import _resources
    from tests.harness.test_harness_operations_mcp import ShopSurface

    def nobody(token):
        raise PermissionError("no scope for this caller")

    server = build_operations_mcp(ShopSurface(), only=("shop.order_swatch",), resources_for=lambda c: _resources(),
                                  scope_for=nobody, name="shop",
                                  views={"order_swatch": HtmlView(html=_HTML, visibility=["app"])})
    async with Client(server) as client:
        assert await client.list_tools() == []
        refused = await client.call_tool("order_swatch", {"swatch": "navy-12"}, raise_on_error=False)
    assert refused.is_error and "no scope" in refused.content[0].text


def test_THE_PLACEHOLDER_MATCHES_FASTMCPS() -> None:
    """A canary: FastMCP keeps the text private; if it changes, the guard above would stop firing silently."""
    from fastmcp.tools.base import _PREFAB_TEXT_FALLBACK

    from rag_wright.api.views import PREFAB_PLACEHOLDER

    assert PREFAB_PLACEHOLDER == _PREFAB_TEXT_FALLBACK
