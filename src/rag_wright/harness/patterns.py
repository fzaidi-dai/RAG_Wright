"""How a worker's attempts are arranged: a worker declares a pattern, and the engine builds the graph for it (WP-2).

`CodeActing` says how one agent acts; a pattern says which agents attempt the task, and in what order. With `Route` one
member is chosen for each task, and it alone runs. With `Cascade` (WP-4) the first member, the cheap one, tries, and the
next gets the task when that attempt is not accepted, after as many tries as the product gives each (WP-9). The first may
be a `Route` (WP-4b), so one of several cheap members tries.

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
import operator
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import asdict, dataclass, field, replace
from typing import Annotated, Any, NotRequired, TypedDict

from deepagents.middleware.filesystem import FilesystemState
from langchain_core.callbacks import adispatch_custom_event
from langchain_core.messages import AIMessage, HumanMessage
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
#: Marks what a cascade itself says to a member, the brief or why its report was rejected: neither is the person's message,
#: nor the tier above dispatching the worker again.
MOVED_UP = "rag_wright_moved_up"
#: What `STOPPED` says of a report that was rejected, with nobody left to try.
NOT_ACCEPTED = "not_accepted"
#: And of a task no member qualified for.
REFUSED = "refused"
#: How what is said of a task nobody completed begins.
NOT_COMPLETED = "This task was not completed: "
#: How the reason of a report the check rejected begins.
REJECTED = "its report did not pass the check: "
#: Characters of tool results a brief repeats: enough to spare most re-reading (MR-2), and a bound on what it costs.
BRIEF_RESULTS = 24_000
#: Characters of one call's arguments a brief shows.
BRIEF_ARGS = 500
#: The model calls a move up needs left in the run's budget: to read, to act and to report.
ENOUGH_CALLS = 3

#: What a judge's calls are tallied under, `worker/judge`.
JUDGE = "judge"
#: What the calls that compare two answers are tallied under, `worker/same`.
SAME = "same"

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
    """Try the first member; give the task to the next when its attempt is not accepted, until one is or none is left.

    An attempt is accepted when it reports, its `status` is `done`, and `check`, if there is one, finds nothing wrong.
    One that failed, was stopped, or is blocked moves up. The next member gets a brief written by code (the task, why no
    attempt so far was accepted, the last report, and every tool call with what it returned), not their messages. When the
    last is blocked too, its question goes to the person, and the answer to that member.

    **With `tries` a member whose report is rejected tries again first**, in its own conversation, with what the check said.
    One that reports the same again moves up at once. `{"a": model}` with `tries=3` is one agent whose work is checked.

    **The first may be a `Route`**, which chooses one of its own members to try: `{"cheap": Route(...), "strong": ...}`.
    The task moves up past the route's other members. A question the chosen member asked a person is answered to that
    member, whatever the route would choose by then. **Or a `Vote`**, whose members all try: `{"cheap": Vote(...), ...}`.
    With no majority the task moves up. So does an answer they agree on that `check` rejects, since a mistake they all make
    wins the vote. A vote is one try, and is not held again.

    **A report nobody accepted is not handed up as good**: the worker ends as one that was stopped, saying why and what
    came closest. It ends early when the judge cannot be asked, and when two members in turn leave it unable to tell:
    another attempt would not change that.
    """

    #: In the order they try, the cheapest first. `{name: model id, or a worker_spec}`, as a `Route`'s; the first may be a
    #: `Route` or a `Vote`. One is enough with `tries`.
    members: Mapping[str, str | dict[str, Any] | Pattern]
    #: Why a `done` report is not good enough, or `None`: your function, or a `Judge`. One that raises accepts nothing.
    check: Check | Judge | None = None
    #: `False` sends a blocked first attempt's question straight to the person.
    blocked_moves_up: bool = True
    #: Whether the task may be done more than once: an attempt's changes stand when the next begins. Only the product
    #: knows; undeclared, a worker with tools is warned of once.
    repeat_safe: bool = False
    #: How often each member may try, while its report is rejected.
    tries: int = 1
    #: The most attempts in all; each member's `tries` unless set. Every member still to come keeps one of them.
    max_tries: int | None = None

    def __post_init__(self) -> None:
        first, *later = self.members.values()
        if self.tries < 1:
            raise ValueError(f"tries={self.tries!r}: each member makes at least one attempt")
        if not later and self.tries == 1:
            raise ValueError("a cascade needs two members, the one that tries first and the one it moves up to, or `tries`")
        if self.tries > 1 and self.check is None:
            raise ValueError("a member tries again when its report is rejected: give the cascade a `check`")
        if self.max_tries is not None and self.max_tries < len(self.members):
            raise ValueError(f"max_tries={self.max_tries!r} leaves some of {len(self.members)} members without a try")
        if any(_leads(member) for member in later):
            raise ValueError("only a cascade's first member may be a `Route` or a `Vote`: a task moves up to one member")
        if _leads(first):
            if not later:
                raise ValueError("a `Route` or a `Vote` tries first in a cascade: name the member the task moves up to")
            if taken := set(first.members) & set(self.members):
                raise ValueError(f"{sorted(taken)[0]!r} names both a member of the first and one the task moves up to")
        refuse_nested({name: member for name, member in self.members.items() if not _leads(member)})
        if _vote_of(self) is not None and SAME in self.members:
            raise ValueError(f"no member may be named {SAME!r}: the vote's comparisons are tallied under it")
        if isinstance(self.check, Judge) and JUDGE in _members(self):
            raise ValueError(f"no member may be named {JUDGE!r}: the judge's calls are tallied under it")

    @property
    def most(self) -> int:
        """The most attempts it makes."""
        return self.max_tries or len(self.members) * self.tries


def refuse_nested(members: Mapping[str, Any]) -> None:
    """Refuse a member that is several agents itself."""
    if any(isinstance(member, Pattern) or isinstance(member, dict) and "pattern" in member
           for member in members.values()):
        raise ValueError("a member is one worker: it cannot have a pattern of its own")


def _leads(member: Any) -> bool:
    """Whether it is a pattern a cascade may begin with."""
    from rag_wright.harness.voting import Vote

    return isinstance(member, Route | Vote)


def _vote_of(pattern: Pattern) -> Any:
    """The vote a cascade begins with, or `None`."""
    from rag_wright.harness.voting import Vote

    first = next(iter(pattern.members.values()))
    return first if isinstance(pattern, Cascade) and isinstance(first, Vote) else None


def _route_of(pattern: Route | Cascade) -> Route | None:
    """The route that chooses who starts: the pattern itself, or a cascade's first member; `None` when it is fixed."""
    first = pattern if isinstance(pattern, Route) else next(iter(pattern.members.values()))
    return first if isinstance(first, Route) else None


