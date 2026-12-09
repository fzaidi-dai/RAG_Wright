"""A small product for the harness's tier tests: a case read and a precedent search, held by one worker.

Shared by the tests that drive `build_chat_agent` with a scripted model, shared by every tier, that records what each
call was offered.
"""

from __future__ import annotations

from typing import Any

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from rag_wright.harness import WorkerReport, worker_spec

ASK = "ask_the_user"


class PrecedentSurface:
    """A record read and an operation that interprets, both held by `precedent_worker`."""

    def __init__(self) -> None:
        self.ran: list[str] = []

    def build(self, context: Any, resources: Any, *, only: Any = None) -> list[Any]:
        surface = self

        @tool
        def case_dossier(case: str) -> dict:
            """Read one case's dossier."""
            surface.ran.append("case_dossier")
            return {"case": case, "gsm": 420}

        @tool
        def find_precedents(case: str) -> dict:
            """Find the earlier cases closest to one."""
            surface.ran.append("find_precedents")
            return {"closest": "3204"}

        tools = {"product.case_dossier": case_dossier, "product.find_precedents": find_precedents}
        return [t for name, t in tools.items() if only is None or name in set(only)]

    @property
    def exposed_names(self) -> set[str]:
        return {"product.case_dossier", "product.find_precedents"}


class _Script:
    """The replies in order; an exception in the script is raised by the call that reaches it."""

    def __init__(self, replies: tuple[Any, ...]) -> None:
        self._replies = iter(replies)

    def __iter__(self) -> _Script:
        return self

    def __next__(self) -> AIMessage:
        reply = next(self._replies)
        if isinstance(reply, BaseException):
            raise reply
        return reply


def recording(*replies: Any) -> tuple[Any, list[list[str]]]:
    """A scripted model for every tier, and the tool names it was offered on each call (`[]` for none)."""
    offered: list[list[str]] = []

    class Recording(GenericFakeChatModel):
        def bind_tools(self, tools: Any, **_kwargs: Any) -> Any:
            offered.append(sorted(getattr(t, "name", None) or t.get("name", "") for t in tools))
            return self

        def bind(self, **_kwargs: Any) -> Any:
            offered.append([])
            return self

    return Recording(messages=_Script(replies), disable_streaming=True), offered


def _call(name: str, args: dict, ident: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": ident, "type": "tool_call"}])


def _delegate(brief: str = "Which earlier development is closest to SDF 3146?") -> AIMessage:
    return _call("task", {"description": brief, "subagent_type": "orchestrator"}, "d1")


def precedent_worker(context: Any, resources: Any, ledger: Any = None) -> dict:
    """The worker holding both operations: the chat-manager holds none (ADR-0160) and the orchestrator runs none (PS-84)."""
    return worker_spec("precedent_worker", "Reads case dossiers and finds the earlier cases closest to one.",
                       "You read dossiers and find precedents.", PrecedentSurface().build(context, resources),
                       WorkerReport)


REPORT = AIMessage(content="The closest earlier development to SDF 3146 is SDF 3204; finished GSM 350 against 420.")
