"""D1 by the decision model: the chat-manager's turn is routed before its model is asked to route it (ADR-0146, HD-5).

**The opening call of a turn is the routing decision**, and the harness's own measurement calls D1 a classification
(reasoning off chose what reasoning on chose, in a seventh of the time). So on that call the decider picks among
`ask_the_user`, `delegate` and `reply`, each described by its own description; at the product's D1 threshold
(`RoutingThresholds.d1`, 0.7 by default) or more the route is taken: `ask_the_user` or `delegate` is given to the
model as its one tool to fill in, and `reply` leaves the turn to the model with every tool. Below the threshold its
model routes, with every tool.

**`reply` gives the model every tool, never none** (PS-87, ADR-0160). The chat-manager holds no product tool, and an
`answer` route that took its tools away had a question the record answers answered from the model's own knowledge
(0.78-0.82 on two such questions). Without a reply option at all, a person's "confirm it in one sentence" was routed to
`delegate` and asked again. So `reply` routes nothing: the model may still delegate, and the route's probability is
not recorded as the confidence of what it then chose.

**A delegated message that stands on its own is handed over in the person's own words** (B1, HD-6): the brief is
the opening turn as the harness rendered it, `<viewing>` block included, so nothing is lost or reworded on the way to
the orchestrator. It stands on its own when there are no earlier turns, or when the decider says at the product's B1
threshold (`RoutingThresholds.b1`, 0.6 by default) that it can be understood without them. Otherwise the model writes
the brief, offered the hand-off alone.

Below the threshold, or when the decider is unavailable, the call is exactly what it was. The route and its
probability ride on the reply (`ROUTED`), so the decision ledger records the confidence when that reply settles D1.

**Innermost in the chat-manager's middleware**, so everything that shapes or observes a model call still does: the
dispatch bound has already removed `task` when it is spent, and the decision observer sees a reply built here exactly
as it sees the model's.
"""

from __future__ import annotations

import uuid
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from rag_wright.harness.clarify import ASK_THE_USER, clarification_tool
from rag_wright.harness.decider import ROUTED, Decider
from rag_wright.harness.definition import RoutingThresholds
from rag_wright.harness.seen import run_key

D1_QUESTION = "What should the assistant do with the person's latest message? Pick the one action that serves it."
B1_QUESTION = ("Can the latest message be understood on its own, without the earlier turns? It cannot when it points "
               "back to something only the earlier turns name: 'the second one', 'it', 'those two', 'same for'.")
#: How many earlier text turns B1 is shown; a reference reaches back a turn or two, not a whole conversation.
EARLIER_TURNS = 6
_DELEGATE = "task"
REPLY = ("Reply to the person yourself: a greeting, thanks, a confirmation, or what you can help with. Nothing that "
         "needs data, a search or a check.")


def _name_of(tool: Any) -> str:
    return getattr(tool, "name", None) or (tool.get("name", "") if isinstance(tool, dict) else str(tool))


def _text(message: Any) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    return " ".join(block.get("text", "") for block in content if isinstance(block, dict))