def _members(pattern: Pattern) -> dict[str, str | dict[str, Any]]:
    """Every member that can run, by name, those of a route or a vote in its place."""
    return {name: member for key, own in pattern.members.items()
            for name, member in (own.members if isinstance(own, Pattern) else {key: own}).items()}


@dataclass(slots=True)
class Attempt:
    """One member's try at a task."""

    member: str
    #: The model it ran on; `None` for a model passed in rather than configured, and for a vote, whose own record has them.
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
    #: Its place among the dispatch's attempts, from 1.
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
    #: How a `Vote` or a `BestOf` was settled, or what a cascade nobody passed suggests; and the attempts, by number, whose
    #: majority gave the answer.
    settled: str = ""
    agreed: tuple[int, ...] = ()
    #: For a vote a cascade began with, the cascade's name for it. What its attempts cost is in that attempt of the
    #: cascade's record too: count one or the other.
    within: str = ""


def check_members(spec: dict[str, Any]) -> None:
    """Refuse a member that returns another report: the tier above is promised one shape. And a vote that compares a
    field the report does not have."""
    for name, member in _members(spec["pattern"]).items():
        if isinstance(member, dict) and member["response_format"] != spec["response_format"]:
            raise ValueError(f"member {name!r} of worker {spec['name']!r} returns another report: every member "
                             "returns the worker's")
    if (same := getattr(_vote_of(spec["pattern"]) or spec["pattern"], "same", None)) is not None:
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


class _Rejected(TypedDict):
    """A report that was not accepted."""

    number: int
    #: How many of a judge's criteria it met.
    met: int
    #: As JSON: a product's own type does not come back from a checkpoint under an orchestrator.
    report: str
    why: str


class _SoFar(TypedDict):
    #: Which attempt this is of the dispatch, and of this member; both from 1.
    number: int
    nth: int
    #: The conversation this attempt is given in place of the worker's own.
    given: NotRequired[list]
    #: What the earlier attempts' tools returned, and why each attempt was not accepted.
    calls: NotRequired[list[dict[str, Any]]]
    whys: NotRequired[list[str]]
    #: This member's own last report, whether it only repeated the one before, and the best rejected so far.
    report: NotRequired[str]
    same_again: NotRequired[bool]
    closest: NotRequired[_Rejected]
    #: What the judge could not tell of the member before.
    undecided: NotRequired[list[str]]


