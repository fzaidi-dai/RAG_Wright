"""A reply that does nothing is asked for once, and then the tier ends with what came back (PS-93).

**Three replies that do nothing, all measured live**, each of which looped a tier until its cap or the run's budget:

- **A call to a tool the model was not offered.** Every bound takes tools away by narrowing what the model is SHOWN,
  and langchain sends every call in the reply to a tool node holding all the tier's tools, so the call still ran. An
  orchestrator past its dispatches, offered no tools, called `write_todos` 22 times, each one run, until its 25-call cap
  was the run's answer. Which provider serves the model changes how often this happens, never whether the call runs.
- **The same call, back with the same result twice running.** A chat-manager called `ls('/')` sixteen times,
  byte-identical, until the budget stopped it. Nothing had changed between them, so a third could only return the same.
  A call whose result changes (a job's status) is not this, and runs every time.
- **No text and no call.** An orchestrator's last reply was reasoning only, and `''` was handed up as its report.

**Each is asked once more, saying what did not happen and that everything that came back stands; a second ends the
tier with what came back**, as a budget stop does. "Stands" is load-bearing: told only that `task` "is not
available", a chat-manager holding the orchestrator's report told the person nothing had been dispatched and the
report was not real. A reply that still calls an offered tool beside a dropped call goes on, without the dropped one.

**Just outside the run budget, on every tier and worker**, so the re-ask is counted and the request seen is the one the
model is given; past its tool share the budget refuses a call itself (`SpendTheRunBudget`).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from rag_wright.harness.withhold import offered_names

#: The signpost a re-asked tier is shown.
STALLED = "reply_did_nothing"


@dataclass(frozen=True)
class _Stall:
    """Why a reply did nothing: what the tier is told on the re-ask, and why it stopped if it does it again."""

    told: str
    stopped: str


class NoStalledReplies(AgentMiddleware):
    """Ask once for a reply that does nothing; end the tier with what came back on the second (PS-93)."""

    def __init__(self, *, tier: str, top: bool) -> None:
        super().__init__()
        self._tier = tier
        #: The chat-manager hands on what came back since the person's latest message; the tiers below, their own.
        self._top = top

    @property
    def name(self) -> str:
        """Distinct per tier, as `create_agent` refuses two middlewares sharing a name."""
        return f"{type(self).__name__}({self._tier})"

    def wrap_model_call(self, request: Any, handler: Any) -> Any:
        response, stall = _read(request, handler(request))
        if stall is None:
            return response
        return self._again(request, *_read(request, handler(_told(request, stall))))

    async def awrap_model_call(self, request: Any, handler: Any) -> Any:
        response, stall = _read(request, await handler(request))
        if stall is None:
            return response
        return self._again(request, *_read(request, await handler(_told(request, stall))))

    def _again(self, request: Any, response: Any, stall: _Stall | None) -> Any:
        """The re-asked reply, or the tier's last word when it did nothing again."""
        if stall is None:
            return response
        return AIMessage(content=stalled_stop(request, stall.stopped, latest=self._top))


def _read(request: Any, response: Any) -> tuple[Any, _Stall | None]:
    """The reply with its calls that cannot do anything dropped, and why it does nothing if nothing is left."""
    offered = offered_names(request)
    earlier = request.messages or []
    calls = [call for message in response.result if isinstance(message, AIMessage) for call in message.tool_calls]
    unoffered = [call for call in calls if call["name"] not in offered]
    repeated = [call for call in calls if call["name"] in offered and _back_the_same_twice(earlier, call)]
    dropped = {id(call) for call in (*unoffered, *repeated)}
    if not dropped:
        if calls or response.structured_response is not None or any(
                m.text.strip() for m in response.result if isinstance(m, AIMessage)):
            return response, None
        return response, _Stall("Your last reply was empty: it had no text and called nothing.",
                                "its replies were empty")
    kept = _without(response, dropped)
    if len(calls) > len(dropped):
        return kept, None
    if unoffered:
        names = _names(unoffered)
        return kept, _Stall(f"The call to {names} in your last reply did not run: it is not available on this call.",
                            f"it kept calling {names}, which it was not offered")
    names = _names(repeated)
    return kept, _Stall(f"The call to {names} in your last reply did not run: you made that exact call twice just "
                        "before it, and it returned the same both times.",
                        f"it kept repeating {names}, which returned the same each time")


def _back_the_same_twice(messages: list, call: dict) -> bool:
    """Whether this exact call was made in each of the tier's last two turns that called anything, and came back the
    same both times: a third can only return it again."""
    turns = [m for m in messages if isinstance(m, AIMessage) and m.tool_calls][-2:]
    if len(turns) < 2:
        return False
    results = {m.tool_call_id: str(m.content) for m in messages if isinstance(m, ToolMessage)}
    same = [[results.get(c.get("id")) for c in turn.tool_calls if _key(c) == _key(call)] for turn in turns]
    return all(same) and same[0][-1] is not None and same[0][-1] == same[1][-1]


def _key(call: dict) -> str:
    return f"{call.get('name')}({json.dumps(call.get('args') or {}, sort_keys=True, default=str)})"


def _names(calls: list[dict]) -> str:
    return ", ".join(f"`{name}`" for name in dict.fromkeys(call["name"] for call in calls))


def _without(response: Any, dropped: set[int]) -> Any:
    """The reply without the calls that cannot do anything: they never reach the tool node."""
    from langchain.agents.middleware.types import ModelResponse

    def kept(message: Any) -> Any:
        if not isinstance(message, AIMessage):
            return message
        return message.model_copy(update={"tool_calls": [c for c in message.tool_calls if id(c) not in dropped]})

    return ModelResponse(result=[kept(m) for m in response.result], structured_response=response.structured_response)


def _told(request: Any, stall: _Stall) -> Any:
    """The same call again, told what did not happen. Added to this call only; the tier's state is not written."""
    told = HumanMessage(content=f"<{STALLED}>{stall.told} Everything your tools returned earlier, above, is real and "
                                f"stands. Reply in text now, from it.</{STALLED}>")
    return request.override(messages=[*(request.messages or []), told])


def stalled_stop(request: Any, why: str, *, latest: bool) -> str:
    """What a tier ends with when its reply did nothing twice: why, and what came back before."""
    from rag_wright.harness.budget import _what_came_back

    answered = frozenset((getattr(request, "state", None) or {}).get("answered_needs") or ())
    came_back = _what_came_back(request.messages or [], latest=latest, answered=answered)
    stopped = f"This tier stops here: {why}, so nothing more could run"
    if not came_back:
        return f"{stopped}, and nothing came back before it did."
    return f"{stopped}. What came back before it did:\n\n" + "\n\n".join(came_back)


def stall_guard(tier: str, *, top: bool = False) -> NoStalledReplies:
    """The guard a tier is built with, just outside its run budget."""
    return NoStalledReplies(tier=tier, top=top)