class RouteTheTurn(AgentMiddleware):
    """Routes the chat-manager's opening call of a turn with the decider. `delegating` is what handing the request to
    the orchestrator does (its description) and `orchestrator` its subagent name; `thresholds` is the product's
    `RoutingThresholds`."""

    def __init__(self, decider: Decider, *, delegating: str, orchestrator: str,
                 thresholds: RoutingThresholds, force: bool = False) -> None:
        super().__init__()
        self._decider = decider
        #: Whether a tool offered alone is also forced (`tool_choice`), for a model known to honour it (HD-9).
        self._force = force
        self._thresholds = thresholds
        self._orchestrator = orchestrator
        self._asking = clarification_tool().name
        self._delegating = delegating

    def wrap_model_call(self, request: Any, handler: Any) -> Any:
        return handler(request)  # the decider is asynchronous; a synchronous run routes as before

    async def awrap_model_call(self, request: Any, handler: Any) -> Any:
        latest = _the_persons_latest(request.messages or [])
        if latest is None:
            return await handler(request)  # not an opening call: the turn is already under way
        opening, earlier, resumed = latest
        tools = {_name_of(tool): tool for tool in request.tools or []}
        options = self._options(tools)
        routed = await self._decider.choose(run_key(request), opening, D1_QUESTION, options)
        if routed is None or routed.confidence < self._thresholds.d1:
            return await handler(request)
        stamp = {"choice": routed.choice, "confidence": routed.confidence, **({"resumed": True} if resumed else {})}
        if routed.choice == "reply":
            # Routes nothing: the model has every tool, so the probability is not what it then chose (PS-87).
            return _stamped(await handler(request), {**stamp, "confidence": None})
        if routed.choice == "delegate":
            brief, stamp["brief"] = await self._brief(request, opening, earlier)
            if brief is not None:
                return _stamped(_called(_DELEGATE, {"description": brief, "subagent_type": self._orchestrator}), stamp)
        chosen = tools.get(_DELEGATE if routed.choice == "delegate" else routed.choice)
        if chosen is None:
            return await handler(request)
        forced = {"tool_choice": _name_of(chosen)} if self._force else {}
        return _stamped(await handler(request.override(tools=[chosen], **forced)), stamp)

    async def _brief(self, request: Any, opening: str, before: list) -> tuple[str | None, dict]:
        """The person's opening turn as the brief when it stands on its own (B1), else None for the model to write
        one; with how it was decided, for the ledger."""
        earlier = [m for m in before if isinstance(m, (HumanMessage, AIMessage)) and _text(m).strip()]
        if not earlier:
            return opening, {"by": "verbatim", "self_contained": None}
        yes = await self._decider.yes_no(run_key(request), _transcript(earlier[-EARLIER_TURNS:], opening),
                                         {"self_contained": (B1_QUESTION, "yes")})
        p = None if yes is None else yes["self_contained"]
        if p is not None and p >= self._thresholds.b1:
            return opening, {"by": "verbatim", "self_contained": p}
        return None, {"by": "model", "self_contained": p}

    def _options(self, tools: dict[str, Any]) -> dict[str, str]:
        options = {name: getattr(tool, "description", "") for name, tool in tools.items() if name == self._asking}
        if _DELEGATE in tools:
            options["delegate"] = self._delegating
        options["reply"] = REPLY
        return options


def _the_persons_latest(messages: list) -> tuple[str, list, bool] | None:
    """What the person last said, the turns before it, and whether it was an answer; `None` when the call does not
    open on something the person said.

    **A person's answer to a clarification opens a call too** (PS-80). On a resume it arrives as the result of
    `ask_the_user`, a tool message, so a router reading only human messages never saw it, and the one input most likely
    to change how a turn is handled went unrouted. It is routed as what was asked, the question and the answer
    together; the call after it is under way again, so only that one is.
    """
    if not messages:
        return None
    last = messages[-1]
    if isinstance(last, HumanMessage):
        return _text(last), messages[:-1], False
    if not isinstance(last, ToolMessage) or last.name != ASK_THE_USER:
        return None
    asked = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=None)
    if asked is None:
        return None
    question = next((call["args"].get("question", "") for m in reversed(messages) if isinstance(m, AIMessage)
                     for call in m.tool_calls if call.get("id") == last.tool_call_id), "")
    return (f"{_text(messages[asked])}\n\nAsked: {question}\nAnswered: {_text(last)}",
            messages[:asked], True)


def _called(name: str, args: dict) -> AIMessage:
    """A tool call the router makes itself, with no model call."""
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"routed-{uuid.uuid4().hex}"}])


def _transcript(earlier: list, opening: str) -> str:
    """The earlier turns and the latest message, as B1 was measured on them (HD-2)."""
    turns = "\n".join(f"{'user' if isinstance(m, HumanMessage) else 'assistant'}: {_text(m)}" for m in earlier)
    return f"Earlier turns:\n{turns}\n\nLatest message:\n{opening}"


def _stamped(reply: Any, routed: dict) -> Any:
    """The reply with the route on its AI message, whether the handler returned a message or a model response."""
    messages = getattr(reply, "result", None) or [reply]
    for message in messages:
        if isinstance(message, AIMessage):
            message.response_metadata[ROUTED] = routed
    return reply


