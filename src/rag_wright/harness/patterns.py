"""How a worker's attempts are arranged: a worker declares a pattern, and the engine builds the graph for it (WP-2).

`CodeActing` says how one agent acts; a pattern says which agents attempt the task, and in what order. With `Route` one
member is chosen for each task, and it alone runs. With `Cascade` (WP-4) the first member, the cheap one, tries, and the
second gets the task when that attempt is not accepted. The first may be a `Route` (WP-4b), so one of several cheap
members tries.

**One worker to everything above it.** The orchestrator, its routing, the decisions a run records and the call record
all know the worker by its one name; it returns one report. A **member** is that same worker on another model, or a
specialist with its own prompt and tools. Each is compiled as any worker is (`build_worker`), so its call record, error
policy, caps, grading, code mode and budget are the ones it would have alone.

**The tally names the member**: `worker/member`, so what each spent can be told apart. The member's agent itself keeps
the worker's name, because LangChain puts an agent's name on its messages and sends it back to the provider, and
OpenAI-style APIs refuse a `/` there.

**The choice is a step of the graph, before the member's.** A run that pauses inside the member resumes there, with the
choice already made. A further turn of the same conversation (a worker that is the whole agent) stays with the member
that holds it.

**Every dispatch leaves a record** on the run's tally (`RunSpend.patterns`): who was considered, who ran and why, how it
ended and what it cost.

**It is seen while it runs** (WP-3): a `member` run event says who is working, a `dispatch` event carries the record when
its attempt ends or pauses, and in Langfuse each attempt is a span, `worker/member`, over the member's calls.
"""

from __future__ import annotations

import asyncio
import functools
import inspect
import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, NotRequired, TypedDict

from deepagents.middleware.filesystem import FilesystemState
from langchain_core.callbacks import adispatch_custom_event
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command

from rag_wright.harness.judging import Called, Judge, Judgement, what_was_called
from rag_wright.harness.policy import Refused, RoutePolicy, carried_by
from rag_wright.harness.stalled import STOPPED
from rag_wright.harness.tracing import add_to_span

logger = logging.getLogger(__name__)

#: The event the run's callbacks are told when a member's attempt ends or pauses, with the attempt (AT-2).
ATTEMPT = "rag_wright_attempt"
#: Marks the brief a second member is given: its first turn is not the tier above dispatching the worker again.
MOVED_UP = "rag_wright_moved_up"
#: What `STOPPED` says of a report the last member's check rejected.
NOT_ACCEPTED = "not_accepted"
#: And of a task no member qualified for.
REFUSED = "refused"
#: Characters of tool results a brief repeats: enough to spare most re-reading (MR-2), and a bound on what it costs.
BRIEF_RESULTS = 24_000
#: Characters of one call's arguments a brief shows.
BRIEF_ARGS = 500
#: The model calls a move up needs left in the run's budget: to read, to act and to report.
ENOUGH_CALLS = 3

#: What a judge's calls are tallied under, `worker/judge`.
JUDGE = "judge"

#: Why a member starts a dispatch that brings the answer to its question.
ASKED = "it asked the person"

#: What the decision model is asked when a route has no function of its own.
WHICH_MEMBER = "Which one of these should do this task?"


@dataclass(frozen=True, slots=True)
class RouteTask:
    """What a route's function is given: the task to choose a member for."""

    worker: str
    #: The task as the worker was handed it.
    brief: str
    members: tuple[str, ...]
    #: The run's scope, and the key its tally and records are kept under.
    context: Any
    run: str


@dataclass(frozen=True, slots=True)
class Chosen:
    """A member, and why it was chosen, in words for the record."""

    member: str
    why: str = ""


#: A route's function: the member for a task (its name, or a `Chosen` saying why), `None` for the default, or `Refused`.
Choose = Callable[[RouteTask], "Chosen | Refused | str | None | Awaitable[Chosen | Refused | str | None]"]


class Pattern:
    """How a worker's attempts are arranged: a `Route`, a `Cascade`, a `Vote` or a `BestOf`."""

    __slots__ = ()


