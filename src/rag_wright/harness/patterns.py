"""How a worker's attempts are arranged: a worker declares a pattern, and the engine builds the graph for it (WP-2).

`CodeActing` says how one agent acts; a pattern says which agents attempt the task, and in what order. `Route` is the
first: one member is chosen for each task, and it alone runs.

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

import inspect
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, NotRequired, TypedDict

from deepagents.middleware.filesystem import FilesystemState
from langchain_core.messages import HumanMessage
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from rag_wright.harness.stalled import STOPPED
from rag_wright.harness.tracing import add_to_span

logger = logging.getLogger(__name__)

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


#: A route's function: the member for a task (its name, or a `Chosen` saying why), or `None` for the default.
Choose = Callable[[RouteTask], "Chosen | str | None | Awaitable[Chosen | str | None]"]


@dataclass(frozen=True, slots=True)
class Route:
    """Choose one member for each task; only it runs.

    `choose` is the product's or the engine's function. Without one, the decision model chooses from `when`, what each
    member is for. The `default` runs whenever there is no usable choice: the decision model is unavailable or less
    sure than `threshold`, or the function declined, failed, or named no member.
    """

    #: `{name: model id, or a worker_spec}`: this worker on that model, or a specialist returning the same report.
    members: Mapping[str, str | dict[str, Any]]
    default: str
    choose: Choose | None = None
    when: Mapping[str, str] = field(default_factory=dict)
    threshold: float = 0.5

    def __post_init__(self) -> None:
        if len(self.members) < 2:
            raise ValueError("a route needs at least two members to choose between")
        if self.default not in self.members:
            raise ValueError(f"the default {self.default!r} is not one of the members {sorted(self.members)}")
        if any(isinstance(member, dict) and "pattern" in member for member in self.members.values()):
            raise ValueError("a member is one worker: it cannot have a pattern of its own")
        if self.choose is None and set(self.when) != set(self.members):
            raise ValueError("with no `choose`, `when` says what each member is for: name every member in it")
        if not 0.0 <= self.threshold <= 1.0:
            raise ValueError(f"threshold={self.threshold!r} is not a probability")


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


@dataclass(slots=True)
class PatternRun:
    """What one dispatch of a worker with a pattern did."""

    worker: str
    pattern: str
    members: tuple[str, ...]
    attempts: list[Attempt] = field(default_factory=list)


def check_members(spec: dict[str, Any]) -> None:
    """Refuse a member that returns another report: the tier above is promised one shape."""
    for name, member in spec["pattern"].members.items():
        if isinstance(member, dict) and member["response_format"] != spec["response_format"]:
            raise ValueError(f"member {name!r} of worker {spec['name']!r} returns another report: every member "
                             "returns the worker's")


def members_of(spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Each member as a worker's spec, under the worker's own name; for a worker with no pattern, itself alone."""
    if "pattern" not in spec:
        return {spec["name"]: spec}
    own = {key: value for key, value in spec.items() if key != "pattern"}
    return {name: {**own, "model_id": member} if isinstance(member, str) else _as_member(member, spec["name"])
            for name, member in spec["pattern"].members.items()}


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


class _Answered(FilesystemState):
    """What the worker hands back, as an ordinary worker's graph does."""


def build_pattern(spec: dict[str, Any], *, build: Callable[[dict[str, Any], str], Any], spent: Any, decider: Any,
                  model_id: str | None, context_schema: Any) -> Any:
    """The graph of a worker with a pattern.

    `build(member_spec, tally_name)` compiles one member as the tier above compiles a plain worker. `model_id` is the
    product's, for a member with none of its own; `spent`, the run's tally.
    """
    worker, route = spec["name"], spec["pattern"]
    specs = members_of(spec)
    agents = {name: build(member, f"{worker}/{name}") for name, member in specs.items()}

    async def choose(state: _State, runtime: Runtime) -> dict[str, Any]:
        run = _run_of(runtime)
        if "member" in state:
            chosen = Chosen(state["member"], "it holds this conversation")
        else:
            chosen = await _choose(route, RouteTask(worker, _brief(state), tuple(specs), runtime.context, run), decider)
        records = spent.of(run).patterns
        records.append(PatternRun(worker, "route", tuple(specs)))
        return {"member": chosen.member, "why": chosen.why, "record": len(records) - 1}

    async def attempt(state: _State, runtime: Runtime) -> dict[str, Any]:
        name = state["member"]
        records = spent.of(_run_of(runtime)).patterns
        # a resume in another process starts with a fresh tally, which does not have the dispatch's record
        record = records[state["record"]] if state["record"] < len(records) else None
        if record is None:
            records.append(record := PatternRun(worker, "route", tuple(specs)))
        if not record.attempts:
            record.attempts.append(Attempt(name, specs[name].get("model_id") or model_id, state["why"]))
        tried = record.attempts[-1]
        about = {"worker": worker, "member": name, "model_id": tried.model_id, "why": tried.why}
        runtime.stream_writer({"member": about, "namespace": runtime.execution_info.checkpoint_ns})
        try:
            return await _run(agents[name], state, tried, about)
        finally:
            runtime.stream_writer({"dispatch": asdict(record)})

    graph = StateGraph(_State, context_schema=context_schema, input_schema=_Asked, output_schema=_Answered)
    graph.add_node("choose", choose)
    graph.add_node("attempt", attempt)
    graph.add_edge(START, "choose")
    graph.add_edge("choose", "attempt")
    graph.add_edge("attempt", END)
    return graph.compile(name=worker)


async def _choose(route: Route, task: RouteTask, decider: Any) -> Chosen:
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
    chosen = chosen if isinstance(chosen, Chosen) else Chosen(chosen, "chosen by the product's function")
    if chosen.member not in route.members:
        logger.warning("route_chose_no_member worker=%s chose=%r members=%s", task.worker, chosen.member, task.members)
        return Chosen(route.default, f"the default: {chosen.member!r} is not a member")
    return chosen


async def _run(agent: Any, state: _State, attempt: Attempt, about: dict[str, Any]) -> dict[str, Any]:
    """The member run on the task, its outcome and what it spent added to `attempt` (a resume adds to the same one)."""
    from rag_wright.api import measure_usage, traced_item

    given = {key: state[key] for key in ("messages", "files") if key in state}
    paused: GraphBubbleUp | None = None
    with traced_item(f"{about['worker']}/{attempt.member}", metadata=about) as span, measure_usage() as usage:
        try:
            result = await agent.ainvoke(given)
            attempt.outcome = _outcome(result)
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
    return result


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
