"""A product's agent as an eval's task: each case asked through the product's own `AgentDoor`, for `arun_eval`.

**An eval changes nothing.** Every tool is refused until the product names it, because only the product knows which of its
tools change data, and one added later is refused too. Each case gets a door of its own, with an empty memory and nothing
charged, so a case neither reads nor writes what another left, or a customer's memory.

**A run that gave no answer is an error, not a wrong answer**: one that was stopped, one that waits for a person, one that
called a refused tool. `arun_eval` keeps errors apart, and a scorer counts them wrong.
"""

from __future__ import annotations

import dataclasses
import time
import uuid
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from langchain_core.tools import StructuredTool

from rag_wright.api import GoldItem, InMemorySpend, SpendCap, SpendLimits, spend_scope
from rag_wright.harness.door import AgentDoor
from rag_wright.harness.patterns import Cascade, Route
from rag_wright.harness.runs import Pending, RunOutcome, RunResult, the_answer_in
from rag_wright.harness.scope import RunScope


class NoAnswer(RuntimeError):
    """A case's run ended without an answer to score."""


class RunStopped(NoAnswer):
    """It was cut off: by its own budget or cap, or by the eval's spending cap."""


class RunPaused(NoAnswer):
    """It asked a person something the case has no answer to."""


class ToolRefused(NoAnswer):
    """It called a tool the eval may not run."""


#: `(case, what the run asks) -> the person's answer`, or `None` for none.
Answers = Callable[[GoldItem, Pending], Any]


def answers_given_before(case: GoldItem, asked: Pending) -> str | None:
    """What the person answered in the judged run, if the agent asks the same question again."""
    return next((one["answer"] for one in case.input["questions"]
                 if one["answer"] and _alike(one["question"]) == _alike(asked.question)), None)


def agent_task(door: AgentDoor, context_for: Callable[[GoldItem], RunScope], *, cap_usd: float,
               may_run: Collection[str] = (), answers: Answers = answers_given_before,
               max_output_tokens: int = 32_000) -> Callable[[GoldItem], Awaitable[Any]]:
    """The task that asks `door`'s agent each case of `load_cases`, with the case's earlier turns before it. It returns the
    agent's answer: the report a worker ends on, as a record, or its text.

    `context_for` says which scope a case runs in: that of the product's test data, usually, since the tools named in
    `may_run` run for real there. `may_run` holds tool names, and naming a tool that is itself an agent lets that agent use
    all of its own. `cap_usd` is the most the model calls of every case together may cost, for as long as the task is used;
    a call holds the most it could cost first, `max_output_tokens` included, so cases run side by side need room for each.

    Raises `RunStopped`, `RunPaused` or `ToolRefused` where a run gives no answer."""
    spending, began = InMemorySpend(), time.monotonic()
    allowed = frozenset(may_run)

    def limits(refused: list[str]) -> SpendLimits:
        # One period for the whole eval, whenever it runs: its clock starts with a month, so no real month's end is in it.
        return SpendLimits(caps=(SpendCap(cap_usd, "month"),), store=_Noting(spending, refused),
                           max_output_tokens=max_output_tokens,
                           now=lambda: datetime(2000, 1, 1, tzinfo=UTC) + timedelta(seconds=time.monotonic() - began))

    async def agent(case: GoldItem) -> Any:
        context, run_id = context_for(case), f"eval-{case.id}-{uuid.uuid4().hex[:8]}"
        refused: list[str] = []
        over_cap: list[str] = []
        own = _own_door(door, allowed, refused)
        try:
            with spend_scope(limits(over_cap), context):
                result = await own.ask(context, case.input["request"], run_id=run_id,
                                       earlier=[(one["request"], one["answer"]) for one in case.input["earlier"]])
                while result.waiting_on is not None and not refused and not over_cap:
                    answer = answers(case, result.waiting_on)
                    if answer is None:
                        raise RunPaused(f"{run_id} asks: {result.waiting_on.question}")
                    result = await own.answer(context, run_id, answer)
        except Exception as failed:
            # A product may tell its model of any failure, so what was refused is read from the lists, raised or not.
            _refuse(run_id, refused, over_cap, cap_usd, failed)
            raise
        _refuse(run_id, refused, over_cap, cap_usd)
        return _answer(run_id, result)

    return agent


