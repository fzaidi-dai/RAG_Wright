"""A product's agent behind one door, with or without its chat-manager.

**What a surface needs from an agent is three calls**: ask it something, answer what it asked, read where a run
got to. `AgentDoor` gives exactly those, and a surface (the MCP server in `harness.mcp`, a route, a job) depends on
nothing else -- not on which tier the agent opens with, how a tier is built, or what a run carries between its
paused and resumed halves.

**Which tier opens a run is configuration, not code.** `entry` names it: `"chat_manager"` (the tier a person talks
to, with the orchestrator beneath it), `"orchestrator"` (the planning tier and its workers, for a caller that is
itself an agent and has no conversation to hold) or `"worker"` with `worker=` (one worker as the whole agent). It is a string so a product's settings file can carry it, and it
is checked against `ENTRIES` when the door is made, not when the first run fails. Nothing else changes between the
two: the same definition, workers, tools, budgets and scope.

**An agent is built per call, because its tools are bound to the run's scope.** What a run carries between its
calls -- the decisions it recorded, what it spent, what it called -- is kept here by the run's thread, so a
resume is built with the same records as the half that paused. They are kept while the run waits and dropped when it
stops waiting, and they live in this process: after a restart a resume still finds the run's state in a durable
checkpointer, but starts with fresh records.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import time
import uuid
from collections.abc import Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from rag_wright.harness.events import RunEvent, translate
from rag_wright.harness.liveness import InMemoryRuns, Live, RunRegistry
from rag_wright.harness.runs import (RunResult, read_run, resume_run, start_run, stream_resume, stream_run,
                                     thread_for)
from rag_wright.harness.scope import RunScope, validate_scope

logger = logging.getLogger(__name__)

#: `(event) -> None`: told each event of a run as it happens.
OnEvent = Callable[[RunEvent], Any]


def _chat_manager(*args: Any, **kwargs: Any) -> Any:
    from rag_wright.harness.agent import build_chat_agent

    return build_chat_agent(*args, **kwargs)


def _orchestrator(*args: Any, **kwargs: Any) -> Any:
    from rag_wright.harness.tiers import build_orchestrator

    return build_orchestrator(*args, opens_the_run=True, **kwargs)


def _worker(context: Any, resources: Any, settings: Any, *, definition: Any, model: Any = None, checkpointer: Any = None,
            store: Any = None, ledger: Any = None, spent: Any = None, seen: Any = None, worker: str) -> Any:
    """One named worker as the whole agent (ADR-0161): built as the orchestrator builds it -- the run's call records
    and budget -- and compiled standalone, then given the door's checkpointer and store and the definition's context
    schema, so it is read back and resumed like any tier and carries the run's scope."""
    from rag_wright.harness.budget import WhatTheRunSpent
    from rag_wright.harness.decider import Decider
    from rag_wright.harness.patterns import build_pattern
    from rag_wright.harness.seen import WhatTheRunCalled
    from rag_wright.harness.shown import shows_its_views
    from rag_wright.harness.workers import build_worker

    specs = {spec["name"]: spec for spec in (factory(context, resources, ledger) for factory in definition.workers)}
    if worker not in specs:
        raise ValueError(f"no worker {worker!r} in this definition; its workers are {sorted(specs)}")
    spec = specs[worker]
    calls = seen if seen is not None else WhatTheRunCalled()
    tally = spent if spent is not None else WhatTheRunSpent()
    products = None if model is not None else definition.model_id_for(settings)

    def build(one: dict[str, Any], tier: str) -> Any:
        return build_worker(shows_its_views(calls.keep_the_workers(one), definition), settings, model=model,
                            model_id=products, spent=tally, budget=definition.budget, tier=tier)

    child = (build_pattern(spec, build=build, spent=tally, budget=definition.budget,
                           decider=Decider(ledger=ledger), model_id=products, context_schema=definition.context_schema)
             if "pattern" in spec else build(spec, worker))
    # **The report is the product's own type**, which the state schema does not name, so LangGraph's checkpointer is
    # told of it here, whichever saver the door holds; one not told warns now and will refuse it (PS-108)
    if checkpointer is not None and hasattr(checkpointer, "with_allowlist"):
        report = spec["response_format"]  # the class, or a `ToolStrategy` holding it (a class's `.schema` is a method)
        checkpointer = checkpointer.with_allowlist(_types_in(report if isinstance(report, type) else report.schema))
    return child.copy(update={"checkpointer": checkpointer, "store": store,
                              "context_schema": definition.context_schema})