@dataclass(frozen=True, slots=True)
class Route(Pattern):
    """Choose one member for each task; only it runs.

    `choose` is the product's function, or a `RoutePolicy`, which chooses by kind of task. Without one, the decision
    model chooses from `when`, what each member is for. The `default` runs whenever there is no usable choice: the
    decision model is unavailable or less sure than `threshold`, or the function declined, failed, or named no member.
    """

    #: `{name: model id, or a worker_spec}`: this worker on that model, or a specialist returning the same report.
    members: Mapping[str, str | dict[str, Any]]
    default: str
    choose: Choose | RoutePolicy | None = None
    when: Mapping[str, str] = field(default_factory=dict)
    threshold: float = 0.5

    def __post_init__(self) -> None:
        if len(self.members) < 2:
            raise ValueError("a route needs at least two members to choose between")
        if self.default not in self.members:
            raise ValueError(f"the default {self.default!r} is not one of the members {sorted(self.members)}")
        refuse_nested(self.members)
        if self.choose is None and set(self.when) != set(self.members):
            raise ValueError("with no `choose`, `when` says what each member is for: name every member in it")
        if not 0.0 <= self.threshold <= 1.0:
            raise ValueError(f"threshold={self.threshold!r} is not a probability")
        if isinstance(self.choose, RoutePolicy):
            self.choose.check_members(self.members)


@dataclass(frozen=True, slots=True)
class Checked:
    """What a cascade's check is given: a finished report, and the task it answers."""

    worker: str
    member: str
    brief: str
    #: The worker's own report type.
    report: Any
    context: Any
    run: str
    #: What its tools returned, an earlier attempt's included: the next member is given those results too.
    evidence: tuple[Called, ...] = ()


#: A cascade's check: why a report is not accepted, or `None` when it is.
Check = Callable[[Checked], "str | None | Awaitable[str | None]"]


@dataclass(frozen=True, slots=True)
class Cascade(Pattern):
    """Try the first member; give the task to the second when that attempt is not accepted. One move at most.

    An attempt is accepted when it reports, its `status` is `done`, and `check`, if there is one, finds nothing wrong.
    One that failed, was stopped, or is blocked moves up. The second member gets a brief written by code (the task, why
    the attempt was not accepted, its report, and its tool calls with what they returned), not its messages. When the
    second is blocked too, its question goes to the person, and the answer to the second member.

    **The first may be a `Route`**, which chooses one of its own members to try: `{"cheap": Route(...), "strong": ...}`.
    The task still moves up at most once, to the second and never to another of the route's. A question the chosen
    member asked a person is answered to that member, whatever the route would choose by then.

    **A report the second member's check rejects is not handed up as good**: the worker ends as one that was stopped,
    saying why and what was reported.
    """

    #: Two of them, in the order they try. `{name: model id, or a worker_spec}`, as a `Route`'s; the first may be a `Route`.
    members: Mapping[str, str | dict[str, Any] | Route]
    #: Why a `done` report is not good enough, or `None`: your function, or a `Judge`. One that raises accepts nothing.
    check: Check | Judge | None = None
    #: `False` sends a blocked first attempt's question straight to the person.
    blocked_moves_up: bool = True
    #: Whether the task may be done twice: a first attempt's changes stand when the second begins. Only the product
    #: knows; undeclared, a worker with tools is warned of once.
    repeat_safe: bool = False

    def __post_init__(self) -> None:
        if len(self.members) != 2:
            raise ValueError("a cascade has two members, the one that tries first and the one it moves up to")
        first, second = self.members.values()
        large = list(self.members)[1]
        if isinstance(second, Route):
            raise ValueError("only a cascade's first member may be a `Route`: a task moves up to one member")
        if isinstance(first, Route) and large in first.members:
            raise ValueError(f"{large!r} names both a member of the route and the one the task moves up to")
        refuse_nested({name: member for name, member in self.members.items() if not isinstance(member, Route)})
        if isinstance(self.check, Judge) and JUDGE in _members(self):
            raise ValueError(f"no member may be named {JUDGE!r}: the judge's calls are tallied under it")


