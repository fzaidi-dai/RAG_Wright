"""What a run spent, tier by tier, and the run-wide budget each tier is held to (PS-80).

**A product could not see a worker's turns.** `run.state` holds the chat-manager's conversation only, so "how many
calls did that tier take?" was answerable from a trace after the fact and from nothing a test can read. The tally here
is kept per run, keyed by `run_key` as the decision ledger is, and counts each tier: how often it was started, its
model and tool calls, its tokens, and whether the run's budget stopped it.

**The per-invocation caps bound one tier's one invocation, not the run** (`errors.MODEL_CALLS_PER_INVOCATION`): each
dispatch starts afresh, so a run with several dispatches had no bound on its bill at all. `RunBudget` is that bound,
and each tier keeps back a reserve for the tiers above it, so a worker that spends all it may never leaves the
orchestrator and the chat-manager without the calls to compose.

**The budget is per question, the tally per run** (PS-88). A product may keep one `run_id` for a conversation, and a
run-wide budget was then the conversation's: once the first questions spent it, each later turn's hand-off came back
with the budget message. So each tier's share counts from the person's latest message; an answer to a clarification
continues the question it answers. The tally keeps every call of the run, for the bill.

**A model call is counted when it starts, and given back if it fails.** Counted at its reply, calls made together (two
workers dispatched in one turn, a program's batch) each found the last one free and all took it.

**Innermost on every tier**, so it counts the calls that reached the model and the tools that ran: a turn the router
settled without a model call, or a repeat served from the record, costs nothing and is not counted.

**A spend cap reached ends a tier the same way** (MR-7): the call was not sent, so it is given back, and the tier ends
naming the cap and passing on what came back.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from rag_wright.api import SpendCapReached
from rag_wright.harness.batch import ANSWERS
from rag_wright.harness.clarify import ASK_THE_USER
from rag_wright.harness.definition import RunBudget
from rag_wright.harness.dispatch import REFUSED
from rag_wright.harness.nesting import bind_budget, callers_meter
from rag_wright.harness.rules import FILE_TOOLS
from rag_wright.harness.seen import run_key
from rag_wright.harness.stalled import STOPPED, stall_guard
from rag_wright.harness.withhold import unoffered

#: How deep each kind of tier sits, which is how many tiers above it keep a reserve.
CHAT_MANAGER, ORCHESTRATOR, WORKER = 0, 1, 2
#: A tier's own bookkeeping: what these return is not a finding, and passed on reads as a missing tool.
OWN_TOOLS = frozenset({*FILE_TOOLS, "write_todos"})
#: What a nested agent's turn reports it spent (`AgentTurn.spent`), as `TierSpend` names it.
SPENT = ("model_calls", "input_tokens", "output_tokens")


@dataclass
class TierSpend:
    """What one tier spent in one run, every invocation of it together."""

    #: Times the tier was started: the chat-manager per run, the orchestrator and a worker per dispatch.
    invocations: int = 0
    model_calls: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    #: Seconds its programs ran in a sandbox (ADR-0161): the provider bills them, so they are the run's spend.
    sandbox_seconds: float = 0.0
    #: Whether the run's budget stopped this tier (its model calls ended, or its tools were taken away).
    stopped_by_budget: bool = False
    #: The workers (or, from the chat-manager, the orchestrator) this tier dispatched, by name, in order (PS-86).
    dispatched: list[str] = field(default_factory=list)
    #: The dispatches its bound refused, by name: each never ran.
    refused: list[str] = field(default_factory=list)


@dataclass
class RunSpend:
    """One run's spend, by tier name: `chat-manager`, `orchestrator`, or a worker's own name (`worker/member` for
    each member of a worker with a pattern)."""

    tiers: dict[str, TierSpend] = field(default_factory=dict)
    #: The person's messages so far, and the run's model and tool calls when the latest arrived (PS-88).
    asked: int = 0
    question_began: tuple[int, int] = (0, 0)
    #: What each dispatch of a worker with a pattern did (`patterns.PatternRun`), in the order they began (WP-2).
    patterns: list[Any] = field(default_factory=list)
    #: The snapshot each worker's sandbox left, by the worker's name, when the run has no store to name it in.
    snapshots: dict[str, str] = field(default_factory=dict)

    def of(self, tier: str) -> TierSpend:
        return self.tiers.setdefault(tier, TierSpend())

    @property
    def model_calls(self) -> int:
        return sum(tier.model_calls for tier in self.tiers.values())

    @property
    def tool_calls(self) -> int:
        return sum(tier.tool_calls for tier in self.tiers.values())

    def this_question(self) -> tuple[int, int]:
        """The model and tool calls since the person's latest message: what the budget holds each tier to."""
        model_calls, tool_calls = self.question_began
        return self.model_calls - model_calls, self.tool_calls - tool_calls


