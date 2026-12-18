"""A viewed tool's result, written to the run stream for the client to show (ADR-0166).

A product's chat is the host of its own views: when a tool with a view (`AgentDefinition.views`) returns, the client
is sent a `view` event with what the view needs (the tool, its call id, its input, the output drawn for the view, and
its text). The model is told exactly what it was told before: the event goes to the client only.

**Innermost of a worker's middleware**, so the client is given what the tool returned: a result the run then holds by
reference reaches the view whole, a failed call shows no view, and a repeat served from the record does not run the
tool again, so it shows none either (the first call's view is already shown).

**A view that fails to draw costs the view, never the answer.** The tool's result still goes to the model; the failure
is logged.
"""

from __future__ import annotations

import logging
from typing import Any

from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.messages import ToolMessage

from rag_wright.harness.handover import _parsed

log = logging.getLogger(__name__)


class ShowTheViews(AgentMiddleware):
    """Writes a `{"view": {...}}` to the run's stream for each successful call of a viewed tool."""

    def __init__(self, views: dict[str, Any]) -> None:
        super().__init__()
        self._views = dict(views)

    def wrap_tool_call(self, request: Any, handler: Any) -> Any:
        result = handler(request)
        self._show(request, result)
        return result

    async def awrap_tool_call(self, request: Any, handler: Any) -> Any:
        result = await handler(request)
        self._show(request, result)
        return result

    def _show(self, request: Any, result: Any) -> None:
        from rag_wright.api.views import HtmlView, drawn

        call = request.tool_call
        view = self._views.get(call.get("name"))
        if view is None or not isinstance(result, ToolMessage) or result.status == "error":
            return
        output = _output(result)
        try:
            shown, text = drawn(view, output)
        except Exception:  # noqa: BLE001 - the product's render failed: the answer stands, the view is lost
            log.exception("the view for %s failed to draw; the result went to the model without it", call.get("name"))
            return
        write = getattr(request.runtime, "stream_writer", None)
        if write is not None:
            write({"view": {"tool": call.get("name"), "call_id": call.get("id"), "input": call.get("args") or {},
                            "kind": "html" if isinstance(view, HtmlView) else "prefab", "output": shown,
                            "text": text}})


def _output(result: ToolMessage) -> Any:
    """What the tool returned: an MCP tool's `structuredContent` (its message's artifact), else its content, parsed
    from JSON when it is JSON text (a product tool's dict, or an MCP tool's text blocks)."""
    if isinstance(result.artifact, dict) and result.artifact.get("structured_content") is not None:
        return result.artifact["structured_content"]
    content = result.content
    if isinstance(content, list):
        content = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
    return _parsed(content) if isinstance(content, str) else content


def shows_its_views(spec: dict[str, Any], definition: Any) -> dict[str, Any]:
    """A worker's spec with `ShowTheViews` for the definition's views on its own tools, innermost so far. Applied where
    a worker is compiled (under an orchestrator, or as the whole agent), so a worker built without `definition=`
    shows its views too."""
    views = {tool.name: definition.views[tool.name] for tool in spec.get("tools", [])
             if getattr(tool, "name", None) in definition.views}
    return {**spec, "middleware": [*spec.get("middleware", []), ShowTheViews(views)]} if views else spec
