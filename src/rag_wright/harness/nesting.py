"""Harnesses nest: a worker invokes another agent capability by name (ADR-0161).

`agent_tool(slug, resources)` is a worker's tool whose arguments are that agent's input contract and whose result is
its output contract. The agent it invokes may be a whole harness -- its own orchestrator and workers -- and runs:

- **under the caller's scope**, on a thread keyed under the caller's run (`<caller's run>.<slug>.<call id>`);
- **within the caller's limits**: one level deeper (past `rag_wright.api.MAX_AGENT_DEPTH` it is degraded, not run,
  which is also what stops an agent that ends up invoking itself), the caller's deadline, and no more model calls than
  the calling worker has left of its share of the run's budget;
- **with its spend counted as the caller's**: each model call is claimed from the calling worker's share before it is
  made, so agents running together cannot pass it between them, and its tokens join the worker's tally.

**Its question is the caller's question.** When it pauses for a person, the caller's run pauses with that question
(the harness's interrupt), and the person's answer resumes it. Resuming replays the tool from the top, so each step of
the nested agent is remembered by its run and made once: the replay is served the step's result, not a second run.
The memory is this process's, as the door's run records are, and is dropped when the nested agent finishes.
"""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable, Iterator
from contextvars import ContextVar
from typing import Any

from langchain_core.tools import StructuredTool
from langgraph.prebuilt import ToolRuntime

#: The pause a nested agent's question makes, as `Pending.kind`.
NESTED_AGENT = "nested_agent"

#: The limits the agent running now was given (`None` at the top: nothing is nested).
_WITHIN: ContextVar[Any] = ContextVar("rag_wright_agent_within", default=None)

#: Each nested run's steps so far (`AgentResult`s), so a replayed tool is served them rather than re-running them.
_STEPS: dict[str, list[Any]] = {}


@contextlib.contextmanager
def running_within(limits: Any) -> Iterator[None]:
    """While an agent runs, the limits it was given, for the agents it nests to inherit."""
    token = _WITHIN.set(limits)
    try:
        yield
    finally:
        _WITHIN.reset(token)


def callers_meter() -> Any:
    """In a nested agent, the meter on the share of the worker that invoked it (`AgentLimits.meter`); else `None`."""
    return getattr(_WITHIN.get(), "meter", None)


def agent_tool(slug: str, resources: Any, *, name: str | None = None, description: str | None = None) -> StructuredTool:
    """The agent capability `slug` as a worker's tool: its input contract in, its output contract (or degrade value)
    out. `resources` is what its factory is given, as `ainvoke_agent(resources=)`."""
    from rag_wright.api import agent_contracts, capability_index

    return _agent_tool(slug, resources, agent_contracts(slug)[0], name or slug,
                       description or capability_index()[slug]["description"], share=None)


def _agent_tool(slug: str, resources: Any, given: Any, name: str, description: str, *, share: Any) -> StructuredTool:
    """The tool, its agent held to `share`: the calling worker's `SpendTheRunBudget`, or `None` until it is budgeted."""

    async def invoke(runtime: ToolRuntime, **inputs: Any) -> dict:
        from rag_wright.api import AgentLimits, ainvoke_agent
        from rag_wright.harness.clarify import interrupt

        caller = _WITHIN.get()
        thread = str(((runtime.config or {}).get("configurable") or {}).get("thread_id", ""))
        meter = share.meter(thread) if share is not None else None
        limits = AgentLimits(depth=(caller.depth if caller is not None else 0) + 1,
                             deadline=caller.deadline if caller is not None else None,
                             model_calls=meter.left() if meter is not None else None, scope=runtime.context,
                             parent_run=thread, chain=caller.chain if caller is not None else (), meter=meter)
        run = f"{thread}.{slug}.{runtime.tool_call_id}"
        steps = _STEPS.setdefault(run, [])

        async def step(index: int, make: Callable[[], Awaitable[Any]]) -> Any:
            if index < len(steps):
                return steps[index]
            steps.append(result := await make())
            if meter is not None:
                meter.settle(result.spent)
            return result

        result = await step(0, lambda: ainvoke_agent(slug, inputs, resources=resources, run_id=run, limits=limits))
        index = 1
        while result.status == "suspended":
            answer = interrupt({"question": result.question, "needs": list(result.needs), "kind": NESTED_AGENT})
            asked = result
            result = await step(index, lambda: ainvoke_agent(slug, {}, resources=resources, run_id=asked.run_id,
                                                             answer=answer, limits=limits))
            index += 1
        _STEPS.pop(run, None)
        output = result.output.model_dump() if result.output is not None else None
        if result.status == "done":
            return output
        degraded = {"status": "degraded", "outcome": result.outcome, "output": output}
        if result.question:  # it needed something it may not pause to ask for: say what, so the caller can supply it
            degraded["needed"] = result.question
        return degraded

    invoke.__annotations__["runtime"] = ToolRuntime
    tool = StructuredTool.from_function(coroutine=invoke, name=name, args_schema=given, description=description)
    tool.metadata = {**(tool.metadata or {}),
                     "bind_budget": lambda share: _agent_tool(slug, resources, given, name, description, share=share)}
    return tool


def bind_budget(tools: list[Any], share: Any) -> list[Any]:
    """A worker's tools, each agent tool made again on the worker's share of the run's budget (its
    `SpendTheRunBudget`): what a nested agent may spend is what the worker has left, and its spend is the worker's.
    Made again, not changed in place: the members of a pattern share the worker's tools, each with a tally of its own."""
    binds = [(getattr(tool, "metadata", None) or {}).get("bind_budget") for tool in tools]
    return [tool if bind is None else bind(share) for tool, bind in zip(tools, binds, strict=True)]