@dataclass
class WhatTheRunSpent:
    """One tally per run, and one object that holds them all: passed to `build_chat_agent(spent=)` to be read, as the
    decision ledger is. Keyed by `run_key`, so `spent.of(thread_for(context, run.run_id))` is a run's."""

    runs: dict[str, RunSpend] = field(default_factory=dict)

    def of(self, key: str) -> RunSpend:
        return self.runs.setdefault(key, RunSpend())


def _thread(runtime: Any) -> str:
    """The run a `before_agent` hook belongs to: the same thread `run_key` reads off a model request."""
    return str(getattr(getattr(runtime, "execution_info", None), "thread_id", None) or "")


class SpendTheRunBudget(AgentMiddleware):
    """Count this tier's spend into the run's tally, and hold it to the run's budget less its reserve.

    Past its share of model calls a tier's next call is not made: it ends with a message saying so. Past its share
    of tool calls it is called with no tools, so it answers from what it has.
    """

    def __init__(self, spent: WhatTheRunSpent, budget: RunBudget, *, tier: str, depth: int) -> None:
        super().__init__()
        self._spent = spent
        self._tier = tier
        #: The chat-manager sees the person's messages; the tiers below run inside its turn.
        self._top = depth == CHAT_MANAGER
        self._reserve = depth * budget.reserve
        self._model_calls = budget.model_calls - self._reserve
        self._tool_calls = budget.tool_calls - self._reserve

    @property
    def name(self) -> str:
        """Distinct per tier, as `create_agent` refuses two middlewares sharing a name."""
        return f"{type(self).__name__}({self._tier})"

    def before_agent(self, state: Any, runtime: Any) -> None:
        run = self._spent.of(_thread(runtime))
        run.of(self._tier).invocations += 1
        if self._top:
            asked = sum(1 for message in state.get("messages", []) if isinstance(message, HumanMessage))
            if asked > run.asked:
                run.asked, run.question_began = asked, (run.model_calls, run.tool_calls)

    async def abefore_agent(self, state: Any, runtime: Any) -> None:
        self.before_agent(state, runtime)

    def wrap_model_call(self, request: Any, handler: Any) -> Any:
        run, stop = self._held(request)
        if stop is not None:
            return stop
        narrowed = self._within_tools(request, run)
        try:
            response = handler(narrowed)
        except SpendCapReached as reached:
            self._give_back(run, callers_meter())
            return self._last_word(request, _no_money(reached), "spend")
        except BaseException:
            self._give_back(run, callers_meter())
            raise
        self._count(run, response, callers_meter())
        return self._refused(narrowed, request, response)

    async def awrap_model_call(self, request: Any, handler: Any) -> Any:
        run, stop = self._held(request)
        if stop is not None:
            return stop
        narrowed = self._within_tools(request, run)
        try:
            response = await handler(narrowed)
        except SpendCapReached as reached:
            self._give_back(run, callers_meter())
            return self._last_word(request, _no_money(reached), "spend")
        except BaseException:
            self._give_back(run, callers_meter())
            raise
        self._count(run, response, callers_meter())
        return self._refused(narrowed, request, response)

    def wrap_tool_call(self, request: Any, handler: Any) -> Any:
        self._spent.of(run_key(request)).of(self._tier).tool_calls += 1
        try:
            return handler(request)
        except SpendCapReached as reached:
            return _tool_stopped(request, reached)

    async def awrap_tool_call(self, request: Any, handler: Any) -> Any:
        self._spent.of(run_key(request)).of(self._tier).tool_calls += 1
        try:
            return await handler(request)
        except SpendCapReached as reached:
            return _tool_stopped(request, reached)

    def meter(self, run: str) -> "TierMeter":
        """What holds a program's sub-model calls (`llm_query`) to this tier's share of the run's model calls, and
        counts each one as this tier's."""
        return TierMeter(self, run)

    def _held(self, request: Any) -> tuple[RunSpend, AIMessage | None]:
        """This run's tally, its next model call claimed; or the message the tier ends with when its share is spent."""
        run = self._spent.of(run_key(request))
        ran_out = self._claim(run, callers_meter())
        if ran_out is None:
            return run, None
        return run, self._last_word(request, ran_out, "budget")

    def _last_word(self, request: Any, ran_out: str, stopped: str) -> AIMessage:
        """What the tier ends with when a limit is reached: which, and what came back before it."""
        answered = frozenset((getattr(request, "state", None) or {}).get("answered_needs") or ())
        return AIMessage(content=_stopped(ran_out, _what_came_back(request.messages or [], latest=self._top,
                                                                   answered=answered)),
                         additional_kwargs={STOPPED: stopped})

    def _within_tools(self, request: Any, run: RunSpend) -> Any:
        """The request, with no tools once the run's tool calls reach this tier's share."""
        _, tool_calls = run.this_question()
        if tool_calls < self._tool_calls or not request.tools:
            return request
        run.of(self._tier).stopped_by_budget = True
        # a worker's report is unaffected: the framework adds its tools after this, from the response format
        return request.override(tools=[], tool_choice=None)

    def _refused(self, narrowed: Any, request: Any, response: Any) -> Any:
        """The reply, or the tier's last word when it called a tool after its tool share took them all (PS-93).

        A call the model was not offered would still run: langchain's tool node holds every tool the tier has.
        """
        called = unoffered(narrowed, response) if narrowed is not request else []
        if not called:
            return response
        names = ", ".join(f"`{name}`" for name in dict.fromkeys(called))
        _, tool_calls = self._spent.of(run_key(request)).this_question()
        ran_out = (f"This question's budget ran out ({tool_calls} tool calls for this tier), so {names} did not "
                   "run")
        return self._last_word(request, ran_out, "budget")

    def _claim(self, run: RunSpend, caller: Any, *, keep: int = 0) -> str | None:
        """Count this tier's next model call before it is made, or say why it may not be. Nothing awaits between the
        check and the count, so calls made together cannot take the same one.

        In a nested agent the call is also its `caller`'s, claimed from the caller's share (WP-1b); `keep` is what the
        claim must leave there for the nested agent's own tiers above, as the tier's reserve does in its own run."""
        model_calls, _ = run.this_question()
        here = run.of(self._tier)
        if model_calls + keep >= self._model_calls:
            ran_out = f"This question's budget ran out ({model_calls} model calls for this tier)"
        else:
            ran_out = caller.allow(keep=keep + self._reserve) if caller is not None else None
        if ran_out is None:
            here.model_calls += 1
        elif not keep:
            here.stopped_by_budget = True
        return ran_out

    def _give_back(self, run: RunSpend, caller: Any) -> None:
        """A claimed call that failed: it costs the tier nothing, so its retry may be made."""
        run.of(self._tier).model_calls -= 1
        if caller is not None:
            caller.give_back()

    def _count(self, run: RunSpend, response: Any, caller: Any) -> None:
        """The tokens of a claimed call that was answered."""
        _add_tokens(run.of(self._tier), response)
        if caller is not None:
            caller.count(response)