def refuse_nested(members: Mapping[str, Any]) -> None:
    """Refuse a member that is several agents itself."""
    if any(isinstance(member, Pattern) or isinstance(member, dict) and "pattern" in member
           for member in members.values()):
        raise ValueError("a member is one worker: it cannot have a pattern of its own")


def _route_of(pattern: Route | Cascade) -> Route | None:
    """The route that chooses who starts: the pattern itself, or a cascade's first member; `None` when it is fixed."""
    first = pattern if isinstance(pattern, Route) else next(iter(pattern.members.values()))
    return first if isinstance(first, Route) else None


def _members(pattern: Pattern) -> dict[str, str | dict[str, Any]]:
    """Every member that can run, by name, a route's own in its place; a cascade's last is the one it moves up to."""
    return {name: member for key, own in pattern.members.items()
            for name, member in (own.members if isinstance(own, Route) else {key: own}).items()}


@dataclass(slots=True)
class Attempt:
    """One member's try at a task."""

    member: str
    #: The model it ran on; `None` for a model passed in rather than configured.
    model_id: str | None
    why: str
    #: Its report's own `status`; `waiting` for a person; `budget`, `cap` or `reply_did_nothing` when it was stopped;
    #: `no_report`, `failed`, or `running`.
    outcome: str = "running"
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    #: The cost of the calls whose cost is known; `calls_without_cost` counts the others.
    cost_usd: float = 0.0
    calls_without_cost: int = 0
    #: Why a cascade did not accept it; empty when it was accepted, or has not ended.
    not_accepted: str = ""
    #: What a `Judge` found, and what judging cost, which the figures above leave out; `None` when none was asked.
    judged: Judgement | None = None
    #: Its place among the attempts of a `Vote` or a `BestOf`, from 1; 0 in the other patterns.
    number: int = 0


@dataclass(slots=True)
class PatternRun:
    """What one dispatch of a worker with a pattern did."""

    worker: str
    pattern: str
    members: tuple[str, ...]
    attempts: list[Attempt] = field(default_factory=list)
    #: Why no member was given the task; empty when one was.
    refused: str = ""
    #: How a `Vote` or a `BestOf` was settled, and the attempts, by number, whose majority gave the answer.
    settled: str = ""
    agreed: tuple[int, ...] = ()


def check_members(spec: dict[str, Any]) -> None:
    """Refuse a member that returns another report: the tier above is promised one shape. And a vote that compares a
    field the report does not have."""
    for name, member in _members(spec["pattern"]).items():
        if isinstance(member, dict) and member["response_format"] != spec["response_format"]:
            raise ValueError(f"member {name!r} of worker {spec['name']!r} returns another report: every member "
                             "returns the worker's")
    if (same := getattr(spec["pattern"], "same", None)) is not None:
        if unknown := {*same.exact, *same.meaning} - set(report_type_of(spec).model_fields):
            raise ValueError(f"worker {spec['name']!r} compares {sorted(unknown)}, which its report does not have")


def report_type_of(spec: dict[str, Any]) -> Any:
    """The class of a worker's report: its `response_format`, or what a `ToolStrategy` holds."""
    report = spec["response_format"]
    return report if isinstance(report, type) else report.schema  # a class's own `.schema` is a method