class _State(FilesystemState):
    #: The member that has the task and why, and the index of the dispatch's record in the run's tally.
    member: NotRequired[str]
    why: NotRequired[str]
    record: NotRequired[int]
    #: The kind of task a policy found it to be, which a move up is checked against.
    kind: NotRequired[str | None]
    #: Which attempt this is, and in a cascade what the earlier ones left.
    so_far: NotRequired[_SoFar]


class _Answered(FilesystemState):
    """What the worker hands back, as an ordinary worker's graph does."""


class _Voted(_Answered):
    """What a vote hands to the cascade it begins."""

    #: What all its attempts' tools returned, and not only those of the answer it gives.
    called: Annotated[list[dict[str, Any]], operator.add]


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
    route, vote, report_type = _route_of(pattern), _vote_of(pattern), report_type_of(spec)
    names = tuple(pattern.members) if vote is not None else tuple(specs)
    agents = {name: build(specs[name], f"{worker}/{name}") for name in names if name in specs}
    if vote is not None:
        from rag_wright.harness.voting import build_several

        safe = replace(vote, repeat_safe=True)  # what may be repeated is the cascade's to say
        agents[names[0]] = build_several({**spec, "pattern": safe}, build=build, spent=spent, budget=budget, decider=decider,
                                         model_id=model_id, context_schema=context_schema, within=names[0])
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

    def later_than(member: str) -> list[str]:
        """Who a cascade's task may still move up to from this member."""
        order = list(pattern.members)
        return order[order.index(member) + 1:] if member in order else order[1:]  # else it is one of the first's, a route

    async def first_able(members: list[str], kind: str | None, state: _State) -> tuple[str | None, str]:
        """The first of `members` that can take the task, and why those before it cannot."""
        whys = []
        for member in members:
            if not (why := unfit(member, kind, state) or await no_money(member, state)):
                return member, "; ".join(whys)
            whys.append(why)
        return None, "; ".join(whys)

    async def by_policy(state: _State, task: RouteTask) -> tuple[Chosen | Refused, str | None]:
        """The policy's choice, or, in a cascade, the next member that qualifies when no cheap one does; and the kind."""
        kind, told = await policy.kind_for(task, decider, route.threshold)
        cheap = {name: profiles[name] for name in route.members}
        broke = dict(zip(cheap, await asyncio.gather(*(no_money(name, state) for name in cheap)), strict=True))
        member, passed = policy.first_fit(kind, carried_by(state["messages"]), cheap, route.default, broke)
        if member is None and isinstance(pattern, Cascade):
            member, why = await first_able(list(pattern.members)[1:], kind, state)
            passed = "; ".join(filter(None, (passed, why)))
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
                                               "so_far": _SoFar(number=1, nth=1), "kind": kind})

    async def attempt(state: _State, runtime: Runtime) -> dict[str, Any] | Command:
        name, so_far, run = state["member"], state["so_far"], _run_of(runtime)
        records = spent.of(run).patterns
        # a resume in another process starts with a fresh tally, which does not have the dispatch's record
        record = records[state["record"]] if state["record"] < len(records) else None
        if record is None:
            records.append(record := PatternRun(worker, pattern_name, names))
        tried = next((a for a in record.attempts if a.number == so_far["number"]), None)  # there already on a resume
        if tried is None:
            used = specs[name].get("model_id") or model_id if name in specs else None
            record.attempts.append(tried := Attempt(name, used, state["why"], number=so_far["number"]))
        about = {"worker": worker, "member": name, "model_id": tried.model_id, "why": tried.why, "attempt": tried.number}
        runtime.stream_writer({"member": about, "namespace": runtime.execution_info.checkpoint_ns})
        given = _given(state)
        #: The attempt's state as last seen, which a failure leaves nothing else of.
        reached: dict[str, Any] = {}
        failed: Exception | None = None
        try:
            try:
                await _run(agents[name], given, tried, about, reached, report_type)
            except GraphBubbleUp:
                raise
            except Exception as error:
                if not isinstance(pattern, Cascade):
                    raise
                failed = error
            if isinstance(pattern, Cascade):
                earlier = [Called(**one) for one in so_far.get("calls", ())]
                own = _called(reached.get("messages", [])[len(given["messages"]):], report_type)
                evidence = (*_called(state["messages"], report_type), *earlier, *own)
                every = [Called(**one) for one in reached.pop("called", ())] or own  # a vote's, of all its attempts
                calls = [*earlier, *(call for n, call in enumerate(every) if vote is None or call not in every[:n])]
                tried.not_accepted = await _why_not(pattern, tried, failed, Checked(
                    worker, name, _brief(state), reached.get("structured_response"), runtime.context, run, evidence),
                    decider, _meter(spent, budget, f"{worker}/{JUDGE}", run))
                if tried.not_accepted:
                    if tried.outcome == NOT_ACCEPTED:  # a vote with no majority, whose last word has the answers it had
                        tried.not_accepted = str(reached["messages"][-1].content).removeprefix(NOT_COMPLETED)
                    so_far = _with_this(so_far, tried, reached.get("structured_response"), calls)
                    member, why = await who_is_next(state, tried, so_far, run)
                    if member is not None:
                        return Command(goto="attempt", update=_going_on(state, tried, so_far, member, reached))
                    if why:
                        tried.not_accepted += f"; {why}"
                    record.settled = _in_doubt(record)
        finally:
            runtime.stream_writer({"dispatch": asdict(record)})
            await adispatch_custom_event(ATTEMPT, {"pattern": pattern_name, **asdict(tried)})
        if failed is not None:
            raise failed
        reached = {**reached, "messages": [m for m in reached["messages"] if MOVED_UP not in m.additional_kwargs]}
        if not tried.not_accepted or tried.outcome != "done":
            return reached
        closest, why, report = so_far["closest"], tried.not_accepted, reached["structured_response"]
        if closest["number"] != tried.number:
            why = f"none of {tried.number} attempts was accepted, and of the one that came closest, {closest['why']}"
            report = report_type.model_validate_json(closest["report"], by_name=True)
        return not_completed(reached, why, [report])

    async def who_is_next(state: _State, tried: Attempt, so_far: _SoFar, run: str) -> tuple[str | None, str]:
        """Who tries after an attempt that was not accepted: the same member, the next that can, or nobody and why."""
        name, later, judged = tried.member, later_than(tried.member), tried.judged
        if judged is not None and judged.unasked:
            return None, "the judge could not be asked, so another answer could not be judged either"
        again = (tried.outcome == "done" and name in specs and so_far["nth"] < pattern.tries and tried.number + len(later) < pattern.most
                 and not so_far.get("same_again"))
        if again and not await no_money(name, state):
            member, to_do = name, "try again"
        elif not later:
            return None, ""
        elif judged is not None and judged.undecided and judged.undecided == so_far.get("undecided"):
            return None, "it does not move up: the judge cannot tell of two members' reports, and would not of another"
        else:
            member, why = await first_able(later, state.get("kind"), state)
            if member is None:
                return None, f"it does not move up: {why}"
            to_do = "move up"
        if _calls_left(spent, budget, f"{worker}/{member}", run) < ENOUGH_CALLS:
            return None, f"the run's budget has too little left to {to_do}"
        return member, ""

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
    mine = [record.attempts for record in records if record.worker == worker and record.attempts and not record.within]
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
    return f"{REJECTED}{why}" if why else ""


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