def _no_money(reached: SpendCapReached) -> str:
    return f"A spend cap was reached ({reached})"


def _tool_stopped(request: Any, reached: SpendCapReached) -> ToolMessage:
    """What the model is told of a tool whose own model call would pass a cap: other tools may still work."""
    call = request.tool_call
    return ToolMessage(content=f"{_no_money(reached)}, so `{call['name']}` did not finish. The same call will stop again.",
                       tool_call_id=call["id"], name=call["name"], status="error")


def _add_tokens(spend: TierSpend, response: Any) -> None:
    for message in getattr(response, "result", None) or [response]:
        usage = getattr(message, "usage_metadata", None) or {}
        spend.input_tokens += usage.get("input_tokens", 0)
        spend.output_tokens += usage.get("output_tokens", 0)


class TierMeter:
    """A tier's share of one run, for the model calls made on its behalf: an `rlm` program's sub-calls
    (`rag_wright.api.SubQueries`) and the calls of an agent it invokes (`AgentLimits.meter`). A call past the share is
    refused, not made. Make it where the tier runs: it keeps the meter the tier's own run is under, if any."""

    def __init__(self, budget: SpendTheRunBudget, run: str) -> None:
        self._budget, self._run, self._caller = budget, budget._spent.of(run), callers_meter()
        #: What was counted through this meter, which `settle` does not count again.
        self._counted = TierSpend()

    def left(self) -> int:
        """The model calls the tier may still make."""
        model_calls, _ = self._run.this_question()
        return max(0, self._budget._model_calls - model_calls)

    def allow(self, *, keep: int = 0) -> str | None:
        ran_out = self._budget._claim(self._run, self._caller, keep=keep)
        if ran_out is None:
            self._counted.model_calls += 1
        return ran_out

    def give_back(self) -> None:
        self._budget._give_back(self._run, self._caller)
        self._counted.model_calls -= 1

    def count(self, reply: Any) -> None:
        self._budget._count(self._run, reply, self._caller)
        _add_tokens(self._counted, reply)

    def settle(self, spent: dict[str, int] | None) -> None:
        """Add what an ended agent says it `spent` beyond what was counted here: its tools' own model calls, or all of
        it for an agent that does not claim its calls."""
        here = self._run.of(self._budget._tier)
        for name in SPENT:
            beyond = max(0, (spent or {}).get(name, 0) - getattr(self._counted, name))
            setattr(here, name, getattr(here, name) + beyond)


