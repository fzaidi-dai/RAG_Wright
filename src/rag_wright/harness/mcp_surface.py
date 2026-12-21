"""MCP servers as a product's tool surface (ADR-0166): a worker calls a served tool as it calls one of its own.

`McpToolSurface.connect(servers, headers_for=...)` reads each server's tools once: their names, argument schemas and
views. It is then a `ToolSurface` like any other: `build(context, resources, only=...)` makes the tools for one run,
`exposed_names` names them `<server>.<tool>`, and `CombinedSurface` puts it beside the product's own surface.

**Every call carries the caller's credentials, never a shared one.** `headers_for(context)` gives the headers a run's
calls send (a bearer token for the signed-in user, say), so each server sees who is asking and scopes its answer
itself. A context it returns `None` for is refused when its tools are built, so a run cannot start on someone else's
credentials. Reading the catalogue at `connect` is the only call made without a run; it uses `catalogue_headers`.

**A served tool's view comes with it.** A tool whose `_meta.ui.resourceUri` names a page is given an `HtmlView` of
that page, with its CSP and permissions (`surface.views`, for the tools the model may call), so `AgentDefinition(views={**own, **surface.views})` shows
it in the product's chat as in any host. A tool only a view may call (`visibility: ["app"]`) is never offered to the
model; `app_tools(context, resources)` gives it to `AgentDoor.call_from_view`.

**A product consumes what it names.** `connect(..., only=[...])` puts only those of a server's tools on the surface, as
`build_operations_mcp(only=...)` serves only some: every exposed operation must be held by a worker, so a server's
other tools would otherwise fail the agent's build check (PS-107).

**A served tool says which operation it is.** Its model-facing name is the server's bare one, which a product's own
tool may share, so each built tool carries its exposed name in `metadata[EXPOSED_AS]`; the build check counts an
operation as held by that, not by the bare name (PS-107).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

#: The `BaseTool.metadata` key a built tool's exposed operation name is under, when it differs from the tool's own name.
EXPOSED_AS = "rag_wright.exposed_as"


def _permission(name: str) -> str:
    """`clipboardWrite` -> `clipboard_write`."""
    return "".join(f"_{c.lower()}" if c.isupper() else c for c in name)


def _view_of(content: Any, visibility: list[str] | None) -> Any:
    """An `HtmlView` of a served page (`resources/read` contents), with its `_meta.ui` settings."""
    from rag_wright.api import HtmlView, ViewCSP

    ui = ((getattr(content, "meta", None) or {}).get("ui") or {})
    csp = ui.get("csp") or {}
    return HtmlView(
        html=content.text,
        csp=ViewCSP(**{_permission(key): value for key, value in csp.items() if key.endswith("Domains")}),
        permissions=[_permission(name) for name in (ui.get("permissions") or {})],
        prefers_border=ui.get("prefersBorder"),
        visibility=visibility or ["model", "app"])


@dataclass(frozen=True)
class _Served:
    server: str
    tool: Any  # mcp.types.Tool

    @property
    def visibility(self) -> list[str]:
        return list(((self.tool.meta or {}).get("ui") or {}).get("visibility") or ["model", "app"])


@dataclass
class McpToolSurface:
    """A `ToolSurface` over MCP servers: made by `connect`, not by hand."""

    connections: dict[str, dict[str, Any]]
    headers_for: Callable[[Any], dict[str, str] | None]
    _served: dict[str, _Served] = field(default_factory=dict)  # by tool name
    views: dict[str, Any] = field(default_factory=dict)  # by tool name

    @classmethod
    async def connect(cls, servers: Mapping[str, dict[str, Any]], *, headers_for: Callable[[Any], dict | None],
                      catalogue_headers: dict[str, str] | None = None, only: Any = None) -> McpToolSurface:
        """Read each server's tools and views. `servers` is `{name: connection}`, a `langchain_mcp_adapters` connection
        (`{"transport": "streamable_http", "url": ...}`). `only` names the `<server>.<tool>` operations to expose (None:
        every tool the model may call); a tool only a view may call is kept whatever it names. Raises `ValueError` when
        two servers serve one tool name, or `only` names a tool no server offers."""
        from langchain_mcp_adapters.sessions import create_session

        surface = cls({name: dict(connection) for name, connection in servers.items()}, headers_for)
        for name, connection in surface.connections.items():
            async with create_session(_with(connection, catalogue_headers)) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                pages = {uri: (await session.read_resource(uri)).contents[0]
                         for uri in {((t.meta or {}).get("ui") or {}).get("resourceUri") for t in tools} if uri}
            # checked outside the session: an error raised in it reaches the caller wrapped in its task group's
            for tool in tools:
                visible = "model" in _Served(name, tool).visibility
                if visible and only is not None and f"{name}.{tool.name}" not in only:
                    continue
                if tool.name in surface._served:
                    raise ValueError(f"tool {tool.name!r} is served by both {surface._served[tool.name].server!r} "
                                     f"and {name!r}: a run calls a tool by its name alone")
                served = surface._served[tool.name] = _Served(name, tool)
                uri = ((tool.meta or {}).get("ui") or {}).get("resourceUri")
                # a view-only tool's own view is never shown: no run calls it, and its caller is the view itself
                if uri and "model" in served.visibility:
                    surface.views[tool.name] = _view_of(pages[uri], served.visibility)
        unknown = set(only or ()) - surface.exposed_names
        if unknown:
            raise ValueError(f"only names {sorted(unknown)}, which no server offers the model")
        return surface

    @property
    def exposed_names(self) -> set[str]:
        return {f"{s.server}.{name}" for name, s in self._served.items() if "model" in s.visibility}

    def build(self, context: Any, resources: Any, *, only: Any = None) -> list[Any]:
        """This run's tools the model may call (`only`: some of `exposed_names`), each call sending the run's headers."""
        return self._tools(context, lambda name, s: "model" in s.visibility
                           and (only is None or f"{s.server}.{name}" in only))

    def app_tools(self, context: Any, resources: Any) -> list[Any]:
        """The tools only a view may call (`visibility: ["app"]`), for `AgentDoor.call_from_view`."""
        return self._tools(context, lambda name, s: "model" not in s.visibility)

    def _tools(self, context: Any, wanted: Callable[[str, _Served], bool]) -> list[Any]:
        from langchain_mcp_adapters.tools import convert_mcp_tool_to_langchain_tool

        chosen = [(name, s) for name, s in self._served.items() if wanted(name, s)]
        if not chosen:
            return []
        headers = self.headers_for(context)
        if headers is None:
            raise PermissionError("no credentials for this caller: its MCP tools are not built")
        tools = [convert_mcp_tool_to_langchain_tool(None, s.tool, connection=_with(self.connections[s.server], headers),
                                                    server_name=s.server)
                 for name, s in chosen]
        for tool, (name, s) in zip(tools, chosen):
            tool.metadata = {**(tool.metadata or {}), EXPOSED_AS: f"{s.server}.{name}"}
        return tools


def _with(connection: dict[str, Any], headers: dict[str, str] | None) -> dict[str, Any]:
    return {**connection, "headers": {**(connection.get("headers") or {}), **(headers or {})}} if headers else connection


class CombinedSurface:
    """Several surfaces as one (the product's own and its MCP servers'): each builds the operations it exposes."""

    def __init__(self, *surfaces: Any) -> None:
        self.surfaces = surfaces
        seen: set[str] = set()
        for surface in surfaces:
            clash = seen & set(surface.exposed_names)
            if clash:
                raise ValueError(f"operations {sorted(clash)} are exposed by two surfaces")
            seen |= set(surface.exposed_names)

    @property
    def exposed_names(self) -> set[str]:
        return {name for surface in self.surfaces for name in surface.exposed_names}

    def build(self, context: Any, resources: Any, *, only: Any = None) -> list[Any]:
        return [tool for surface in self.surfaces for tool in surface.build(
            context, resources, only=None if only is None else [n for n in only if n in surface.exposed_names])]

    def app_tools(self, context: Any, resources: Any) -> list[Any]:
        return [tool for surface in self.surfaces if hasattr(surface, "app_tools")
                for tool in surface.app_tools(context, resources)]
