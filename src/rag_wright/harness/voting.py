"""Several independent attempts at one task: `Vote` returns the answer most of them give (WP-7), `BestOf` the one that
meets the most of a judge's criteria (WP-8).

One agent asked N times and N agents asked once are the same pattern: no attempt sees another. A vote needs to know
whether two answers agree, which is the product's `Same` to say, and counting them is code. It makes an occasional slip
unlikely to win; a mistake every attempt makes wins every vote. `BestOf` needs no two to agree, for work with many good
answers; a judge marks each answer by itself, never beside another, so their order cannot sway it, and code compares the
marks.

**Each attempt is a step of the graph by itself** (LangGraph's `Send`), so those of a round run together, one that
failed does not fail the others, and a run that pauses in one, or is started again, keeps the ones that finished.

**A vote starts just enough attempts for a majority, and more only while one is still possible.** A majority is of the
attempts the product asked for, not of those that answered, so failures do not lower it. `BestOf` starts them all.

**What attempts share in a run is kept apart here** (`opened.as_attempt`): the record of tool calls, which would serve
one attempt another's answers, the decision ledger, and a sandbox's kept files.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import operator
from collections.abc import Awaitable, Callable, Mapping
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
from rag_wright.harness.judging import Judge, Judgement, Same
from rag_wright.harness.opened import as_attempt
from rag_wright.harness.patterns import (ATTEMPT, ENOUGH_CALLS, JUDGE, SAME, Attempt, Checked, Pattern, PatternRun, _Answered, _Voted,
                                         _Asked, _brief, _called, _calls_left, _meter, _run, _run_of, _warn_it_judges_itself,
                                         _warn_it_may_repeat, members_of, not_completed, refuse_nested, report_type_of)

logger = logging.getLogger(__name__)

#: The most attempts a pattern may ask for: in a vote, finding who agrees with whom takes twice as long with each one more.
MOST_ATTEMPTS = 15
#: The event the run's callbacks are told when one attempt's report is returned, with the place of the attempt that gave it.
RETURNED = "rag_wright_returned"


class _Several(Pattern):
    """What `Vote` and `BestOf` have in common."""

    __slots__ = ()

    @property
    def attempts(self) -> int:
        return len(self.members) * self.times

    def _check(self) -> None:
        from rag_wright.harness.workers import check_temperature

        if self.times < 1:
            raise ValueError(f"times={self.times!r}: each member makes at least one attempt")
        if self.attempts < 2:
            raise ValueError("it needs at least two attempts: name more members, or set `times`")
        if self.attempts > MOST_ATTEMPTS:
            raise ValueError(f"{self.attempts} attempts: at most {MOST_ATTEMPTS}")
        if taken := {JUDGE, SAME} & set(self.members):
            raise ValueError(f"no member may be named {sorted(taken)[0]!r}: calls of the pattern's own are tallied under it")
        refuse_nested(self.members)
        check_temperature(self.temperature)


@dataclass(frozen=True, slots=True)
class Vote(_Several):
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
        self._check()


@dataclass(frozen=True, slots=True)
class BestOf(_Several):
    """Attempt the task several times, each by itself, and return the answer that meets the most of the judge's criteria.

    For work with many good answers, where no two would agree: a summary, a plan, a draft. The judge marks each answer
    by itself, by what that attempt's own tools returned, and code takes the one that meets the most criteria. Among
    equals the earlier attempt's is returned, so name the member you prefer first.

    **An answer that misses a `required` criterion is never returned as good**, nor one the judge's own `check` rejects or
    nobody could judge. When none is good enough the worker ends as one that was stopped, with the one that came closest
    and why, unless an attempt was blocked: its question goes to the person.
    """

    #: `{name: model id, or a worker_spec}`, as a `Route`'s. One is enough with `times`.
    members: Mapping[str, str | dict[str, Any]]
    judge: Judge
    #: The names of the criteria an answer must meet; the others only rank the answers. All of them, unless named.
    required: tuple[str, ...] | None = None
    #: How many attempts each member makes. All of them run, together.
    times: int = 1
    #: The members' temperature, unless a specialist has its own: raise it for one agent that tries several times.
    temperature: float | None = None
    #: Whether the task may be done several times, at once: every attempt's changes stand, the losing ones' too.
    repeat_safe: bool = False

    def __post_init__(self) -> None:
        self._check()
        if self.required is not None and not self.required:
            raise ValueError("name at least one criterion an answer must meet, or leave `required` out for all of them")
        if unknown := set(self.required or ()) - set(self.judge.criteria):
            raise ValueError(f"{sorted(unknown)} are not among the judge's criteria {sorted(self.judge.criteria)}")

    def mark(self, judgement: Judgement | None) -> tuple[bool, int]:
        """Whether an answer is good enough, and how many criteria it meets."""
        met = {found.criterion for found in judgement.findings if found.met} if judgement is not None else set()
        return met.issuperset(self.judge.criteria if self.required is None else self.required), len(met)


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
    #: What every attempt's tools returned; kept only for a cascade.
    called: Annotated[list[dict[str, Any]], operator.add]


@dataclass(frozen=True, slots=True)
class _Settled:
    """How the attempts were settled, in words that hold none of a report."""

    how: str
    #: The attempt whose report the worker reports, and in a vote those that agreed.
    returned: int | None = None
    agreed: tuple[int, ...] = ()
    #: With none returned: the answers to tell of, by attempt, and why they do not stand when `how` does not say it.
    unfit: tuple[int, ...] = ()
    why: str = ""


#: Judges the answer of the attempt with this number.
Judged = Callable[[int], Awaitable[Judgement | None]]


class _One(TypedDict):
    """What one attempt is started with."""

    number: int
    record: int
    given: dict[str, Any]


def build_several(spec: dict[str, Any], *, build: Callable[[dict[str, Any], str], Any], spent: Any, budget: Any,
                  decider: Any, model_id: str | None, context_schema: Any, within: str = "") -> Any:
    """The graph of a worker with a `Vote` or a `BestOf`; its parameters are `patterns.build_pattern`'s. `within` is a
    cascade's name for the vote it begins with, which is also handed what every attempt's tools returned."""
    worker, pattern = spec["name"], spec["pattern"]
    pattern_name = "vote" if isinstance(pattern, Vote) else "best_of"
    specs = members_of(spec)
    names, report_type = tuple(specs), report_type_of(spec)
    #: How many answers a vote needs to agree, and how many attempts start at once.
    needed = pattern.attempts // 2 + 1
    at_first = needed if isinstance(pattern, Vote) else pattern.attempts
    agents = {name: build(member, f"{worker}/{name}") for name, member in specs.items()}
    if not pattern.repeat_safe and any(member["tools"] for member in specs.values()):
        _warn_it_may_repeat(worker, type(pattern).__name__)
    if pattern.times > 1 and not all(member.get("temperature") for member in specs.values()):
        _warn_they_will_repeat(worker, type(pattern).__name__)
    if pattern.judge is not None and pattern.judge.model_id in {m.get("model_id") or model_id for m in specs.values()}:
        _warn_it_judges_itself(worker, pattern.judge.model_id)
    #: Why attempts failed, by dispatch: an error cannot be kept in the graph's state.
    failures: dict[tuple[str, int], Exception] = {}

    def record_at(run: str, index: int) -> PatternRun:
        """The dispatch's record; a new one when the run was resumed in another process, whose tally has none."""
        records = spent.of(run).patterns
        if index >= len(records):
            records.append(PatternRun(worker, pattern_name, names, within=within))
        return records[min(index, len(records) - 1)]

    def start(state: _State, numbers: range, record: int) -> list[Send]:
        given = {key: state[key] for key in ("messages", "files") if key in state}
        return [Send("attempt", _One(number=number, record=record, given=given)) for number in numbers]

    async def begin(state: _State, runtime: Runtime) -> Command:
        records = spent.of(_run_of(runtime)).patterns
        records.append(PatternRun(worker, pattern_name, names, within=within))
        index = len(records) - 1
        return Command(goto=start(state, range(1, at_first + 1), index),
                       update={"record": index, "tried": Overwrite([]), "alike": [], "compared": 0, "called": Overwrite([])})

    async def attempt(one: _One, runtime: Runtime) -> dict[str, Any]:
        number, run, place = one["number"], _run_of(runtime), runtime.execution_info.checkpoint_ns
        name = names[(number - 1) % len(names)]
        record = record_at(run, one["record"])
        tried = next((a for a in record.attempts if a.number == number), None)  # there already on a resume
        if tried is None:
            record.attempts.append(tried := Attempt(name, specs[name].get("model_id") or model_id,
                                                    f"attempt {number} of at most {pattern.attempts}", number=number))
            record.attempts.sort(key=lambda a: a.number)
        about = {"worker": worker, "member": name, "model_id": tried.model_id, "why": tried.why, "attempt": number}
        runtime.stream_writer({"member": about, "namespace": place})
        reached: dict[str, Any] = {}
        try:
            with as_attempt(number):
                await _run(agents[name], one["given"], tried, about, reached, report_type)
        except GraphBubbleUp:
            raise
        except Exception as error:  # noqa: BLE001 - one attempt that fails does not fail the others
            logger.warning("attempt_failed worker=%s attempt=%s", worker, number, exc_info=True)
            failures[run, one["record"]] = error
        finally:
            runtime.stream_writer({"dispatch": asdict(record)})
            await adispatch_custom_event(ATTEMPT, {"pattern": pattern_name, **asdict(tried)})
        report = reached.pop("structured_response", None)
        # told as it goes: when every attempt fails the graph has no last word, and what they changed still stands
        called = _called(reached.get("messages", [])[len(one["given"]["messages"]):], report_type) if within else []
        return {"called": [asdict(call) for call in called], "tried": [_Tried(number=number, member=name, outcome=tried.outcome, place=place, reached=reached,
                                 report=None if report is None else report.model_dump_json(round_trip=True))]}

    async def count(state: _State, runtime: Runtime) -> Command:
        run, record = _run_of(runtime), record_at(_run_of(runtime), state["record"])
        tried = {one["number"]: with_its_report(one) for one in sorted(state["tried"], key=lambda one: one["number"])}
        answers = {number: one["reached"]["structured_response"] for number, one in tried.items() if one["outcome"] == "done"}

        async def judged(number: int) -> Judgement | None:
            """This answer judged by its own attempt's evidence; `None` when the judge itself failed."""
            meter = _meter(spent, budget, f"{worker}/{JUDGE}", run)
            answer = Checked(worker, tried[number]["member"], _brief(state), answers[number], runtime.context, run,
                             tuple(_called(tried[number]["reached"]["messages"], report_type)))
            try:
                found = await pattern.judge.judge(answer, decider=decider, meter=meter)
            except Exception:  # noqa: BLE001 - an answer nobody could check is not known to be good
                logger.warning("attempt_judge_failed worker=%s attempt=%s", worker, number, exc_info=True)
                return None
            for one in record.attempts:
                if one.number == number:
                    one.judged = found
            return found

        if isinstance(pattern, Vote):
            settled = await by_vote(state, answers, judged, run)
        else:
            settled = await by_marks(answers, judged)
        if isinstance(settled, Command):  # more attempts
            return settled
        blocked = [number for number, one in tried.items() if one["outcome"] == "blocked"]
        if settled.returned is None and blocked:
            settled = _Settled(f"{settled.how}; attempt {blocked[0]} asks the person", blocked[0])
        record.settled, record.agreed = settled.how, settled.agreed
        runtime.stream_writer({"dispatch": asdict(record)})
        failure = failures.pop((run, state["record"]), None)

        if settled.returned is not None:
            reached = tried[settled.returned]["reached"]
            await adispatch_custom_event(RETURNED, {"place": tried[settled.returned]["place"]})
            record_the_report(decider.ledger, run, worker, reached["structured_response"])
        elif settled.unfit:
            reached = not_completed(tried[settled.unfit[0]]["reached"], settled.why or settled.how,
                                    [answers[number] for number in settled.unfit])
        elif stopped := [one["reached"] for one in tried.values() if one["outcome"] != "failed"]:
            reached = stopped[-1]
        else:
            raise failure or RuntimeError(f"every attempt of worker {worker!r} failed")
        return Command(goto=END, update={**reached, "tried": Overwrite([]), "alike": []})

    async def by_vote(state: _State, answers: dict[int, Any], judged: Judged, run: str) -> _Settled | Command:
        alike = {*map(tuple, state["alike"]), *await compare(state, answers, run)}
        groups = _groups(list(answers), alike)
        most, tried = len(groups[0]) if groups else 0, len(state["tried"])
        if most >= needed:
            return _Settled(f"{most} of {pattern.attempts} agreed", groups[0][0], agreed=groups[0])
        found = f"only {most} of {pattern.attempts} answers agreed" if most > 1 else "no two answers agreed"
        how = f"no majority: {found}, and {needed} had to"
        more = needed - most
        if tried + more <= pattern.attempts:
            if _calls_left(spent, budget, f"{worker}/{names[0]}", run) >= more * ENOUGH_CALLS:
                return Command(goto=start(state, range(tried + 1, tried + more + 1), state["record"]),
                               update={"alike": [list(pair) for pair in alike], "compared": tried})
            how += "; the run's budget has too little left for more attempts"
        if pattern.judge is not None:  # one of each differing answer
            found = await asyncio.gather(*(judged(group[0]) for group in groups))
            good = [group for group, one in zip(groups, found, strict=True) if one is not None and one.accepted]
            if good and (len(good) == 1 or len(good[0]) > len(good[1])):
                return _Settled(f"{how}; the judge chose attempt {good[0][0]}", good[0][0])
        return _Settled(how, unfit=tuple(group[0] for group in groups))

    async def by_marks(answers: dict[int, Any], judged: Judged) -> _Settled:
        found = dict(zip(answers, await asyncio.gather(*map(judged, answers)), strict=True))
        if not found:
            return _Settled("no attempt gave an answer")
        # good enough first, then by criteria met; `max` keeps the earliest of equals
        best = max(found, key=lambda number: pattern.mark(found[number]))
        good, met = pattern.mark(found[best])
        of = f"attempt {best} met {met} of {len(pattern.judge.criteria)} criteria"
        if good:
            return _Settled(f"{of}, the most of those that met what they must", best)
        how = f"no answer met every criterion it must; {of}, the most"
        return _Settled(how, unfit=(best,), why=f"{how}: {found[best].why if found[best] is not None else 'the judge failed'}")

    def with_its_report(one: _Tried) -> _Tried:
        report = None if one["report"] is None else report_type.model_validate_json(one["report"], by_name=True)
        return {**one, "reached": {**one["reached"], "structured_response": report}}

    async def compare(state: _State, answers: dict[int, Any], run: str) -> list[tuple[int, int]]:
        """The pairs with an attempt not compared before whose answers are the same."""
        meter, task = _meter(spent, budget, f"{worker}/{SAME}", run), _brief(state)

        async def same(pair: tuple[int, int]) -> bool:
            try:
                return await pattern.same.same(*(answers[number] for number in pair), task=task, run=run, decider=decider,
                                               meter=meter)
            except Exception:  # noqa: BLE001 - answers nobody could compare are not known to agree
                logger.warning("vote_comparison_failed worker=%s", worker, exc_info=True)
                return False

        pairs = [pair for pair in combinations(answers, 2) if pair[1] > state["compared"]]
        return [pair for pair, held in zip(pairs, await asyncio.gather(*map(same, pairs)), strict=True) if held]

    graph = StateGraph(_State, context_schema=context_schema, input_schema=_Asked,
                       output_schema=_Voted if within else _Answered)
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
def _warn_they_will_repeat(worker: str, pattern: str) -> None:
    """Said once a process, however many runs build the worker."""
    logger.warning("worker %s: its %s asks a member more than once at temperature 0, so the attempts will mostly repeat "
                   "each other. Set the pattern's `temperature`, or name several models.", worker, pattern)