def _what_came_back(messages: list, *, latest: bool, answered: frozenset[str] = frozenset()) -> list[str]:
    """The tool results a tier has gathered, and the person's answers: in its whole invocation, or since the person's
    latest message.

    **A need the person answered is passed on as its answer** (PS-92): `answered` names the blocked reports
    `BatchTheQuestions` put to the person. Measured live, a stop that passed on the old `blocked` report beside the
    step's later `done` one had the chat-manager tell the person the step still waited on a season they had given.
    """
    if latest:
        opened = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1)
        messages = messages[opened + 1:]
    called = {call.get("id"): call for m in messages if isinstance(m, AIMessage) for call in m.tool_calls}
    came_back = []
    for m in messages:
        if isinstance(m, HumanMessage) and str(m.content).startswith(f"<{ANSWERS}>"):
            came_back.append(str(m.content))
            continue
        # an empty result is not something that came back (PS-93): a stop listed `''` as an orchestrator's report;
        # nor is a refused dispatch (PS-94): listed beside a worker's report, it had that report called an artifact
        if (not isinstance(m, ToolMessage) or m.status == "error" or m.tool_call_id in answered
                or not str(m.content).strip() or (isinstance(m.artifact, dict) and m.artifact.get(REFUSED))):
            continue
        call = called.get(m.tool_call_id) or {}
        name = m.name or call.get("name")
        if name == ASK_THE_USER:
            came_back.append(f"Asked the person {(call.get('args') or {}).get('question', '')!r}; they answered: "
                             f"{m.content}")
        elif name not in OWN_TOOLS:
            came_back.append(str(m.content))
    return came_back


def _stopped(ran_out: str, came_back: list[str]) -> str:
    """What a tier ends with past its share (PS-88): what came back, which the tier above answers from.

    **Measured live, three times**: an orchestrator that stopped with only "stops here with what it has" passed on none
    of it, and the chat-manager, reading no findings, said it had no ticket tool and asked the person for one.
    """
    if not came_back:
        return f"{ran_out} and nothing came back before it did, so it stops here."
    return f"{ran_out}, so it stops here. What came back before it did:\n\n" + "\n\n".join(came_back)


def run_budget(spent: WhatTheRunSpent, definition: Any, *, tier: str, depth: int) -> SpendTheRunBudget:
    """The budget middleware a tier is built with, from the product's `AgentDefinition.budget`."""
    return SpendTheRunBudget(spent, definition.budget, tier=tier, depth=depth)


def budgeted(spec: dict[str, Any], spent: WhatTheRunSpent, budget: RunBudget, *,
             tier: str | None = None) -> dict[str, Any]:
    """A worker's spec with the run's budget innermost, counted under `tier` (the worker's own name), and just outside
    it the guard against a reply that does nothing (PS-93)."""
    tier = tier or spec["name"]
    share = SpendTheRunBudget(spent, budget, tier=tier, depth=WORKER)
    # a nested agent the worker invokes may spend what the worker has left, and its spend is the worker's (ADR-0161)
    return {**spec, "tools": bind_budget(spec.get("tools", []), share),
            "middleware": [*spec.get("middleware", []), stall_guard(tier), share]}
