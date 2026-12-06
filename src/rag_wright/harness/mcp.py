"""A product's agent as an MCP server, for other agents to call.

Three tools over an `AgentDoor`: `ask` starts a run (or a further turn of one), `answer` gives a paused run what
it asked for, `status` reads where a run got to. Each returns one envelope:

    {"run_id", "outcome", "answer", "waiting_on": {"kind", "question", "needs"} | None, "finished": [...]}

**A pause is asked inline when the client can be asked, and returned otherwise.** When a run stops on a question --
the chat-manager's own, or the workers' needs the orchestrator batched -- and the client declared it can be asked
(MCP elicitation), the question goes to it inside the same call and its answer resumes the run, until the run stops
waiting. A client that cannot be asked, or that declines or cancels, gets `outcome: "waiting_on_a_person"` with the
question, and sends `answer` when it has one: the run waits in the door's checkpointer, past the connection.
`ask_inline=False` always returns the pause.

**The scope is never an argument.** `scope_for` turns the request's authenticated access token (`None` when the
server has no `auth=`) into the run's `RunScope`, on every call, `answer` included: a resume must see a withdrawn
membership, not a remembered one. A model cannot name a tenant because no tool has a parameter to name it with.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastmcp import Context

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


def _can_be_asked(ctx: Any) -> bool:
    from mcp.types import ClientCapabilities, ElicitationCapability

    return ctx.session.check_client_capability(ClientCapabilities(elicitation=ElicitationCapability()))


async def _asked_inline(door: AgentDoor, scope: Callable[[], RunScope], result: RunResult, ctx: Any) -> RunResult:
    """Ask the client each question the run waits on, and resume with its answer, until the run stops waiting or the
    client does not answer (declined or cancelled: the run stays waiting for `answer`)."""
    from fastmcp.server.elicitation import AcceptedElicitation

    while result.waiting_on is not None:
        reply = await ctx.elicit(result.waiting_on.question, response_type=str)
        if not isinstance(reply, AcceptedElicitation):
            break
        result = await door.answer(scope(), result.run_id, reply.data)
    return result


def build_agent_mcp(door: AgentDoor, *, scope_for: Callable[[Any], RunScope], name: str = "agent",
                    instructions: str | None = None, auth: Any = None, ask_inline: bool = True) -> Any:
    """An MCP server over `door`. `scope_for(access_token)` gives each call's scope; `auth` is a FastMCP auth
    provider (none: every call gets `scope_for(None)`, for a single-tenant or local server). `ask_inline=False`
    returns every pause instead of asking a client that can be asked."""
    from fastmcp import FastMCP
    from fastmcp.server.dependencies import get_access_token

    mcp = FastMCP(name=name, auth=auth, instructions=instructions or (
        "Ask the agent with `ask`. When the result's `outcome` is `waiting_on_a_person`, it needs the answer to "
        "`waiting_on.question`: send it with `answer` and the same `run_id`. `status` reads a run again."))

    def scope() -> RunScope:
        return scope_for(get_access_token())

    async def settled(result: RunResult, ctx: Context) -> dict:
        if ask_inline and result.waiting_on is not None and _can_be_asked(ctx):
            result = await _asked_inline(door, scope, result, ctx)
        return envelope(result)

    @mcp.tool
    async def ask(message: str, ctx: Context, run_id: str | None = None) -> dict:
        """Ask the agent something. Pass a previous `run_id` to continue that conversation."""
        return await settled(await door.ask(scope(), message, run_id=run_id), ctx)

    @mcp.tool
    async def answer(run_id: str, answer: str, ctx: Context) -> dict:
        """Answer the question a run is waiting on (`waiting_on.question`), and let it go on."""
        return await settled(await door.answer(scope(), run_id, answer), ctx)

    @mcp.tool
    async def status(run_id: str) -> dict:
        """Where a run got to: its outcome, its answer, or the question it is waiting on."""
        return envelope(await door.read(scope(), run_id))

    return mcp
