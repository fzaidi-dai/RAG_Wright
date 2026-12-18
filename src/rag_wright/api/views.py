"""MA-1 (ADR-0164): views on the tools a product serves over MCP (MCP Apps, extension `io.modelcontextprotocol/ui`).

A host that supports MCP Apps shows a tool's result in its view, a sandboxed HTML page, inside the conversation; a
host that does not shows the tool's text. A view is chosen per tool:

- `PrefabView`: the tool's output rendered as Prefab components (the `rag-wright[apps]` extra). The quickest start:
  tables, forms, metrics and charts with no HTML. Its renderer loads from a CDN (`cdn.jsdelivr.net`, declared in the
  view's CSP) unless `PREFAB_BUNDLED_RENDERER` is set, which serves it self-contained.
- `HtmlView`: the product's own page, with the domains it may reach (`ViewCSP`) and the browser permissions it asks
  for. It receives the tool's typed output (`structuredContent`) through the MCP Apps protocol.

`add_views(server, views)` attaches them to any FastMCP server; `build_operations_mcp` and `build_catalog_mcp` take
`views=`. A view changes nothing about who may call a tool or what it costs: a call made from a view reaches the same
tool, with the same scope, metering and paywall.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

Visibility = Literal["model", "app"]
Permission = Literal["camera", "microphone", "geolocation", "clipboard_write"]

_APPS_EXTRA = "rag-wright[apps]"
PREFAB_PLACEHOLDER = "[Rendered Prefab UI]"  # FastMCP's text for a Prefab result (a test keeps it in step)


class ViewCSP(BaseModel):
    """The origins a view may reach; with none, the host blocks every network connection (the spec's default)."""

    model_config = ConfigDict(frozen=True)

    connect_domains: list[str] = Field(default_factory=list)  # fetch / WebSocket
    resource_domains: list[str] = Field(default_factory=list)  # scripts, styles, images, fonts
    frame_domains: list[str] = Field(default_factory=list)  # nested iframes
    base_uri_domains: list[str] = Field(default_factory=list)


class _View(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    # Who may call the tool: the model, the view, or both (the default). `["app"]` hides it from the model, but it is
    # no security boundary: the server cannot tell who called, so the tool keeps its own checks.
    visibility: list[Visibility] = Field(default_factory=lambda: ["model", "app"], min_length=1)


class HtmlView(_View):
    """The product's own page for a tool: its HTML (or a path to it), its CSP and the permissions it asks for."""

    html: str | Path
    page: Optional[str] = None  # its name in `ui://<server>/<page>.html`; tools sharing a page share it (default: the tool's)
    csp: ViewCSP = Field(default_factory=ViewCSP)
    permissions: list[Permission] = Field(default_factory=list)
    prefers_border: Optional[bool] = None  # None: the host decides


class PrefabView(_View):
    """A tool's output rendered with Prefab: `render(output)` returns a Prefab component (or a `PrefabApp`);
    `text(output)` is the answer a host without views shows, and the model reads (default: the output as JSON)."""

    render: Callable[[Any], Any]
    text: Optional[Callable[[Any], str]] = None


def add_views(server: Any, views: Mapping[str, HtmlView | PrefabView]) -> Any:
    """Give the tools named in `views` their views on `server` (a FastMCP server): registers each view's `ui://`
    resource, links the tool to it, and renders a Prefab view's output. Returns `server`.

    Raises `ImportError` naming `rag-wright[apps]` when a Prefab view is asked for without it, and `ValueError` when
    the server's name cannot be part of a `ui://` URI."""
    if not views:
        return server
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", server.name or ""):
        raise ValueError(f"a server with views needs a name usable in a ui:// URI (letters, digits, . _ -): "
                         f"{server.name!r}")
    prefab = {name for name, view in views.items() if isinstance(view, PrefabView)}
    links: dict[str, dict[str, Any]] = {}
    pages: set[str] = set()
    for name, view in views.items():
        page = "prefab" if name in prefab else (view.page or name)
        uri = f"ui://{server.name}/{page}.html"
        links[name] = {"resourceUri": uri, **({} if view.visibility == ["model", "app"]
                                              else {"visibility": list(view.visibility)})}
        if isinstance(view, HtmlView) and uri not in pages:
            pages.add(uri)
            _html_resource(server, uri, view)
    if prefab:
        _prefab_resource(server, f"ui://{server.name}/prefab.html")
    server.add_middleware(_Views()(links, {name: views[name] for name in prefab}))
    return server


def _html_resource(server: Any, uri: str, view: HtmlView) -> None:
    page, config = _page(view)
    server.resource(uri, app=config)(lambda: page)


def _prefab_resource(server: Any, uri: str) -> None:
    """One Prefab renderer page for every Prefab view on the server; the call's result says what to draw."""
    page, config = _page(PrefabView(render=lambda output: output))
    server.resource(uri, app=config)(lambda: page)


def _page(view: HtmlView | PrefabView) -> tuple[str, Any]:
    """A view's page and its `AppConfig` (CSP, permissions, border): the product's HTML, or Prefab's one renderer."""
    from fastmcp.apps import AppConfig, ResourceCSP, ResourcePermissions

    if isinstance(view, PrefabView):
        try:
            from prefab_ui.renderer import get_renderer_csp, get_renderer_html
        except ImportError as missing:
            raise ImportError(f"a PrefabView needs the {_APPS_EXTRA} extra: install {_APPS_EXTRA}") from missing
        csp = {k: v for k, v in get_renderer_csp().items() if v}
        return get_renderer_html(), AppConfig(csp=ResourceCSP(**csp) if csp else None)
    page = view.html.read_text() if isinstance(view.html, Path) else view.html
    csp = {k: v for k, v in view.csp.model_dump().items() if v}
    return page, AppConfig(csp=ResourceCSP(**csp) if csp else None,
                           permissions=ResourcePermissions(**{p: {} for p in view.permissions}) if view.permissions
                           else None, prefersBorder=view.prefers_border)


def view_page(server: str, tool: str, view: HtmlView | PrefabView) -> dict[str, Any]:
    """A view's page as an MCP host reads it (`resources/read`): its `ui://` URI, the MCP App MIME type, the HTML, and
    `_meta.ui` (CSP, permissions, border) for the host's sandbox. For a product's own chat hosting its views
    (ADR-0166); a served tool's page is read the same way from its MCP server."""
    from fastmcp.apps import UI_MIME_TYPE

    page, config = _page(view)
    name = "prefab" if isinstance(view, PrefabView) else (view.page or tool)
    return {"uri": f"ui://{server}/{name}.html", "mimeType": UI_MIME_TYPE, "text": page,
            "_meta": {"ui": config.model_dump(by_alias=True, exclude_none=True)}}


def _Views() -> type:
    from fastmcp.server.middleware import Middleware

    class Views(Middleware):
        """Links each viewed tool to its view in `tools/list`, and renders a Prefab view's result."""

        def __init__(self, links: dict[str, dict[str, Any]], prefab: dict[str, PrefabView]) -> None:
            self.links, self.prefab = links, prefab

        async def on_list_tools(self, context: Any, call_next: Any) -> Any:
            return [t.model_copy(update={"meta": {**(t.meta or {}), "ui": self.links[t.name]}})
                    if t.name in self.links else t for t in await call_next(context)]

        async def on_call_tool(self, context: Any, call_next: Any) -> Any:
            result = await call_next(context)
            if _placeholder(result):
                return _refused(f"tool {context.message.name!r} answered only with Prefab's placeholder, which tells a "
                                "host without views (and the model) nothing: serve it with a PrefabView and a text")
            view = self.prefab.get(context.message.name)
            if view is None or getattr(result, "is_error", False) or result.structured_content is None:
                return result
            return _rendered(view, result)

    return Views


def _placeholder(result: Any) -> bool:
    """Whether a result's only text is FastMCP's stand-in for a Prefab component (a tool registered `app=True`)."""
    content = getattr(result, "content", None) or []
    return len(content) == 1 and getattr(content[0], "text", None) == PREFAB_PLACEHOLDER


def _refused(message: str) -> Any:
    from fastmcp.tools.tool import ToolResult
    from mcp.types import TextContent

    return ToolResult(content=[TextContent(type="text", text=message)], is_error=True)


def _rendered(view: PrefabView, result: Any) -> Any:
    """The result with its output drawn by the view, and a real text answer (never Prefab's placeholder)."""
    from fastmcp.tools.tool import ToolResult

    structured, text = drawn(view, result.structured_content)
    return ToolResult(content=text, structured_content=structured, meta=result.meta)


def drawn(view: HtmlView | PrefabView, output: Any) -> tuple[Any, str]:
    """What a view is given for a tool's `output`, and its text: a Prefab view's output drawn as Prefab's JSON, and an
    HTML view's output as it is (its `structuredContent`). The text is a Prefab view's `text(output)`, else the output
    as JSON."""
    text = view.text(output) if isinstance(view, PrefabView) and view.text is not None else json.dumps(output, default=str)
    if isinstance(view, HtmlView):
        return output, text
    from prefab_ui.app import PrefabApp

    shown = view.render(output)
    return (shown if isinstance(shown, PrefabApp) else PrefabApp(view=shown)).to_json(), text
