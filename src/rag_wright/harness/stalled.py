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
- **A call written as text, or one that could not be read (PS-94).** TexWright's person was answered with
  `<tool_call><tool_call>{"function": ...}</tool_call>`, and later with bare `{"tool": ..., "arguments": ...}` JSON, a
  lone `</invoke>` and `<tool_call> <function=NAME> <parameter=NAME>`; nothing ran and the run read as finished. A call
  whose arguments do not parse is kept in `invalid_tool_calls`, which langchain never routes (1.4.2 `factory.py`), so
  that reply has no call and, without text, nothing. Here the tier is told to make the call as a tool call or answer.

**Each is asked once more, saying what did not happen and that everything that came back stands; a second ends the
tier with what came back**, as a budget stop does, and at the top it is not an answer (`RunOutcome`). "Stands" is
load-bearing: told only that `task` "is not available", a chat-manager holding the orchestrator's report told the
person nothing had been dispatched and the report was not real. A reply that still calls an offered tool beside a dropped call goes on, without the dropped one.

**Just outside the run budget, on every tier and worker**, so the re-ask is counted and the request seen is the one the
model is given; past its tool share the budget refuses a call itself (`SpendTheRunBudget`).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from rag_wright.harness.withhold import offered_names

#: The signpost a re-asked tier is shown.
STALLED = "reply_did_nothing"

#: The key a tier's stop carries in `additional_kwargs` (this guard's, the run budget's, or a cap's), so a run that ended on
#: one does not read back as answered.
STOPPED = "rag_wright_stopped"

#: Tool-call markup in a reply's text: the four forms measured live (PS-94) and the tags of the same families. A bare
#: JSON call is a tool's name beside its arguments; data quoted in an answer has neither pair.
_MARKUP = re.compile(
    r"</?tool_call>|<function=[^>\s]+>|<parameter=[^>\s]+>|</?invoke\b|</?function_calls>"
    r'|\{\s*"(?:function|tool|name)"\s*:\s*"[^"]+"\s*,\s*"(?:args|arguments|parameters|input)"\s*:')

_ANSWER = "Reply in text now, from it."
_CALL_OR_ANSWER = "To call a tool, make it as a tool call, never in your text; otherwise reply in text, from it."
#: Measured live: offered no tools, a spent orchestrator told to "make it as a tool call" wrote the call as text again.
_NO_TOOLS = "You have no tools on this call: reply in text, from it."


@dataclass(frozen=True)
class _Stall:
    """Why a reply did nothing: what the tier is told on the re-ask, and why it stopped if it does it again."""

    told: str
    stopped: str
    then: str = _ANSWER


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
        stop = stopped_with(stall.stopped, request.messages or [], getattr(request, "state", None), latest=self._top)
        return AIMessage(content=stop,
                         additional_kwargs={STOPPED: STALLED})


def _read(request: Any, response: Any) -> tuple[Any, _Stall | None]:
    """The reply with its calls that cannot do anything dropped, and why it does nothing if nothing is left."""
    offered = offered_names(request)
    earlier = request.messages or []
    calls = [call for message in response.result if isinstance(message, AIMessage) for call in message.tool_calls]
    unoffered = [call for call in calls if call["name"] not in offered]
    repeated = [call for call in calls if call["name"] in offered and _back_the_same_twice(earlier, call)]
    dropped = {id(call) for call in (*unoffered, *repeated)}
    if not dropped:
        return response, None if calls or response.structured_response is not None else _said(response)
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


def _said(response: Any) -> _Stall | None:
    """Why a reply that calls nothing did nothing: a call that could not be read, a call written as text, or no text."""
    replies = [m for m in response.result if isinstance(m, AIMessage)]
    unreadable = [call for m in replies for call in m.invalid_tool_calls]
    if unreadable:
        names = _names(unreadable)
        why = (unreadable[0].get("error") or "its arguments did not parse")[:200]
        return _Stall(f"The call to {names} in your last reply could not be read ({why}), so it did not run.",
                      f"its calls to {names} could not be read", _CALL_OR_ANSWER)
    text = " ".join(m.text for m in replies).strip()
    if _MARKUP.search(text):
        return _Stall("Your last reply wrote a tool call as text, so it did not run.",
                      "it kept writing tool calls as text", _CALL_OR_ANSWER)
    if text:
        return None
    return _Stall("Your last reply was empty: it had no text and called nothing.", "its replies were empty")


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
    return ", ".join(f"`{name}`" for name in dict.fromkeys(call.get("name") or "a tool" for call in calls))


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
                                f"stands. {stall.then if offered_names(request) else _NO_TOOLS}</{STALLED}>")
    return request.override(messages=[*(request.messages or []), told])


def stopped_with(why: str, messages: list, state: Any, *, latest: bool) -> str:
    """What a tier ends with when it is stopped (its reply did nothing twice, or its cap): why, and what came back."""
    from rag_wright.harness.budget import _what_came_back

    answered = frozenset((state or {}).get("answered_needs") or ())
    came_back = _what_came_back(messages, latest=latest, answered=answered)
    stopped = f"This tier stops here: {why}"
    if not came_back:
        return f"{stopped}, and nothing came back before it did."
    # "stands", as on the re-ask: told "nothing more could run" over a worker's report, a chat-manager called it an
    # artifact (measured live, PS-94)
    return f"{stopped}. What came back before it did is real and stands:\n\n" + "\n\n".join(came_back)


def stall_guard(tier: str, *, top: bool = False) -> NoStalledReplies:
    """The guard a tier is built with, just outside its run budget."""
    return NoStalledReplies(tier=tier, top=top)
