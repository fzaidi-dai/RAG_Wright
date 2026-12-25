"""`Vote`: several independent attempts at one task, and the answer most of them give (WP-7).

One agent asked N times and N agents asked once are the same pattern: no attempt sees another. Whether two answers agree
is the product's `Same` to say, and counting them is code. A majority answer is the one most attempts give, which makes
an occasional slip unlikely to win; a mistake every attempt makes wins every vote.

**Each attempt is a step of the graph by itself** (LangGraph's `Send`), so those of a round run together, one that
failed does not fail the others, and a run that pauses in one, or is started again, keeps the ones that finished.

**Just enough attempts are started for a majority, and more only while one is still possible.** A majority is of the
attempts the product asked for, not of those that answered, so failures do not lower it.

**What attempts share in a run is kept apart here** (`opened.as_attempt`): the record of tool calls, which would serve
one attempt another's answers, the decision ledger, and a sandbox's kept files.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import operator
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from itertools import combinations
from typing import Annotated, Any, NotRequired, TypedDict

from deepagents.middleware.filesystem import FilesystemState
from langchain_core.callbacks import adispatch_custom_event
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, Overwrite, Send

from rag_wright.harness.decisions import record_the_report
from rag_wright.harness.judging import Judge, Same
from rag_wright.harness.opened import as_attempt
from rag_wright.harness.patterns import (ATTEMPT, ENOUGH_CALLS, JUDGE, Attempt, Checked, Pattern, PatternRun, _Answered,
                                         _Asked, _brief, _called, _calls_left, _meter, _run, _run_of, _warn_it_judges_itself,
                                         _warn_it_may_repeat, members_of, not_completed, refuse_nested, report_type_of)

logger = logging.getLogger(__name__)

#: The most attempts a vote may ask for: finding who agrees with whom takes twice as long with each one more.
MOST_ATTEMPTS = 15
#: What the calls that compare two answers are tallied under, `worker/same`.
SAME = "same"
#: The event the run's callbacks are told when a vote returns an answer, with the place of the attempt that gave it.
RETURNED = "rag_wright_returned"


@dataclass(frozen=True, slots=True)
class Vote(Pattern):
    """Attempt the task several times, each by itself, and return the answer most of the attempts give.

    `{"a": model}` with `times=3` asks one agent three times; three members ask each once. The members take turns, in
    order. The report returned is the first of those that agree, as it was written. A vote needs more than half of all
    the attempts asked for, so of three, two.

    **With no majority there is no answer**: the worker ends as one that was stopped, with the answers that competed. A
    `judge` chooses among them instead: the one it accepts, and if it accepts several that differ, the one most attempts
    gave. If that leaves it open and an attempt was blocked, its question goes to the person.
    """

    #: `{name: model id, or a worker_spec}`, as a `Route`'s. One is enough with `times`.
    members: Mapping[str, str | dict[str, Any]]
    #: Whether two reports are the same answer.
    same: Same
    #: How many attempts each member makes.
    times: int = 1
    #: Asked only when there is no majority.
    judge: Judge | None = None
    #: The members' temperature, unless a specialist has its own. **One agent asked again at 0 mostly repeats itself**:
    #: raise it for a vote of one model. Different models differ at 0 already.
    temperature: float | None = None
    #: Whether the task may be done several times, at once: every attempt's changes stand, the losing ones' too.
    repeat_safe: bool = False

    def __post_init__(self) -> None:
        from rag_wright.harness.workers import check_temperature

        if self.times < 1:
            raise ValueError(f"times={self.times!r}: each member makes at least one attempt")
        if self.attempts < 2:
            raise ValueError("a vote needs at least two attempts: name more members, or set `times`")
        if self.attempts > MOST_ATTEMPTS:
            raise ValueError(f"a vote of {self.attempts} attempts: at most {MOST_ATTEMPTS}")
        if taken := {JUDGE, SAME} & set(self.members):
            raise ValueError(f"no member may be named {sorted(taken)[0]!r}: calls of the vote's own are tallied under it")
        refuse_nested(self.members)
        check_temperature(self.temperature)

    @property
    def attempts(self) -> int:
        return len(self.members) * self.times


class _Tried(TypedDict):
    """An attempt that ended."""

    number: int
    member: str
    outcome: str
    #: The step it ran in, by which a run's record knows its agent.
    place: str
    #: The member's state as it ended, and its report as JSON: **a product's own type does not come back from a
    #: checkpoint** unless the checkpointer was told of it, and one under an orchestrator is not.
    reached: dict[str, Any]
    report: str | None


class _State(FilesystemState):
    #: The index of the dispatch's record in the run's tally.
    record: NotRequired[int]
    tried: Annotated[list[_Tried], operator.add]
    #: The pairs of attempts whose answers are the same, and how many attempts had been compared.
    alike: NotRequired[list[list[int]]]
    compared: NotRequired[int]


class _One(TypedDict):
    """What one attempt is started with."""

    number: int
    record: int
    given: dict[str, Any]


def build_vote(spec: dict[str, Any], *, build: Callable[[dict[str, Any], str], Any], spent: Any, budget: Any,
               decider: Any, model_id: str | None, context_schema: Any) -> Any:
    """The graph of a worker with a `Vote`; its parameters are `patterns.build_pattern`'s."""
    worker, vote = spec["name"], spec["pattern"]
    specs = members_of(spec)
    names, needed, report_type = tuple(specs), vote.attempts // 2 + 1, report_type_of(spec)
    agents = {name: build(member, f"{worker}/{name}") for name, member in specs.items()}
    if not vote.repeat_safe and any(member["tools"] for member in specs.values()):
        _warn_it_may_repeat(worker, "Vote")
    if vote.times > 1 and not all(member.get("temperature") for member in specs.values()):
        _warn_they_will_repeat(worker)
    if vote.judge is not None and vote.judge.model_id in {m.get("model_id") or model_id for m in specs.values()}:
        _warn_it_judges_itself(worker, vote.judge.model_id)
    #: Why attempts failed, by dispatch: an error cannot be kept in the graph's state.
    failures: dict[tuple[str, int], Exception] = {}

    def record_at(run: str, index: int) -> PatternRun:
        """The dispatch's record; a new one when the run was resumed in another process, whose tally has none."""
        records = spent.of(run).patterns
        if index >= len(records):
            records.append(PatternRun(worker, "vote", names))
        return records[min(index, len(records) - 1)]

    def start(state: _State, numbers: range, record: int) -> list[Send]:
        given = {key: state[key] for key in ("messages", "files") if key in state}
        return [Send("attempt", _One(number=number, record=record, given=given)) for number in numbers]

    async def begin(state: _State, runtime: Runtime) -> Command:
        records = spent.of(_run_of(runtime)).patterns
        records.append(PatternRun(worker, "vote", names))
        index = len(records) - 1
        return Command(goto=start(state, range(1, needed + 1), index),
                       update={"record": index, "tried": Overwrite([]), "alike": [], "compared": 0})

    async def attempt(one: _One, runtime: Runtime) -> dict[str, Any]:
        number, run, place = one["number"], _run_of(runtime), runtime.execution_info.checkpoint_ns
        name = names[(number - 1) % len(names)]
        record = record_at(run, one["record"])
        tried = next((a for a in record.attempts if a.number == number), None)  # there already on a resume
        if tried is None:
            record.attempts.append(tried := Attempt(name, specs[name].get("model_id") or model_id,
                                                    f"attempt {number} of at most {vote.attempts}", number=number))
            record.attempts.sort(key=lambda a: a.number)
        about = {"worker": worker, "member": name, "model_id": tried.model_id, "why": tried.why, "attempt": number}
        runtime.stream_writer({"member": about, "namespace": place})
        reached: dict[str, Any] = {}
        try:
            with as_attempt(number):
                await _run(agents[name], one["given"], tried, about, reached, report_type)
        except GraphBubbleUp:
            raise
        except Exception as error:  # noqa: BLE001 - one attempt that fails does not fail the vote
            logger.warning("vote_attempt_failed worker=%s attempt=%s", worker, number, exc_info=True)
            failures[run, one["record"]] = error
        finally:
            runtime.stream_writer({"dispatch": asdict(record)})
            await adispatch_custom_event(ATTEMPT, {"pattern": "vote", **asdict(tried)})
        report = reached.pop("structured_response", None)
        return {"tried": [_Tried(number=number, member=name, outcome=tried.outcome, place=place, reached=reached,
                                 report=None if report is None else report.model_dump_json(round_trip=True))]}

    async def count(state: _State, runtime: Runtime) -> Command:
        run, record = _run_of(runtime), record_at(_run_of(runtime), state["record"])
        tried = {one["number"]: with_its_report(one) for one in sorted(state["tried"], key=lambda one: one["number"])}
        answers = {number: one["reached"]["structured_response"] for number, one in tried.items() if one["outcome"] == "done"}
        alike = {*map(tuple, state["alike"]), *await compare(state, answers, run)}
        groups = _groups(list(answers), alike)
        most = len(groups[0]) if groups else 0

        async def end(how: str, reached: dict[str, Any], *, returned: int | None = None, agreed: tuple[int, ...] = ()) -> Command:
            """Hand up `reached`, which is attempt `returned`'s own when its report is what the worker reports."""
            record.settled, record.agreed = how, agreed
            runtime.stream_writer({"dispatch": asdict(record)})
            if returned is not None:
                await adispatch_custom_event(RETURNED, {"place": tried[returned]["place"]})
                record_the_report(decider.ledger, run, worker, reached["structured_response"])
            failures.pop((run, state["record"]), None)
            return Command(goto=END, update={**reached, "tried": Overwrite([]), "alike": []})

        if most >= needed:
            first = groups[0][0]
            return await end(f"{most} of {vote.attempts} agreed", tried[first]["reached"], returned=first, agreed=groups[0])
        why = f"no majority: {needed} of {vote.attempts} had to give the same answer, and {most or 'none'} did"
        more = needed - most
        if len(tried) + more <= vote.attempts:
            if _calls_left(spent, budget, f"{worker}/{names[0]}", run) >= more * ENOUGH_CALLS:
                return Command(goto=start(state, range(len(tried) + 1, len(tried) + more + 1), state["record"]),
                               update={"alike": [list(pair) for pair in alike], "compared": len(tried)})
            why += "; the run's budget has too little left for more attempts"
        if vote.judge is not None and (chosen := await judged(groups, tried, record, state, runtime)) is not None:
            return await end(f"{why}; the judge chose attempt {chosen}", tried[chosen]["reached"], returned=chosen)
        if blocked := [number for number, one in tried.items() if one["outcome"] == "blocked"]:
            asks = blocked[0]
            return await end(f"{why}; attempt {asks} asks the person", tried[asks]["reached"], returned=asks)
        if groups:
            return await end(why, not_completed(tried[groups[0][0]]["reached"], why, [answers[group[0]] for group in groups]))
        if stopped := [one["reached"] for one in tried.values() if one["outcome"] != "failed"]:
            return await end(why, stopped[-1])
        record.settled = why
        runtime.stream_writer({"dispatch": asdict(record)})
        raise failures.pop((run, state["record"]), None) or RuntimeError(f"every attempt of worker {worker!r} failed")

    def with_its_report(one: _Tried) -> _Tried:
        report = None if one["report"] is None else report_type.model_validate_json(one["report"], by_name=True)
        return {**one, "reached": {**one["reached"], "structured_response": report}}

    async def compare(state: _State, answers: dict[int, Any], run: str) -> list[tuple[int, int]]:
        """The pairs with an attempt not compared before whose answers are the same."""
        meter, task = _meter(spent, budget, f"{worker}/{SAME}", run), _brief(state)

        async def same(pair: tuple[int, int]) -> bool:
            try:
                return await vote.same.same(*(answers[number] for number in pair), task=task, run=run, decider=decider,
                                            meter=meter)
            except Exception:  # noqa: BLE001 - answers nobody could compare are not known to agree
                logger.warning("vote_comparison_failed worker=%s", worker, exc_info=True)
                return False

        pairs = [pair for pair in combinations(answers, 2) if pair[1] > state["compared"]]
        return [pair for pair, held in zip(pairs, await asyncio.gather(*map(same, pairs)), strict=True) if held]

    async def judged(groups: list[tuple[int, ...]], tried: dict[int, _Tried], record: PatternRun, state: _State,
                     runtime: Runtime) -> int | None:
        """The attempt the judge's choice falls on: one of each differing answer is judged. `None` when it accepts
        none, or as many attempts gave another answer it accepts."""
        run = _run_of(runtime)
        meter = _meter(spent, budget, f"{worker}/{JUDGE}", run)

        async def accepted(number: int) -> bool:
            reached = tried[number]["reached"]
            try:
                found = await vote.judge.judge(Checked(worker, tried[number]["member"], _brief(state), reached["structured_response"],
                                                       runtime.context, run, tuple(_called(reached))),
                                               decider=decider, meter=meter)
            except Exception:  # noqa: BLE001 - an answer nobody could check is not known to be good
                logger.warning("vote_judge_failed worker=%s", worker, exc_info=True)
                return False
            for one in record.attempts:
                if one.number == number:
                    one.judged = found
            return found.accepted

        held = await asyncio.gather(*(accepted(group[0]) for group in groups))
        good = [group for group, accept in zip(groups, held, strict=True) if accept]
        return good[0][0] if good and (len(good) == 1 or len(good[0]) > len(good[1])) else None

    graph = StateGraph(_State, context_schema=context_schema, input_schema=_Asked, output_schema=_Answered)
    graph.add_node("begin", begin, destinations=("attempt",))
    graph.add_node("attempt", attempt, input_schema=_One)
    graph.add_node("count", count, destinations=("attempt", END))
    graph.add_edge(START, "begin")
    graph.add_edge("attempt", "count")
    return graph.compile(name=worker)


def _groups(numbers: list[int], alike: set[tuple[int, int]]) -> list[tuple[int, ...]]:
    """The answers by agreement, the largest group first and the earliest among equals. **Everyone in a group agrees with
    everyone else in it**: one answer like two others does not make those two alike."""
    groups, left = [], list(numbers)
    while left:
        group = next(some for size in range(len(left), 0, -1) for some in combinations(left, size)
                     if alike.issuperset(combinations(some, 2)))
        groups.append(group)
        left = [number for number in left if number not in group]
    return groups


@functools.cache
def _warn_they_will_repeat(worker: str) -> None:
    """Said once a process, however many runs build the worker."""
    logger.warning("worker %s: its Vote asks a member more than once at temperature 0, so the attempts will mostly repeat "
                   "each other and their agreement says little. Set `Vote(temperature=)`, or vote with several models.", worker)