def members_of(spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Each member as a worker's spec, under the worker's own name; for a worker with no pattern, itself alone."""
    if "pattern" not in spec:
        return {spec["name"]: spec}
    own = {key: value for key, value in spec.items() if key != "pattern"}
    # a vote's temperature is over the worker's, and a specialist's own over that
    warmth = getattr(spec["pattern"], "temperature", None)
    warmth = {} if warmth is None else {"temperature": warmth}
    return {name: {**own, **warmth, "model_id": member} if isinstance(member, str) else
            {**warmth, **_as_member(member, spec["name"])}
            for name, member in _members(spec["pattern"]).items()}


def _as_member(specialist: dict[str, Any], worker: str) -> dict[str, Any]:
    """A specialist's spec under the worker's name, its decisions recorded under it too."""
    from rag_wright.harness.decisions import RecordTheDecisions

    return {**specialist, "name": worker,
            "middleware": [m.under(worker) if isinstance(m, RecordTheDecisions) else m
                           for m in specialist["middleware"]]}


class _Asked(TypedDict):
    messages: list
    files: NotRequired[dict]


class _State(FilesystemState):
    #: The member that has the task and why, and the index of the dispatch's record in the run's tally.
    member: NotRequired[str]
    why: NotRequired[str]
    record: NotRequired[int]
    #: The kind of task a policy found it to be, which a move up is checked against.
    kind: NotRequired[str | None]
    #: What a cascade's second member is given in place of the task; empty for the first.
    handed: NotRequired[str]
    #: What an earlier attempt's tools returned, for a judge.
    seen: NotRequired[list[dict[str, Any]]]


class _Answered(FilesystemState):
    """What the worker hands back, as an ordinary worker's graph does."""


def build_pattern(spec: dict[str, Any], *, build: Callable[[dict[str, Any], str], Any], spent: Any, budget: Any,
                  decider: Any, model_id: str | None, context_schema: Any) -> Any:
    """The graph of a worker with a pattern.

    `build(member_spec, tally_name)` compiles one member as the tier above compiles a plain worker. `model_id` is the
    product's, for a member with none of its own; `spent`, the run's tally, and `budget`, what the run is held to.
    """
    if not isinstance(spec["pattern"], Route | Cascade):
        from rag_wright.harness.voting import build_several

        return build_several(spec, build=build, spent=spent, budget=budget, decider=decider, model_id=model_id,
                             context_schema=context_schema)
    worker, pattern = spec["name"], spec["pattern"]
    pattern_name = type(pattern).__name__.lower()
    specs = members_of(spec)
    names, route = tuple(specs), _route_of(pattern)
    #: Who a cascade moves up to.
    large = names[-1]
    agents = {name: build(member, f"{worker}/{name}") for name, member in specs.items()}
    if isinstance(pattern, Cascade) and not pattern.repeat_safe and any(member["tools"] for member in specs.values()):
        _warn_it_may_repeat(worker, "Cascade")
    judge = pattern.check if isinstance(pattern, Cascade) and isinstance(pattern.check, Judge) else None
    if judge is not None and judge.model_id in {member.get("model_id") or model_id for member in specs.values()}:
        _warn_it_judges_itself(worker, judge.model_id)

    policy = route.choose if route is not None and isinstance(route.choose, RoutePolicy) else None
    profiles = {name: _profile_of(member.get("model_id") or model_id) for name, member in specs.items()}

    def unfit(member: str, kind: str | None, state: _State) -> str:
        """Why the policy says this member cannot take the task; empty when it can, or there is no policy."""
        return "" if policy is None else policy.unfit(kind, carried_by(state["messages"]), member, profiles[member])

    async def no_money(member: str, state: _State) -> str:
        """Why the member's next call would pass a spend cap; empty when it has room, or there are no caps."""
        from rag_wright.api import no_room_for

        used = specs[member].get("model_id") or model_id
        return f"{member}: {why}" if used and (why := await asyncio.to_thread(no_room_for, used, state["messages"])) else ""

    async def by_policy(state: _State, task: RouteTask) -> tuple[Chosen | Refused, str | None]:
        """The policy's choice, or, in a cascade, the stronger member when no cheap one qualifies; and the kind."""
        kind, told = await policy.kind_for(task, decider, route.threshold)
        cheap = {name: profiles[name] for name in route.members}
        broke = dict(zip(cheap, await asyncio.gather(*(no_money(name, state) for name in cheap)), strict=True))
        member, passed = policy.first_fit(kind, carried_by(state["messages"]), cheap, route.default, broke)
        if member is None and isinstance(pattern, Cascade):
            why = unfit(large, kind, state) or await no_money(large, state)
            member, passed = None if why else large, "; ".join(filter(None, (passed, why)))
        if member is None and policy.when_none_fits == "refuse":
            return Refused(f"{told}, and none qualifies: {passed}"), kind
        if member is None:
            return Chosen(route.default, f"the default, though none qualifies: {told}; {passed}"), kind
        return Chosen(member, "; ".join(filter(None, (told, passed)))), kind

    async def choose(state: _State, runtime: Runtime) -> Command:
        kind = state.get("kind")
        run = _run_of(runtime)
        records = spent.of(run).patterns
        task = RouteTask(worker, _brief(state), tuple(route.members), runtime.context, run) if route is not None else None
        holder = state.get("member")
        # a later message may bring what the member holding the conversation cannot take
        if holder and not unfit(holder, kind, state):
            chosen = Chosen(holder, "it holds this conversation")
        elif asker := _owed_an_answer(records, worker):
            chosen = Chosen(asker, ASKED)
            if policy is not None:  # the member is settled; a move up is still checked against the kind
                kind, _told = await policy.kind_for(task, decider, route.threshold)
        elif route is None:
            chosen = Chosen(names[0], "it tries first")
        elif policy is not None:
            chosen, kind = await by_policy(state, task)
        else:
            chosen = await _choose(route, task, decider)
        records.append(record := PatternRun(worker, pattern_name, names))
        if isinstance(chosen, Refused):
            record.refused = chosen.why
            runtime.stream_writer({"dispatch": asdict(record)})
            return Command(goto=END, update={"messages": [_refusal(chosen.why)], "structured_response": None})
        return Command(goto="attempt", update={"member": chosen.member, "why": chosen.why, "record": len(records) - 1,
                                               "handed": "", "seen": [], "kind": kind})

    async def attempt(state: _State, runtime: Runtime) -> dict[str, Any] | Command:
        name, run = state["member"], _run_of(runtime)
        records = spent.of(run).patterns
        # a resume in another process starts with a fresh tally, which does not have the dispatch's record
        record = records[state["record"]] if state["record"] < len(records) else None
        if record is None:
            records.append(record := PatternRun(worker, pattern_name, names))
        if not record.attempts or record.attempts[-1].member != name:  # else a resume of the same attempt
            record.attempts.append(Attempt(name, specs[name].get("model_id") or model_id, state["why"]))
        tried = record.attempts[-1]
        about = {"worker": worker, "member": name, "model_id": tried.model_id, "why": tried.why}
        runtime.stream_writer({"member": about, "namespace": runtime.execution_info.checkpoint_ns})
        given = _given(state)
        #: The attempt's state as last seen, which a failure leaves nothing else of.
        reached: dict[str, Any] = {}
        failed: Exception | None = None
        try:
            try:
                await _run(agents[name], given, tried, about, reached, report_type_of(spec))
            except GraphBubbleUp:
                raise
            except Exception as error:
                if not isinstance(pattern, Cascade):
                    raise
                failed = error
            if isinstance(pattern, Cascade):
                # a second member's conversation repeats what the first was given, so only its own calls are added
                earlier = [Called(**one) for one in state.get("seen") or ()]
                evidence = (*earlier, *_called(reached, since=len(given["messages"]) if state.get("handed") else 0))
                tried.not_accepted = await _why_not(pattern, tried, failed, Checked(
                    worker, name, _brief(state), reached.get("structured_response"), runtime.context, run, evidence),
                    decider, _meter(spent, budget, f"{worker}/{JUDGE}", run))
                if tried.not_accepted and name != large:
                    if why := unfit(large, state.get("kind"), state) or await no_money(large, state):
                        tried.not_accepted += f"; it does not move up: {why}"
                    elif _calls_left(spent, budget, f"{worker}/{large}", run) >= ENOUGH_CALLS:
                        return Command(goto="attempt", update={**_moving_up(state, name, large, tried, given, reached),
                                                               "seen": [asdict(call) for call in evidence] if pattern.check else []})
                    else:
                        tried.not_accepted += "; the run's budget has too little left to move up"
        finally:
            runtime.stream_writer({"dispatch": asdict(record)})
            await adispatch_custom_event(ATTEMPT, {"pattern": pattern_name, **asdict(tried)})
        if failed is not None:
            raise failed
        if tried.not_accepted and tried.outcome == "done":
            return not_completed(_handed_up(reached, state), tried.not_accepted, [reached["structured_response"]])
        return _handed_up(reached, state)

    graph = StateGraph(_State, context_schema=context_schema, input_schema=_Asked, output_schema=_Answered)
    graph.add_node("choose", choose, destinations=("attempt", END))
    graph.add_node("attempt", attempt, destinations=("attempt", END))
    graph.add_edge(START, "choose")
    return graph.compile(name=worker)


# --- the cascade ----------------------------------------------------------------------------------------------------


@functools.cache
def _warn_it_judges_itself(worker: str, model_id: str | None) -> None:
    """Said once a process, however many runs build the worker."""
    logger.warning("worker %s: its judge is asked on %s, which one of its members runs on too. A model tends to miss its own "
                   "mistakes: give the `Judge` another `model_id`.", worker, model_id)


@functools.cache
def _warn_it_may_repeat(worker: str, pattern: str) -> None:
    """Said once a process, however many runs build the worker."""
    logger.warning(
        "worker %s has a %s and tools, and does not say `repeat_safe=True`: its task may be done more than once. Changes "
        "that can be repeated are not enough: two attempts may write different values, and the change of one whose "
        "answer is not used stands. Declare `repeat_safe=True` if that is safe, or let the worker report and a later "
        "step write.", worker, pattern)


def _owed_an_answer(records: list[PatternRun], worker: str) -> str | None:
    """The member that asked a person a question this dispatch brings the answer to, or `None`.

    Nothing ties a new dispatch to the question, so each question is owed one dispatch that starts at the member that
    asked it. In another process the tally is fresh, and the dispatch starts as any other."""
    mine = [record.attempts for record in records if record.worker == worker and record.attempts]
    # one not accepted moved up instead of asking
    owed = [attempts[-1].member for attempts in mine
            if attempts[-1].outcome == "blocked" and not attempts[-1].not_accepted]
    for attempts in mine:
        if attempts[0].why == ASKED and attempts[0].member in owed:
            owed.remove(attempts[0].member)
    return owed[0] if owed else None


async def _why_not(cascade: Cascade, tried: Attempt, failed: Exception | None, answer: Checked, decider: Any,
                   meter: Any) -> str:
    """Why this attempt is not accepted, or an empty string."""
    if failed is not None:
        return f"it failed ({type(failed).__name__})"
    if answer.report is None:
        return {"budget": "it was stopped: the run's budget ran out", "cap": "it was stopped: it used all its calls",
                "spend": "it was stopped: a spend cap was reached",
                }.get(tried.outcome, "it ended without a report")
    if tried.outcome != "done":
        # the last member's goes to the tier above as it is, and a blocked one's question to the person
        last = answer.member == list(cascade.members)[-1]
        if last or (tried.outcome == "blocked" and not cascade.blocked_moves_up):
            return ""
        return f"it was {tried.outcome}: {getattr(answer.report, 'need', '') or 'it did not say why'}"
    if cascade.check is None:
        return ""
    try:
        if isinstance(cascade.check, Judge):
            tried.judged = await cascade.check.judge(answer, decider=decider, meter=meter)
            why = tried.judged.why
        else:
            why = cascade.check(answer)
            if inspect.isawaitable(why):
                why = await why
    except Exception as error:  # noqa: BLE001 - an answer nobody could check is not known to be good
        logger.warning("cascade_check_failed worker=%s", answer.worker, exc_info=True)
        why = f"the check itself failed ({type(error).__name__})"
    return f"its report did not pass the check: {why}" if why else ""


def _meter(spent: Any, budget: Any, tier: str, run: str) -> Any:
    """What holds calls made for `tier` to a worker's share of the run's budget."""
    from rag_wright.harness.budget import WORKER, SpendTheRunBudget

    return SpendTheRunBudget(spent, budget, tier=tier, depth=WORKER).meter(run)


def _calls_left(spent: Any, budget: Any, tier: str, run: str) -> int:
    """The model calls a worker may still make in this run, and, in a nested agent, out of its caller's share."""
    from rag_wright.harness.budget import WORKER
    from rag_wright.harness.nesting import callers_meter

    own = _meter(spent, budget, tier, run).left()
    caller = callers_meter()
    return own if caller is None else min(own, caller.left() - WORKER * budget.reserve)


def _moving_up(state: _State, small: str, large: str, tried: Attempt, given: dict[str, Any],
               reached: dict[str, Any]) -> dict[str, Any]:
    """The state the second member starts from: a brief, and the first's files, where its large results are kept."""
    own = reached.get("messages", [])[len(given["messages"]):]
    brief = brief_after(_brief(state), tried.not_accepted, reached.get("structured_response"), own)
    files = {"files": reached["files"]} if reached.get("files") else {}
    # in words of the engine's own: `why` is told to Langfuse, whatever is captured there, and a report is content
    ended = "its report was rejected" if tried.outcome == "done" else tried.outcome
    return {"member": large, "why": f"moved up from {small}: {ended}", "handed": brief, **files}


def brief_after(task: str, why: str, report: Any, messages: list) -> str:
    """What the second member is told of a first attempt, from its record alone: no model writes it.

    Its tool calls are all listed, with what they returned while that fits: without the results the second reads
    everything again and costs more than starting afresh (MR-2), and a call may have changed something."""
    from rag_wright.harness.budget import OWN_TOOLS

    returned = {m.tool_call_id: str(m.content) for m in messages if isinstance(m, ToolMessage)}
    own = OWN_TOOLS | {type(report).__name__}
    lines, room = [], BRIEF_RESULTS
    for call in (call for m in messages if isinstance(m, AIMessage) for call in m.tool_calls if call["name"] not in own):
        result = returned.get(call["id"], "it did not return")
        if len(result) > room:
            result = "(too long to repeat here: call it again if you need it)"
        else:
            room -= len(result)
        lines.append(f"- {call['name']}({json.dumps(call['args'], default=str)[:BRIEF_ARGS]}) -> {result}")
    return "\n\n".join(filter(None, [
        task,
        f"<earlier_attempt>\nAnother agent tried this task and its attempt was not accepted: {why}.",
        report is not None and f"Its report, which may be wrong: {_as_json(report)}",
        "What it called, and what came back. Anything these calls changed is still changed.\n" + "\n".join(lines)
        if lines else "It called no tool.",
        "Do the task yourself. Use what these results show without asking for them again, correct what the attempt got "
        "wrong, and do not repeat a change that is right as it stands.\n</earlier_attempt>"]))


def _called(reached: dict[str, Any], *, since: int = 0) -> list[Called]:
    """What tools returned in the member's conversation, `since` a message in it, without its bookkeeping and report."""
    from rag_wright.harness.budget import OWN_TOOLS

    report = type(reached.get("structured_response")).__name__
    return what_was_called(reached.get("messages", [])[since:], but=OWN_TOOLS | {report})


def _as_json(report: Any) -> str:
    return report.model_dump_json() if hasattr(report, "model_dump_json") else json.dumps(report, default=str)


def not_completed(reached: dict[str, Any], why: str, reports: list[Any]) -> dict[str, Any]:
    """A member's state with `reports`, which nobody may rely on, told as a stop and never as an answer."""
    said = AIMessage(content=f"This task was not completed: {why}. What was reported, not to be relied on: "
                             f"{'; '.join(map(_as_json, reports))}", additional_kwargs={STOPPED: NOT_ACCEPTED})
    return {**reached, "messages": [*reached["messages"], said], "structured_response": None}


def _given(state: _State) -> dict[str, Any]:
    """What the member is given: the conversation, its latest message replaced by the brief on a move up."""
    given = {key: state[key] for key in ("messages", "files") if key in state}
    if state.get("handed"):
        latest = max(i for i, m in enumerate(given["messages"]) if isinstance(m, HumanMessage))
        given["messages"] = [*given["messages"][:latest],
                             HumanMessage(state["handed"], id=MOVED_UP, additional_kwargs={MOVED_UP: True})]
    return given


def _handed_up(reached: dict[str, Any], state: _State) -> dict[str, Any]:
    """The member's result as the worker's: without the brief, which is not the person's message."""
    return {**reached, "messages": [m for m in reached["messages"] if m.id != MOVED_UP]} if state.get("handed") else reached


def _refusal(why: str) -> AIMessage:
    """What a worker that ran no member says: a stop, never an answer."""
    return AIMessage(content=f"This task was not started: {why}. Asking again the same way will be refused again.",
                     additional_kwargs={STOPPED: REFUSED})


def _profile_of(model_id: str | None) -> Any:
    from rag_wright.api import profile_for

    return profile_for(model_id) if model_id else None


async def _choose(route: Route, task: RouteTask, decider: Any) -> Chosen | Refused:
    """The member for `task`: the function's, or the decision model's, or the default with the reason it runs."""
    if route.choose is None:
        routed = await decider.choose(task.run, task.brief, WHICH_MEMBER, route.when)
        if routed is None:
            return Chosen(route.default, "the default: the decision model was unavailable")
        if routed.confidence < route.threshold:
            return Chosen(route.default, f"the default: the decision model chose {routed.choice} at only "
                                         f"{routed.confidence:.2f}")
        return Chosen(routed.choice, f"the decision model chose it at {routed.confidence:.2f}")
    try:
        chosen = route.choose(task)
        if inspect.isawaitable(chosen):
            chosen = await chosen
    except Exception as error:  # noqa: BLE001 - a choice that fails is no choice: the task is still done
        logger.warning("route_choice_failed worker=%s", task.worker, exc_info=True)
        return Chosen(route.default, f"the default: choosing failed ({type(error).__name__})")
    if chosen is None:
        return Chosen(route.default, "the default: no member was chosen")
    if isinstance(chosen, Refused):
        return chosen
    chosen = chosen if isinstance(chosen, Chosen) else Chosen(chosen, "chosen by the product's function")
    if chosen.member not in route.members:
        logger.warning("route_chose_no_member worker=%s chose=%r members=%s", task.worker, chosen.member, task.members)
        return Chosen(route.default, f"the default: {chosen.member!r} is not a member")
    return chosen


async def _run(agent: Any, given: dict[str, Any], attempt: Attempt, about: dict[str, Any],
               reached: dict[str, Any], report_type: Any) -> None:
    """The member run on what it is `given`, its state kept in `reached` as it goes, and its outcome and what it spent
    added to `attempt` (a resume adds to the same one)."""
    from rag_wright.api import measure_usage, traced_item

    paused: GraphBubbleUp | None = None
    with traced_item(f"{about['worker']}/{attempt.member}", metadata=about) as span, measure_usage() as usage:
        try:
            async for state in agent.astream(given, stream_mode="values"):
                reached.update(state)
            if isinstance(report := reached.get("structured_response"), dict):
                # an attempt that had finished when another paused is entered again, and ends at once on what the
                # checkpoint kept, which does not have the product's own types
                reached["structured_response"] = report_type.model_validate(report, by_name=True)
            attempt.outcome = _outcome(reached)
        except GraphBubbleUp as pause:
            attempt.outcome, paused = "waiting", pause
        except BaseException:
            attempt.outcome = "failed"
            raise
        finally:
            attempt.model_calls += usage.calls
            attempt.input_tokens += usage.input_tokens
            attempt.output_tokens += usage.output_tokens
            attempt.cost_usd += usage.cost_usd
            attempt.calls_without_cost += usage.calls_without_cost
            # this segment's own spend, not the attempt's: a resume is another trace, with a span of its own
            add_to_span(span, outcome=attempt.outcome, model_calls=usage.calls, cost_usd=usage.cost_usd,
                        calls_without_cost=usage.calls_without_cost)
    if paused is not None:
        raise paused  # outside the span, which would record a question for a person as an error


def _outcome(result: dict[str, Any]) -> str:
    """How an attempt that came back ended: its report's status, or what stopped it."""
    report = result.get("structured_response")
    if report is not None:
        return str(getattr(report, "status", "done"))
    last = result["messages"][-1]
    return str((getattr(last, "additional_kwargs", None) or {}).get(STOPPED, "no_report"))


def _brief(state: _State) -> str:
    return next((str(m.text) for m in reversed(state["messages"]) if isinstance(m, HumanMessage)), "")


def _run_of(runtime: Any) -> str:
    """The run's key, as its tiers' budgets read it."""
    from rag_wright.harness.budget import _thread

    return _thread(runtime)