def _refuse(run_id: str, refused: list[str], over_cap: list[str], cap_usd: float, cause: Exception | None = None) -> None:
    if refused:
        raise ToolRefused(f"{run_id} called {', '.join(dict.fromkeys(refused))}, which this eval may not run "
                          "(`may_run`)") from cause
    if over_cap:
        raise RunStopped(f"{run_id}: the eval's cap of ${cap_usd:g} has too little left for its next call") from cause


def _answer(run_id: str, result: RunResult) -> Any:
    if result.outcome is not RunOutcome.COMPLETE:
        said = str(getattr(result.state["messages"][-1], "text", "")).partition("\n")[0]
        raise RunStopped(f"{run_id} ended {result.outcome}: {said or 'it said nothing'}")
    return the_answer_in(result.state)


def _alike(question: str) -> str:
    return " ".join(question.split()).casefold()


class _Noting:
    """The eval's one record of what was spent, as one case's run sees it: it notes what that run was refused."""

    def __init__(self, spending: InMemorySpend, refused: list[str]) -> None:
        self._spending, self._refused = spending, refused
        self.settle, self.counted = spending.settle, spending.counted

    def hold(self, key: str, nano: int, *, model: str, **rest: Any) -> Any:
        passed = self._spending.hold(key, nano, model=model, **rest)
        if passed is not None:
            self._refused.append(model)
        return passed


def _own_door(door: AgentDoor, allowed: frozenset[str], refused: list[str]) -> AgentDoor:
    """The product's door for one case: the same agent, with nothing kept from another run and nothing charged.
    Its usage still goes to the product's sink, under a name of its own."""
    from langgraph.store.memory import InMemoryStore

    from rag_wright.harness.liveness import InMemoryRuns

    workers = tuple(_Restricted(worker, allowed, refused) for worker in door.definition.workers)
    return dataclasses.replace(door, definition=dataclasses.replace(door.definition, workers=workers), checkpointer=None,
                               store=None if door.store is None else InMemoryStore(), runs=InMemoryRuns(),
                               paywall=None, pricing=None, name=f"{door.name}/eval")


@dataclass(frozen=True, slots=True)
class _Restricted:
    """A worker's factory whose tools are refused unless `allowed`. Two of one worker are equal, so what is derived from a
    definition's workers is derived once for all the cases."""

    worker: Any
    allowed: frozenset[str]
    refused: list[str] = field(compare=False)

    def __call__(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self._spec(self.worker(*args, **kwargs))

    def _spec(self, spec: dict[str, Any]) -> dict[str, Any]:
        kept = {**spec, "tools": [tool if tool.name in self.allowed else self._refusing(tool) for tool in spec["tools"]]}
        return {**kept, "pattern": self._pattern(spec["pattern"])} if "pattern" in spec else kept

    def _pattern(self, pattern: Route | Cascade) -> Route | Cascade:
        """The pattern with its specialists' tools restricted as well; a member that is a model id uses the worker's."""
        def member(one: Any) -> Any:
            if isinstance(one, Route | Cascade):
                return self._pattern(one)
            return self._spec(one) if isinstance(one, dict) else one

        return dataclasses.replace(pattern, members={name: member(one) for name, one in pattern.members.items()})

    def _refusing(self, tool: Any) -> StructuredTool:
        """What the model sees of `tool`, over a body that never reaches it."""
        def refuse(**_arguments: Any) -> None:
            self.refused.append(tool.name)
            raise ToolRefused(f"{tool.name} may not run in this eval")

        async def arefuse(**arguments: Any) -> None:
            refuse(**arguments)

        return StructuredTool(name=tool.name, description=tool.description, args_schema=tool.args_schema,
                              metadata=tool.metadata, func=refuse, coroutine=arefuse)
