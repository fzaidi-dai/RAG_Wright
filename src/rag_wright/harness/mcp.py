"""A product's agent as an MCP server, for other agents to call.

Three tools over an `AgentDoor`: `ask` starts a run (or a further turn of one), `answer` gives a paused run what
it asked for, `status` reads where a run got to. Each returns one envelope:

    {"run_id", "outcome", "answer", "waiting_on": {"kind", "question", "needs"} | None, "finished": [...]}

**A pause is returned, not held open.** When a run stops on a question -- the chat-manager's own, or the workers'
needs the orchestrator batched -- the call returns `outcome: "waiting_on_a_person"` with the question, and the
caller (a person behind an agent, or the agent itself) sends `answer`. That works for every MCP client and outlives
the connection, because the run's state is in the door's checkpointer.

**The scope is never an argument.** `scope_for` turns the request's authenticated access token (`None` when the
server has no `auth=`) into the run's `RunScope`, on every call, `answer` included: a resume must see a withdrawn
membership, not a remembered one. A model cannot name a tenant because no tool has a parameter to name it with.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from rag_wright.harness.door import AgentDoor
from rag_wright.harness.events import _results_in
from rag_wright.harness.runs import RunOutcome, RunResult
from rag_wright.harness.scope import RunScope


def envelope(result: RunResult) -> dict[str, Any]:
    """What a caller is told about a run: its outcome, the answer when there is one, what it waits on, and the tool
    results a run cut off after real work had finished."""
    outcome = result.outcome or RunOutcome.NOTHING_CAME_BACK
    messages = result.state.get("messages") or []
    pending = result.waiting_on
    return {
        "run_id": result.run_id,
        "outcome": str(outcome),
        "answer": str(messages[-1].content).strip() if outcome == RunOutcome.COMPLETE else None,
        "waiting_on": (None if pending is None else
                       {"kind": pending.kind, "question": pending.question, "needs": list(pending.needs)}),
        "finished": _results_in(result.state) if outcome == RunOutcome.PARTIAL else [],
    }


def build_agent_mcp(door: AgentDoor, *, scope_for: Callable[[Any], RunScope], name: str = "agent",
                    instructions: str | None = None, auth: Any = None) -> Any:
    """An MCP server over `door`. `scope_for(access_token)` gives each call's scope; `auth` is a FastMCP auth
    provider (none: every call gets `scope_for(None)`, for a single-tenant or local server)."""
    from fastmcp import FastMCP
    from fastmcp.server.dependencies import get_access_token

    mcp = FastMCP(name=name, auth=auth, instructions=instructions or (
        "Ask the agent with `ask`. When the result's `outcome` is `waiting_on_a_person`, it needs the answer to "
        "`waiting_on.question`: send it with `answer` and the same `run_id`. `status` reads a run again."))

    def scope() -> RunScope:
        return scope_for(get_access_token())

    @mcp.tool
    async def ask(message: str, run_id: str | None = None) -> dict:
        """Ask the agent something. Pass a previous `run_id` to continue that conversation."""
        return envelope(await door.ask(scope(), message, run_id=run_id))

    @mcp.tool
    async def answer(run_id: str, answer: str) -> dict:
        """Answer the question a run is waiting on (`waiting_on.question`), and let it go on."""
        return envelope(await door.answer(scope(), run_id, answer))

    @mcp.tool
    async def status(run_id: str) -> dict:
        """Where a run got to: its outcome, its answer, or the question it is waiting on."""
        return envelope(await door.read(scope(), run_id))

    return mcp
