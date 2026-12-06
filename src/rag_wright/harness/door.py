"""A product's agent behind one door, with or without its chat-manager.

**What a surface needs from an agent is three calls**: ask it something, answer what it asked, read where a run
got to. `AgentDoor` gives exactly those, and a surface (the MCP server in `harness.mcp`, a route, a job) depends on
nothing else -- not on which tier the agent opens with, how a tier is built, or what a run carries between its
paused and resumed halves.

**Which tier opens a run is configuration, not code.** `entry` names it: `"chat_manager"` (the tier a person talks
to, with the orchestrator beneath it) or `"orchestrator"` (the planning tier and its workers, for a caller that is
itself an agent and has no conversation to hold). It is a string so a product's settings file can carry it, and it
is checked against `ENTRIES` when the door is made, not when the first run fails. Nothing else changes between the
two: the same definition, workers, tools, budgets and scope.

**An agent is built per call, because its tools are bound to the run's scope.** What a run carries between its
calls -- the decisions it recorded, what it spent, what it called -- is kept here by the run's thread, so a
resume is built with the same records as the half that paused. They are kept while the run waits and dropped when it
stops waiting, and they live in this process: after a restart a resume still finds the run's state in a durable
checkpointer, but starts with fresh records.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from rag_wright.harness.runs import RunResult, read_run, resume_run, start_run, thread_for
from rag_wright.harness.scope import RunScope, validate_scope


def _chat_manager(*args: Any, **kwargs: Any) -> Any:
    from rag_wright.harness.agent import build_chat_agent

    return build_chat_agent(*args, **kwargs)


def _orchestrator(*args: Any, **kwargs: Any) -> Any:
    from rag_wright.harness.tiers import build_orchestrator

    return build_orchestrator(*args, **kwargs)


#: The tiers a run may open with, by the name a product's configuration uses.
ENTRIES: dict[str, Callable[..., Any]] = {"chat_manager": _chat_manager, "orchestrator": _orchestrator}


class NoSuchRun(LookupError):
    """No run by that id in this scope (never started, or another scope's)."""


class NotWaiting(RuntimeError):
    """The run is not waiting on an answer, so there is nothing to resume."""


@dataclass
class AgentDoor:
    """One product's agent, opened at the tier `entry` names, for any surface to drive."""

    definition: Any
    #: `(context) -> resources`: the product's per-run resource bundle, opaque here.
    resources_for: Callable[[Any], Any]
    settings: Any = None
    #: Which tier opens a run: a key of `ENTRIES`.
    entry: str = "chat_manager"
    #: The run's state between calls. **Pass a durable one when served**; the default keeps runs in this process.
    checkpointer: Any = None
    #: Memory and held results (the chat-manager's long-term memory; every tier's large results).
    store: Any = None
    #: A model for every tier, for tests; production leaves it to `definition.model_id_for`.
    model: Any = None
    #: `{published path: text}`: the product's authored skills, seeded into every run.
    skills: dict[str, str] | None = None
    accounting: Any = None
    _carried: dict[str, dict[str, Any]] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.entry not in ENTRIES:
            raise ValueError(f"entry {self.entry!r} is not a tier a run can open with; choose one of {sorted(ENTRIES)}")
        if self.checkpointer is None:
            from langgraph.checkpoint.memory import InMemorySaver

            # One saver for the door's life: a resume must find what the paused call checkpointed.
            self.checkpointer = InMemorySaver()

    def _agent(self, context: RunScope, run_id: str) -> Any:
        from rag_wright.harness.budget import WhatTheRunSpent
        from rag_wright.harness.decisions import WhatTheRunDecided
        from rag_wright.harness.seen import WhatTheRunCalled

        validate_scope(context)
        carried = self._carried.setdefault(thread_for(context, run_id), {
            "ledger": WhatTheRunDecided(points=self.definition.decision_points),
            "spent": WhatTheRunSpent(), "seen": WhatTheRunCalled()})
        return ENTRIES[self.entry](context, self.resources_for(context), self.settings, definition=self.definition,
                                   model=self.model, checkpointer=self.checkpointer, store=self.store, **carried)

    async def ask(self, context: RunScope, message: str, *, run_id: str | None = None) -> RunResult:
        """Start a run, or a further turn of `run_id`'s; what became of it, read back."""
        import uuid

        identity = run_id or uuid.uuid4().hex
        await start_run(self._agent(context, identity), context, message=message, run_id=identity,
                        settings=self.settings, accounting=self.accounting, skills=self.skills)
        return await self._settled(context, identity)

    async def answer(self, context: RunScope, run_id: str, answer: Any) -> RunResult:
        """Give a paused run its answer. Raises `NoSuchRun`, or `NotWaiting` when it asked nothing."""
        if (await self.read(context, run_id)).waiting_on is None:
            raise NotWaiting(f"run {run_id!r} is not waiting on an answer")
        await resume_run(self._agent(context, run_id), context, answer=answer, run_id=run_id,
                         settings=self.settings, accounting=self.accounting)
        return await self._settled(context, run_id)

    async def _settled(self, context: RunScope, run_id: str) -> RunResult:
        """The run read back; its carried records dropped unless it waits to be resumed."""
        result = await self.read(context, run_id)
        if result.waiting_on is None:
            self._carried.pop(thread_for(context, run_id), None)
        return result

    async def read(self, context: RunScope, run_id: str) -> RunResult:
        """Where a run got to. Raises `NoSuchRun` for no run by that id in this scope."""
        found = await read_run(self._agent(context, run_id), context, run_id=run_id)
        if found is None:
            self._carried.pop(thread_for(context, run_id), None)
            raise NoSuchRun(f"no run {run_id!r} in this scope")
        return found
