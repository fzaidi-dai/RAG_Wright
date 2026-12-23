"""The per-invocation caps, ending a tier as every other stop does (WP-1c).

LangChain's call-limit middlewares bound one invocation of one agent, and end it with an ordinary AI message ("Model
call limits exceeded: run limit (25/25)"). Two things were lost there. Nothing told that message from an answer, so a
run cut off mid-loop read back `complete`. And it carries nothing the tier's tools returned, so the tier above was
handed a limit instead of findings, as a budget stop did before PS-88.

These keep LangChain's counting and replace its last word: marked as a stop (`stalled.STOPPED`), with what came back.
"""

from __future__ import annotations

from typing import Any

from langchain.agents.middleware import ModelCallLimitMiddleware, ToolCallLimitMiddleware, hook_config
from langchain_core.messages import AIMessage

from rag_wright.harness.stalled import STOPPED, stopped_with

#: What `STOPPED` says of a tier its cap ended.
CAPPED = "cap"


class ModelCallCap(ModelCallLimitMiddleware):
    """End a tier's invocation after `limit` model calls. `top` is the chat-manager: it hands on what came back since
    the person's latest message; the tiers below, their whole invocation's."""

    def __init__(self, limit: int, *, top: bool = False) -> None:
        super().__init__(run_limit=limit, exit_behavior="end")
        self._top = top

    @hook_config(can_jump_to=["end"])
    def before_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        return _as_a_stop(super().before_model(state, runtime), state, f"model calls ({self.run_limit})", top=self._top)


class ToolCallCap(ToolCallLimitMiddleware):
    """End a tier's invocation at its first tool call past `limit`; none of that turn's calls run. `top` as above."""

    def __init__(self, limit: int, *, top: bool = False) -> None:
        super().__init__(run_limit=limit, exit_behavior="end")
        self._top = top

    @hook_config(can_jump_to=["end"])
    def after_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        return _as_a_stop(super().after_model(state, runtime), state, f"tool calls ({self.run_limit})", top=self._top)


def _as_a_stop(update: dict[str, Any] | None, state: Any, limit: str, *, top: bool) -> dict[str, Any] | None:
    """LangChain's update, its closing AI message replaced when it ends the tier."""
    if not update or update.get("jump_to") != "end":
        return update
    *refused, _closing = update["messages"]
    stop = stopped_with(f"it reached its limit of {limit}", state.get("messages") or [], state, latest=top)
    return {**update, "messages": [*refused, AIMessage(content=stop, additional_kwargs={STOPPED: CAPPED})]}