def _types_in(model: Any) -> set[tuple[str, str]]:
    """`(module, name)` of a pydantic report type and of every pydantic type its fields hold, nested or in a list."""
    import typing

    from pydantic import BaseModel

    found: set[tuple[str, str]] = set()

    def visit(annotation: Any) -> None:
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            key = (annotation.__module__, annotation.__name__)
            if key not in found:
                found.add(key)
                for field in annotation.model_fields.values():
                    visit(field.annotation)
        for argument in typing.get_args(annotation):
            visit(argument)

    visit(model)
    return found


#: The tiers a run may open with, by the name a product's configuration uses. `worker` also takes the worker's name.
ENTRIES: dict[str, Callable[..., Any]] = {"chat_manager": _chat_manager, "orchestrator": _orchestrator,
                                          "worker": _worker}


class NoSuchRun(LookupError):
    """No run by that id in this scope (never started, or another scope's)."""


class NotWaiting(RuntimeError):
    """The run is not waiting on an answer, so there is nothing to resume."""


class RunBusy(RuntimeError):
    """A call is working on the run now; ask or answer it once that call has finished."""


@dataclass
class AgentDoor:
    """One product's agent, opened at the tier `entry` names, for any surface to drive."""

    definition: Any
    #: `(context) -> resources`: the product's per-run resource bundle, opaque here.
    resources_for: Callable[[Any], Any]
    settings: Any = None
    #: Which tier opens a run: a key of `ENTRIES`.
    entry: str = "chat_manager"
    #: With `entry="worker"`, the worker that is the whole agent (checked against the definition on the first run).
    worker: str | None = None
    #: The run's state between calls. **Pass a durable one when served**; the default keeps runs in this process.
    checkpointer: Any = None
    #: Memory and held results (the chat-manager's long-term memory; every tier's large results).
    store: Any = None
    #: A model for every tier, for tests; production leaves it to `definition.model_id_for`.
    model: Any = None
    #: `{published path: text}`: the product's authored skills, seeded into every run.
    skills: dict[str, str] | None = None
    accounting: Any = None
    #: Where each run segment's `UsageRecord` goes (ADR-0162): a `rag_wright.api.UsageSink`. Every segment is metered
    #: whether or not one is given; a served call returns its segments' records in its `_meta`.
    usage: Any = None
    #: What usage records name this agent: its capability slug, when it is one.
    name: str = "agent"
    #: How its runs are charged (ADR-0162): a `rag_wright.api.Paywall`, with the run's `pricing` (a `Pricing`). A start
    #: pays `per_call` and its metered cost, each resume its metered cost; a run the paying account cannot cover is
    #: refused with `PaymentRequired` before it starts. Neither: free.
    paywall: Any = None
    pricing: Any = None
    #: Whether a run is still going. **Pass a `ValkeyRuns` when several server processes share the runs**; the
    #: default knows only this process's.
    runs: RunRegistry = field(default_factory=InMemoryRuns)
    #: `{tool name: Pricing}`: what a call from a view (`call_from_view`) is charged, with `paywall` (ADR-0166). A tool
    #: not named is metered and free, as on `build_operations_mcp`.
    tool_pricing: dict[str, Any] = field(default_factory=dict)
    #: What its model calls may cost in a day, a week or a month (a `rag_wright.api.SpendLimits`), for the deployment and
    #: each tenant. A tier that reaches a cap ends naming it, with what came back. `None`: no caps.
    spend: Any = None
    _carried: dict[str, dict[str, Any]] = field(default_factory=dict, init=False, repr=False)
    _background: set[Any] = field(default_factory=set, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.entry not in ENTRIES:
            raise ValueError(f"entry {self.entry!r} is not a tier a run can open with; choose one of {sorted(ENTRIES)}")
        if (self.entry == "worker") != bool(self.worker):
            raise ValueError("a worker entry names its worker (worker=...), and only a worker entry does")
        if self.checkpointer is None:
            from langgraph.checkpoint.memory import InMemorySaver
            from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

            # One saver for the door's life: a resume must find what the paused call checkpointed. **Strict, as
            # LangGraph says its default will be**: a type is read back only when the graph's schema or the door names
            # it (a worker's report, PS-108), so a type nothing named fails here, not on the day the default changes.
            self.checkpointer = InMemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=None))

    def _agent(self, context: RunScope, run_id: str, budget: Any = None) -> Any:
        """The agent for one call of `run_id`. `budget` replaces the definition's for this run (a nested agent's
        share of what its caller has left), and is kept with the run's records so its resume has it too."""
        from rag_wright.harness.budget import WhatTheRunSpent
        from rag_wright.harness.decisions import WhatTheRunDecided
        from rag_wright.harness.seen import WhatTheRunCalled

        validate_scope(context)
        carried = self._carried.setdefault(thread_for(context, run_id), {
            "ledger": WhatTheRunDecided(points=self.definition.decision_points),
            "spent": WhatTheRunSpent(), "seen": WhatTheRunCalled()})
        if budget is not None:
            carried["budget"] = budget
        records = {key: value for key, value in carried.items() if key != "budget"}
        definition = (dataclasses.replace(self.definition, budget=carried["budget"]) if "budget" in carried
                      else self.definition)
        named = {"worker": self.worker} if self.entry == "worker" else {}
        return ENTRIES[self.entry](context, self.resources_for(context), self.settings, definition=definition,
                                   model=self.model, checkpointer=self.checkpointer, store=self.store, **records,
                                   **named)

    async def ask(self, context: RunScope, message: str, *, run_id: str | None = None,
                  on_event: OnEvent | None = None, budget: Any = None,
                  earlier: Sequence[tuple[str, str]] = ()) -> RunResult:
        """Start a run, or a further turn of `run_id`'s, and wait for it; what became of it, read back. `on_event` is
        told each event as it happens; `budget` replaces the definition's for this run. `earlier` starts a run that goes on
        from a conversation held elsewhere: what was asked and what was answered, turn by turn. Raises `RunBusy` when a call
        is working on `run_id` now."""
        identity = run_id or uuid.uuid4().hex
        async with self._working(context, identity):
            await self._start(context, identity, message, on_event, budget, earlier=earlier)
        return await self._settled(context, identity)

    async def answer(self, context: RunScope, run_id: str, answer: Any, *,
                     on_event: OnEvent | None = None) -> RunResult:
        """Give a paused run its answer and wait for it. Raises `NoSuchRun`, `NotWaiting` when it asked nothing, or
        `RunBusy`."""
        async with self._working(context, run_id):
            await self._waiting(context, run_id)
            await self._resume(context, run_id, answer, on_event)
        return await self._settled(context, run_id)

    async def start(self, context: RunScope, message: str, *, run_id: str | None = None) -> str:
        """`ask` without waiting: the run goes on in this process and its id comes back at once. Read it with
        `live` and `read`; a failure is kept as `live(...).error`."""
        identity = run_id or uuid.uuid4().hex
        await self._claim(context, identity)
        reserved = await self._reserved(context, identity, starts=True)
        self._in_background(context, identity, self._start(context, identity, message, None, None, reserved))
        return identity

    async def resume(self, context: RunScope, run_id: str, answer: Any) -> str:
        """`answer` without waiting. Raises as `answer` does, before anything runs."""
        await self._claim(context, run_id)
        try:
            await self._waiting(context, run_id)
        except BaseException:
            await self.runs.end(thread_for(context, run_id))
            raise
        reserved = await self._reserved(context, run_id, starts=False)
        self._in_background(context, run_id, self._resume(context, run_id, answer, None, reserved))
        return run_id

    async def live(self, context: RunScope, run_id: str) -> Live:
        """Whether a call is working on the run now, and the error its last attempt ended with."""
        validate_scope(context)
        return await self.runs.live(thread_for(context, run_id))

    async def read(self, context: RunScope, run_id: str) -> RunResult:
        """Where a run got to. Raises `NoSuchRun` for no run by that id in this scope."""
        found = await read_run(self._agent(context, run_id), context, run_id=run_id)
        if found is None:
            self._carried.pop(thread_for(context, run_id), None)
            raise NoSuchRun(f"no run {run_id!r} in this scope")
        return found

    # --- hosting the views in the product's own chat (ADR-0166) ----------------------------------------

    def view_resource(self, tool: str) -> dict[str, Any]:
        """The page of `tool`'s view, as an MCP host reads it: `uri`, `mimeType`, `text` (the HTML) and `_meta.ui` (the
        CSP, permissions and border its sandboxed frame is built with). Raises `KeyError` for a tool with no view."""
        from rag_wright.api.views import view_page

        if tool not in self.definition.views:
            raise KeyError(f"tool {tool!r} has no view")
        return view_page(self.name, tool, self.definition.views[tool])

    async def call_from_view(self, context: RunScope, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Run `tool` for a view (its `tools/call`), under the caller's scope, built as a run builds it: metered, and
        charged with `paywall` at `tool_pricing`. Returns the call's result as an MCP host passes it to the view
        (`content`, `structuredContent`, `isError`), a viewed tool's output drawn for its view. A failure the product
        explains (`definition.message_for`) is an error result; any other is raised.

        Raises `PermissionError` for a tool the surface does not offer this scope, or whose view hides it from views
        (`visibility=["model"]`), and `PaymentRequired` for a priced call the account cannot cover."""
        import json

        from rag_wright.api import metered, spend_scope
        from rag_wright.api.views import drawn

        validate_scope(context)
        view = self.definition.views.get(tool)
        if view is not None and "app" not in view.visibility:
            raise PermissionError(f"tool {tool!r} is the model's only: its view does not let a view call it")
        surface, resources = self.definition.surface, self.resources_for(context)
        # an MCP surface's tools only a view may call (`visibility: ["app"]`) are never the model's, so not in `build`
        offered = [*surface.build(context, resources), *getattr(surface, "app_tools", lambda c, r: [])(context, resources)]
        found = next((t for t in offered if t.name == tool), None)
        if found is None:
            raise PermissionError(f"no tool {tool!r} a view may call in this scope")
        try:
            with spend_scope(self.spend, context):
                async with metered(self.usage, scope=context, caller=getattr(context, "caller", None),
                                   capability=f"{self.name}/{tool}", run_id=None, paywall=self.paywall,
                                   pricing=self.tool_pricing.get(tool)):
                    output = await found.ainvoke(arguments)
        except Exception as error:  # noqa: BLE001 - told to the view only when the product explains it
            told = self.definition.message_for(error)
            if told is None:
                raise
            return {"content": [{"type": "text", "text": told}], "isError": True}
        if view is not None:
            structured, text = drawn(view, output)
        else:
            structured = output if isinstance(output, dict) else {"result": output}
            text = json.dumps(output, default=str)
        return {"content": [{"type": "text", "text": text}], "structuredContent": structured, "isError": False}

    # --- the work, with and without a caller waiting on it ---------------------------------------------

    async def _start(self, context: RunScope, run_id: str, message: str, on_event: OnEvent | None,
                     budget: Any = None, reserved: str | None = None, earlier: Sequence[tuple[str, str]] = ()) -> None:
        async with self._metered(context, run_id, starts=True, reserved=reserved):
            await self._start_unmetered(context, run_id, message, on_event, budget, earlier)

    async def _start_unmetered(self, context: RunScope, run_id: str, message: str, on_event: OnEvent | None,
                               budget: Any, earlier: Sequence[tuple[str, str]]) -> None:
        agent = self._agent(context, run_id, budget)
        if on_event is None:
            await start_run(agent, context, message=message, run_id=run_id, settings=self.settings,
                            accounting=self.accounting, skills=self.skills, earlier=earlier)
            return
        await _told(stream_run(agent, context, message=message, run_id=run_id, settings=self.settings,
                               accounting=self.accounting, skills=self.skills, earlier=earlier), on_event)

    async def _resume(self, context: RunScope, run_id: str, answer: Any, on_event: OnEvent | None,
                      reserved: str | None = None) -> None:
        async with self._metered(context, run_id, starts=False, reserved=reserved):
            await self._resume_unmetered(context, run_id, answer, on_event)

    @asynccontextmanager
    async def _metered(self, context: RunScope, run_id: str, *, starts: bool, reserved: str | None = None):
        """One run segment metered, charged (ADR-0162) and held to the spend caps: where the work runs, so a run in the
        background is counted fully. `reserved` is its hold, when one was made before the work went to the background."""
        from rag_wright.api import metered, spend_scope

        with spend_scope(self.spend, context):
            async with metered(self.usage, scope=context, caller=getattr(context, "caller", None), capability=self.name,
                               run_id=run_id, paywall=self.paywall, pricing=self.pricing, starts=starts,
                               reserved=reserved):
                yield

    async def _reserved(self, context: RunScope, run_id: str, *, starts: bool) -> str | None:
        """Hold a background segment's credits now, so a run that cannot be paid for is refused at once (and its claim
        released) rather than failing where nobody waits."""
        from rag_wright.api import reserve

        try:
            return await reserve(self.paywall, self.pricing, scope=context, run_id=run_id, starts=starts)
        except BaseException:
            await self.runs.end(thread_for(context, run_id))
            raise

    async def _resume_unmetered(self, context: RunScope, run_id: str, answer: Any, on_event: OnEvent | None) -> None:
        agent = self._agent(context, run_id)
        if on_event is None:
            await resume_run(agent, context, answer=answer, run_id=run_id, settings=self.settings,
                             accounting=self.accounting)
            return
        await _told(stream_resume(agent, context, answer=answer, run_id=run_id, settings=self.settings,
                                  accounting=self.accounting), on_event)

    async def _waiting(self, context: RunScope, run_id: str) -> None:
        if (await self.read(context, run_id)).waiting_on is None:
            raise NotWaiting(f"run {run_id!r} is not waiting on an answer")

    async def _claim(self, context: RunScope, run_id: str) -> None:
        validate_scope(context)
        if not await self.runs.begin(thread_for(context, run_id)):
            raise RunBusy(f"run {run_id!r} is being worked on now")

    @asynccontextmanager
    async def _working(self, context: RunScope, run_id: str):
        await self._claim(context, run_id)
        async with self._kept_alive(context, run_id):
            yield

    @asynccontextmanager
    async def _kept_alive(self, context: RunScope, run_id: str):
        """Beat while the work runs; end the mark when it stops, with the error when it failed."""
        key = thread_for(context, run_id)

        async def beat() -> None:
            while True:
                await asyncio.sleep(self.runs.beat_every_s)
                await self.runs.beat(key)

        beating = asyncio.create_task(beat())
        error: str | None = None
        try:
            yield
        except BaseException as exc:
            error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            beating.cancel()
            await self.runs.end(key, error)

    def _in_background(self, context: RunScope, run_id: str, work: Any) -> None:
        async def run() -> None:
            async with self._kept_alive(context, run_id):
                await work
            await self._settled(context, run_id)

        task = asyncio.create_task(run())
        self._background.add(task)  # held, or the loop may drop it mid-run
        task.add_done_callback(_finished(self._background))

    async def _settled(self, context: RunScope, run_id: str) -> RunResult:
        """The run read back; its carried records dropped unless it waits to be resumed."""
        result = await self.read(context, run_id)
        if result.waiting_on is None:
            self._carried.pop(thread_for(context, run_id), None)
        return result


async def _told(stream: Any, on_event: OnEvent) -> None:
    async for _, namespace, mode, chunk in stream:
        for event in translate(namespace, mode, chunk):
            outcome = on_event(event)
            if asyncio.iscoroutine(outcome):
                await outcome


def _finished(background: set[Any]) -> Callable[[Any], None]:
    def done(task: Any) -> None:
        background.discard(task)
        if not task.cancelled() and task.exception() is not None:
            logger.warning("harness_background_run_failed", exc_info=task.exception())
    return done


class AgentCapability:
    """An `AgentDoor` as an agent capability's port (ADR-0161): what an agent's `impl_ref` factory returns, for
    `rag_wright.api.ainvoke_agent`.

    The typed input becomes the run's opening message (`message_for`, by default its JSON); the run's output is read
    back as plain data for the output contract (`read_output`, by default the worker's report on a `worker` entry,
    else the last answer put into `output` by `rag_wright.api.answer_as`).
    """

    def __init__(self, door: AgentDoor, context: RunScope, *, output: type, message_for: Callable[[Any], str] | None = None,
                 read_output: Callable[[RunResult], dict | None] | None = None) -> None:
        self.door, self.context, self.output = door, context, output
        self._message_for = message_for or (lambda inputs: inputs.model_dump_json())
        self._read_output = read_output or self._report_or_answer

    async def ask(self, inputs: Any, *, run_id: str | None = None, limits: Any = None,
                  on_event: OnEvent | None = None) -> Any:
        """Run the agent on `inputs`, within `limits` when it is nested (ADR-0161): under the caller's scope, held to
        what the caller has left of its model calls and its deadline, its spend reported for the caller to count.
        `on_event` is told each run event as it happens."""
        budget = self._budget_within(limits)
        if budget == "spent":
            return self._stopped(run_id, "budget")
        return await self._within(limits, run_id, self.door.ask(self._context(limits), self._message_for(inputs),
                                                                 run_id=run_id, budget=budget, on_event=on_event))

    async def answer(self, run_id: str, answer: Any, *, limits: Any = None, on_event: OnEvent | None = None) -> Any:
        return await self._within(limits, run_id, self.door.answer(self._context(limits), run_id, answer,
                                                                    on_event=on_event))

    async def read(self, run_id: str, *, limits: Any = None) -> Any:
        """Where the run got to, as a turn (`rag_wright.api.aread_agent`), under `limits.scope` when given."""
        return self._turn(await self.door.read(self._context(limits), run_id))

    def _context(self, limits: Any) -> Any:
        return limits.scope if limits is not None and limits.scope is not None else self.context

    def _budget_within(self, limits: Any) -> Any:
        """This run's budget when a caller's remaining model calls are smaller than the definition's; `"spent"` when
        they leave the agent too few to run at all."""
        own = self.door.definition.budget
        if limits is None or limits.model_calls is None or limits.model_calls >= own.model_calls:
            return None
        if limits.model_calls <= 2 * own.reserve:
            return "spent"
        return dataclasses.replace(own, model_calls=limits.model_calls)

    async def _within(self, limits: Any, run_id: str | None, call: Any) -> Any:
        from rag_wright.api import measure_usage
        from rag_wright.harness.nesting import running_within

        deadline = limits.deadline if limits is not None else None
        with measure_usage() as usage, running_within(limits):
            try:
                result = await (asyncio.wait_for(call, max(0.0, deadline - time.time())) if deadline else call)
            except TimeoutError:
                return self._stopped(run_id, "deadline")
        spent = {"model_calls": usage.calls, "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens}
        return dataclasses.replace(self._turn(result), spent=spent)

    @staticmethod
    def _stopped(run_id: str | None, outcome: str) -> Any:
        from rag_wright.api import AgentTurn

        return AgentTurn(run_id or "", outcome=outcome)

    def _turn(self, result: RunResult) -> Any:
        from rag_wright.api import AgentTurn

        waiting = result.waiting_on
        outcome = str(result.outcome) if result.outcome is not None else None
        if waiting is not None:
            return AgentTurn(result.run_id, question=waiting.question, needs=waiting.needs, outcome=outcome)
        return AgentTurn(result.run_id, output=self._read_output(result), outcome=outcome)

    def _report_or_answer(self, result: RunResult) -> dict | None:
        report = result.state.get("structured_response")
        if report is not None:
            return report.model_dump() if hasattr(report, "model_dump") else dict(report)
        if self.door.entry == "worker":
            return None  # a worker's output is its report; without one, nothing to convert
        from rag_wright.api import answer_as

        messages = result.state.get("messages") or []
        return answer_as(self.output, str(messages[-1].content) if messages else "",
                         model_id=self.door.definition.model_id_for(self.door.settings))