def _with_this(so_far: _SoFar, tried: Attempt, report: Any, calls: list[Called]) -> _SoFar:
    """What the attempts have left, with this one, which was not accepted."""
    so_far = {**so_far, "calls": [asdict(call) for call in calls], "whys": [*so_far.get("whys", ()), tried.not_accepted]}
    if tried.outcome != "done":
        return so_far
    written = report.model_dump_json(round_trip=True)
    met = sum(found.met is True for found in tried.judged.findings) if tried.judged is not None else 0
    if "closest" not in so_far or met >= so_far["closest"]["met"]:
        so_far["closest"] = _Rejected(number=tried.number, met=met, report=written, why=tried.not_accepted)
    return {**so_far, "report": written, "same_again": written == so_far.get("report")}


def _going_on(state: _State, tried: Attempt, so_far: _SoFar, member: str, reached: dict[str, Any]) -> dict[str, Any]:
    """The state the next attempt starts from, with this one's files, where its large results are kept."""
    going = {**so_far, "number": tried.number + 1}
    # `why` is in words of the engine's own: it is told to Langfuse, whatever is captured there, and a report is content
    if member == tried.member:
        why = "tries again: its report was rejected"
        going["nth"] += 1
        before, said = reached["messages"], _rejected(tried.not_accepted)
    else:
        ended = {"done": "its report was rejected", NOT_ACCEPTED: "its attempts did not agree"}.get(tried.outcome, tried.outcome)
        why = f"moved up from {tried.member}: {ended}"
        going.update(nth=1, undecided=tried.judged.undecided if tried.judged is not None else [])
        going.pop("report", None)
        latest = max(i for i, m in enumerate(state["messages"]) if isinstance(m, HumanMessage))
        before = state["messages"][:latest]
        said = brief_after(_brief(state), so_far["whys"], reached.get("structured_response"),
                           [Called(**call) for call in so_far["calls"]])
    going["given"] = [*before, HumanMessage(said, id=f"{MOVED_UP}_{going['number']}", additional_kwargs={MOVED_UP: True})]
    files = {"files": reached["files"]} if reached.get("files") else {}
    return {"member": member, "why": why, "so_far": going, **files}