class TheFirstBriefIsVerbatim(AgentMiddleware):
    """A run's first message goes to the orchestrator as the person said it, whoever wrote the brief (ADR-0160).

    Told to hand the request over as the person put it, the chat-manager still added to it ("and any relevant ordering
    details like location or lead time"), and the orchestrator dispatched its worker six times for a two-item list,
    chasing details nobody asked for. A first message has no earlier turns to refer back to (B1), so on a call whose
    only human message is the person's opening, every hand-off to the orchestrator carries that message, `<viewing>`
    block included. A later message keeps the brief the model wrote: it may need the earlier turns to stand. So does
    a first message the person has since answered a question about: the brief carries the answer.
    """

    def __init__(self, *, orchestrator: str) -> None:
        super().__init__()
        self._orchestrator = orchestrator

    def wrap_model_call(self, request: Any, handler: Any) -> Any:
        return self._verbatim(request, handler(request))

    async def awrap_model_call(self, request: Any, handler: Any) -> Any:
        return self._verbatim(request, await handler(request))

    def _verbatim(self, request: Any, reply: Any) -> Any:
        messages = request.messages or []
        spoken = [m for m in messages if isinstance(m, HumanMessage)]
        answered = any(isinstance(m, ToolMessage) and m.name == ASK_THE_USER for m in messages)
        if len(spoken) != 1 or answered:  # a later message, or one the person has since answered a question about
            return reply
        opening = _text(spoken[0])
        for message in getattr(reply, "result", None) or [reply]:
            if isinstance(message, AIMessage):
                for call in message.tool_calls:
                    if call.get("name") == _DELEGATE and call["args"].get("subagent_type") == self._orchestrator:
                        call["args"]["description"] = opening
        return reply


class RouteTheBrief(AgentMiddleware):
    """D2 by the decision model: which workers the orchestrator's brief needs (ADR-0146, HD-7).

    On the orchestrator's opening call (its one human message is the brief) the decider asks, for each worker, "does
    this request need it?", the worker's own description as what a yes means. At the product's D2 threshold
    (`RoutingThresholds.d2`, 0.5 by default) the fast paths are taken:

    - **no worker**: the opening call goes to the model without the hand-off, to answer with the tier's own tools;
    - **one worker**: it is dispatched in code with the brief as given, with no model call;
    - **several**: the orchestrator plans as before, writing each worker's brief and sequencing steps that depend on
      one another ("check it; if it fails, find an alternative").

    The decision model's yes per worker is noted on the run's ledger, so each worker's `D2` row carries it: as the
    row's confidence when the decision model decided, as an input when the model did.

    Left out where a run opens at the orchestrator: nothing here asks whether the request is clear, and no tier above has.
    """

    def __init__(self, decider: Decider, *, workers: dict[str, str], ledger: Any, threshold: float) -> None:
        super().__init__()
        self._decider = decider
        self._questions = {name: (f"Does this request need the {name}?", description,
                                  "the request does not need this") for name, description in workers.items()}
        self._ledger = ledger
        self._threshold = threshold

    def wrap_model_call(self, request: Any, handler: Any) -> Any:
        return handler(request)  # the decider is asynchronous; a synchronous run plans as before

    async def awrap_model_call(self, request: Any, handler: Any) -> Any:
        messages = request.messages or []
        tools = [tool for tool in request.tools or [] if _name_of(tool) != _DELEGATE]
        if len(messages) != 1 or not isinstance(messages[0], HumanMessage) or len(tools) == len(request.tools or []):
            return await handler(request)  # not the opening call, or nothing to dispatch with
        run = run_key(request)
        brief = _text(messages[0])
        yes = await self._decider.yes_no(run, brief, self._questions)
        if yes is None:
            return await handler(request)
        chosen = [name for name in self._questions if yes[name] >= self._threshold]
        here = self._ledger.of(run)
        # only a worker the decision model dispatched is its decision; any other is the orchestrator's
        here.routed = {name: {"p": p, "decided": chosen == [name]} for name, p in yes.items()}
        if not chosen:
            here.record("D2", tier="orchestrator", chose="none", confidence=1.0 - max(yes.values(), default=0.0),
                        inputs={"brief": brief, "decision_model_yes": yes})
            return await handler(request.override(tools=tools))
        if len(chosen) == 1:
            return _called(_DELEGATE, {"description": brief, "subagent_type": chosen[0]})
        return await handler(request)