def _rejected(why: str) -> str:
    """What a member that tries again is told."""
    return (f"Your report was not accepted: {why.removeprefix(REJECTED).rstrip('.')}.\n\nCorrect it and report again. The new "
            "report replaces the last one, so give all of it: what was already right as well as what you corrected. Use what "
            "your tools already returned, call one only for what is missing, and do not repeat a change that is right as it "
            "stands.")


def _in_doubt(record: PatternRun) -> str:
    """That every member missed the same criterion, which says as much of the judge as of them; empty when they did not,
    or one was not judged."""
    last = {tried.member: tried.judged for tried in record.attempts}
    if len(last) < 2 or None in last.values():
        return ""
    missed = set.intersection(*({found.criterion for found in judged.findings if found.met is not True and found.by != "nobody"}
                                for judged in last.values()))
    names = ", ".join(f"`{name}`" for name in sorted(missed))
    return f"no member met {names}: the criterion or the judge may be wrong" if missed else ""


def brief_after(task: str, whys: list[str], report: Any, calls: list[Called]) -> str:
    """What the next member is told of the attempts so far, from their record alone: no model writes it.

    The tool calls are all listed, with what they returned while that fits: without the results the next reads
    everything again and costs more than starting afresh (MR-2), and a call may have changed something."""
    lines, room = [], BRIEF_RESULTS
    for call in calls:
        result = "it did not return" if call.result is None else call.result
        if len(result) > room:
            result = "(too long to repeat here: call it again if you need it)"
        else:
            room -= len(result)
        lines.append(f"- {call.name}({json.dumps(call.arguments, default=str)[:BRIEF_ARGS]}) -> {result}")
    if len(whys) == 1:
        tried = f"Another agent tried this task and its attempt was not accepted: {whys[0].rstrip('.')}."
    else:
        tried = "\n".join([f"This task was tried {len(whys)} times and no attempt was accepted:",
                           *(f"- attempt {n}: {why}" for n, why in enumerate(whys, 1))])
    return "\n\n".join(filter(None, [
        task,
        f"<earlier_attempt>\n{tried}",
        report is not None and f"{'Its' if len(whys) == 1 else 'The last'} report, which may be wrong: {_as_json(report)}",
        "What it called, and what came back. Anything these calls changed is still changed.\n" + "\n".join(lines)
        if lines else "It called no tool.",
        "Do the task yourself. Use what these results show without asking for them again, correct what the attempt got "
        "wrong, and do not repeat a change that is right as it stands.\n</earlier_attempt>"]))


def _called(messages: list, report_type: Any) -> list[Called]:
    """What tools returned in these messages, without the agent's own bookkeeping and its report."""
    from rag_wright.harness.budget import OWN_TOOLS

    return what_was_called(messages, but=OWN_TOOLS | {report_type.__name__})


def _as_json(report: Any) -> str:
    return report.model_dump_json() if hasattr(report, "model_dump_json") else json.dumps(report, default=str)


def not_completed(reached: dict[str, Any], why: str, reports: list[Any]) -> dict[str, Any]:
    """A member's state with `reports`, which nobody may rely on, told as a stop and never as an answer."""
    said = AIMessage(content=f"{NOT_COMPLETED}{why.rstrip('.')}. What was reported, not to be relied on: "
                             f"{'; '.join(map(_as_json, reports))}", additional_kwargs={STOPPED: NOT_ACCEPTED})
    return {**reached, "messages": [*reached["messages"], said], "structured_response": None}


def _given(state: _State) -> dict[str, Any]:
    """What the member is given: the conversation, or in its place what a cascade goes on with."""
    given = {key: state[key] for key in ("messages", "files") if key in state}
    return {**given, "messages": state["so_far"].get("given", given["messages"])}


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
