"""A product's agent as an MCP server, for other agents to call.

Three tools over an `AgentDoor`: `ask` starts a run (or a further turn of one), `answer` gives a paused run what
it asked for, `status` reads where a run got to. Each returns one envelope:

    {"run_id", "outcome", "answer", "waiting_on": {"kind", "question", "needs"} | None, "finished": [...],
     "error"}

`outcome` is a `RunOutcome` value, or `"running"` while a call is working on the run.

**A pause is asked inline when the client can be asked, and returned otherwise.** When a run stops on a question --
the chat-manager's own, or the workers' needs the orchestrator batched -- and the client declared it can be asked
(MCP elicitation), the question goes to it inside the same call and its answer resumes the run, until the run stops
waiting. A client that cannot be asked, or that declines or cancels, gets `outcome: "waiting_on_a_person"` with the
question, and sends `answer` when it has one: the run waits in the door's checkpointer, past the connection.
`ask_inline=False` always returns the pause.

**A long run outlasts the call three ways, for every kind of client.** A call that waits is sent MCP progress, one
notification per run event, so a client that resets its timeout on progress keeps waiting. A client that speaks the
MCP tasks protocol calls a tool as a task and gets a task handle at once; the run goes on in the server's task
worker (Docket: in memory for one process, Valkey when several processes share the queue, `FASTMCP_DOCKET_URL`),
and a question it asks inline puts the task in `input_required`. Any other client passes `wait: false`: the run goes
on in the background, the call returns `outcome: "running"`, and `status` follows it, from the door's run registry
(`ValkeyRuns` when several processes serve).

**The scope is never an argument.** `scope_for` turns the request's authenticated access token (`None` when the
server has no `auth=`) into the run's `RunScope`, on every call, `answer` included and in the task worker too: a
resume must see a withdrawn membership, not a remembered one. With `auth=` set, a call that carries no token is
refused rather than given any scope. A model cannot name a tenant because no tool has a parameter to name it with.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from fastmcp import Context

from rag_wright.api import PaymentRequired, add_views, collected, credits_of, meter_calls, payment_required, scope_resolver, with_usage

from rag_wright.harness.door import AgentDoor, NoSuchRun
from rag_wright.harness.events import RunEvent, _results_in
from rag_wright.harness.liveness import Live
from rag_wright.harness.runs import RunOutcome, RunResult
from rag_wright.harness.scope import RunScope

#: The envelope's outcome while a call is working on the run (not a `RunOutcome`: the stored state cannot say it).
RUNNING = "running"


def envelope(result: RunResult | None, *, run_id: str | None = None, live: Live | None = None) -> dict[str, Any]:
    """What a caller is told about a run: its outcome (`"running"` while a call works on it), the answer when there is
    one, what it waits on, the tool results a run cut off after real work had finished, and the error its last
    attempt ended with. `result` is `None` for a run with nothing stored yet."""
    live = live or Live(running=False)
    stored = str(result.outcome or RunOutcome.NOTHING_CAME_BACK) if result is not None else RunOutcome.NOTHING_CAME_BACK
    outcome = RUNNING if live.running else str(stored)
    state = result.state if result is not None else {}
    messages = state.get("messages") or []
    pending = result.waiting_on if result is not None and not live.running else None
    return {
        "run_id": result.run_id if result is not None else run_id,
        "outcome": outcome,
        "answer": str(messages[-1].content).strip() if outcome == RunOutcome.COMPLETE else None,
        "waiting_on": (None if pending is None else
                       {"kind": pending.kind, "question": pending.question, "needs": list(pending.needs)}),
        "finished": _results_in(state) if outcome == RunOutcome.PARTIAL else [],
        "error": live.error,
    }


def _can_be_asked(ctx: Any) -> bool:
    from mcp.types import ClientCapabilities, ElicitationCapability

    return ctx.session.check_client_capability(ClientCapabilities(elicitation=ElicitationCapability()))


def _progress(ctx: Context) -> Callable[[RunEvent], Any]:
    """Tell the caller of each run event as MCP progress: a running count, and what happened."""
    seen = 0

    async def told(event: RunEvent) -> None:
        nonlocal seen
        seen += 1
        await ctx.report_progress(seen, None, f"{event.name} {event.namespace}".strip())

    return told


async def _asked_inline(door: AgentDoor, scope: Callable[[], RunScope], result: RunResult, ctx: Context) -> RunResult:
    """Ask the client each question the run waits on, and resume with its answer, until the run stops waiting or the
    client does not answer (declined or cancelled: the run stays waiting for `answer`)."""
    from fastmcp.server.elicitation import AcceptedElicitation

    while result.waiting_on is not None:
        reply = await ctx.elicit(result.waiting_on.question, response_type=str)
        if not isinstance(reply, AcceptedElicitation):
            break
        result = await door.answer(scope(), result.run_id, reply.data, on_event=_progress(ctx))
    return result


def build_agent_mcp(door: AgentDoor, *, scope_for: Callable[[Any], RunScope], name: str = "agent",
                    instructions: str | None = None, auth: Any = None, ask_inline: bool = True,
                    tasks: bool = True, view: bool = False) -> Any:
    """An MCP server over `door`. `scope_for(access_token)` gives each call's scope; `auth` is a FastMCP auth
    provider (none: every call gets `scope_for(None)`, for a single-tenant or local server). `ask_inline=False`
    returns every pause instead of asking a client that can be asked. `tasks=False` serves no tool as an MCP task.
    `view=True` shows `ask`, `answer` and `status` in the engine's run view on hosts that support MCP Apps
    (ADR-0164): where the run is, its question answered in place, and its answer."""
    from fastmcp import FastMCP
    from fastmcp.server.tasks import TaskConfig

    mcp = FastMCP(name=name, auth=auth, instructions=instructions or (
        "Ask the agent with `ask`. When the result's `outcome` is `waiting_on_a_person`, it needs the answer to "
        "`waiting_on.question`: send it with `answer` and the same `run_id`. A long run can be started with "
        "`wait: false` (the outcome is then `running`) and followed with `status`."))
    as_task = TaskConfig(mode="optional") if tasks else None

    scope = scope_resolver(scope_for, auth)

    async def status_of(context: RunScope, run_id: str) -> dict:
        live = await door.live(context, run_id)
        try:
            result = await door.read(context, run_id)
        except NoSuchRun:
            if not live.running and live.error is None:
                raise
            result = None
        return envelope(result, run_id=run_id, live=live)

    async def settled(result: RunResult, ctx: Context) -> dict:
        if ask_inline and result.waiting_on is not None and _can_be_asked(ctx):
            result = await _asked_inline(door, scope, result, ctx)
        return envelope(result)

    @mcp.tool(task=as_task)
    async def ask(message: str, ctx: Context, run_id: str | None = None, wait: bool = True) -> dict:
        """Ask the agent something. Pass a previous `run_id` to continue that conversation, and `wait: false` to have
        the run go on in the background (follow it with `status`)."""
        context = scope()
        with collected() as records:
            if not wait:
                try:
                    return with_usage(await status_of(context, await door.start(context, message, run_id=run_id)), [])
                except PaymentRequired as refused:
                    return payment_required(refused)
            try:
                done = await settled(await door.ask(context, message, run_id=run_id, on_event=_progress(ctx)), ctx)
            except PaymentRequired as refused:
                return payment_required(refused)
        return with_usage(done, records)

    @mcp.tool(task=as_task)
    async def answer(run_id: str, answer: str, ctx: Context, wait: bool = True) -> dict:
        """Answer the question a run is waiting on (`waiting_on.question`), and let it go on; `wait: false` lets it go
        on in the background."""
        context = scope()
        with collected() as records:
            if not wait:
                try:
                    return with_usage(await status_of(context, await door.resume(context, run_id, answer)), [])
                except PaymentRequired as refused:
                    return payment_required(refused)
            try:
                done = await settled(await door.answer(context, run_id, answer, on_event=_progress(ctx)), ctx)
            except PaymentRequired as refused:
                return payment_required(refused)
        return with_usage(done, records)

    @mcp.tool
    async def status(run_id: str) -> dict:
        """Where a run got to: `running`, its outcome and answer, the question it is waiting on, or its error."""
        return await status_of(scope(), run_id)

    _credits_tool(mcp, door.paywall, scope)
    if view:
        add_views(mcp, dict.fromkeys(("ask", "answer", "status"), _run_view()))
    return mcp


#: The MCP Apps SDK the run view loads (`@modelcontextprotocol/ext-apps`, MIT), pinned; its origin is in the CSP.
RUN_VIEW_SDK = "https://cdn.jsdelivr.net/npm/@modelcontextprotocol/ext-apps@2.1.0/dist/src/app-with-deps.js"


def _run_view() -> Any:
    from importlib.resources import files

    from rag_wright.api import HtmlView, ViewCSP

    page = files("rag_wright.harness").joinpath("views/run.html").read_text()
    return HtmlView(html=page, page="run", csp=ViewCSP(resource_domains=["https://cdn.jsdelivr.net"]))


def _credits_tool(mcp: Any, paywall: Any, scope: Callable[[], RunScope]) -> None:
    """With a paywall, a `credits` tool: the caller's balance and where to buy more."""
    if paywall is None:
        return

    @mcp.tool(name="credits")
    async def credits() -> dict:
        """Your credits: all you have, what running calls hold, what is available, and where to buy more."""
        return await credits_of(paywall, scope())


# --- a product's operations, served as typed tools ----------------------------------------------------------


def build_operations_mcp(surface: Any, *, only: Any, scope_for: Callable[[Any], RunScope],
                         resources_for: Callable[[Any], Any], name: str = "operations", auth: Any = None,
                         usage: Any = None, paywall: Any = None, pricing: Mapping[str, Any] | None = None,
                         views: Mapping[str, Any] | None = None) -> Any:
    """The product's operations `only` (names on `surface.exposed_names`) as typed MCP tools, for a caller that wants
    an operation itself rather than the agent.

    **They are the agent's own tools.** Each request builds them with `surface.build(context, resources, only=only)`
    for the caller's scope, as an agent run does, so a tool is typed from its own signature, answers exactly as the
    agent's does, and is bound to the scope before the caller sees it: no tool has a scope parameter. `only` is
    required, because serving an operation to other agents is a decision (an operation that writes, reached from
    another agent, is a write no person of this product confirmed). Mount it beside the agent with
    `agent_server.mount(operations_server, namespace=...)`.

    Every call is metered (ADR-0162): its `UsageRecord` goes to `usage` (a `rag_wright.api.UsageSink`) when given,
    and back in the result's `_meta`. With a `paywall`, the operations `pricing` names (`{tool name: Pricing}`) are
    charged from the caller's credits, and a `credits` tool reads the caller's balance.

    `views` (`{tool name: HtmlView | PrefabView}`, ADR-0164) shows a tool's result in a view on hosts that support
    MCP Apps (`rag_wright.api.add_views`).

    Raises `ValueError` when `only` names an operation the surface does not expose.
    """
    from fastmcp import FastMCP

    wanted = frozenset(only)
    unknown = wanted - set(surface.exposed_names)
    if unknown:
        raise ValueError(f"not exposed by this tool surface: {sorted(unknown)}")
    mcp = FastMCP(name=name, auth=auth)
    scope = scope_resolver(scope_for, auth)
    prices = dict(pricing or {})
    # every call metered, and the priced ones charged (ADR-0162)
    mcp.add_middleware(meter_calls(usage, scope_for=lambda _token: scope(), paywall=paywall,
                                   pricing_for=lambda tool, _arguments: (prices[tool], True) if tool in prices else None))
    mcp.add_provider(_SurfaceTools(surface, wanted, scope, resources_for))
    _credits_tool(mcp, paywall, scope)
    return add_views(mcp, views or {})


def _SurfaceTools(surface: Any, only: frozenset[str], scope: Callable[[], RunScope],
                  resources_for: Callable[[Any], Any]) -> Any:
    """A FastMCP provider whose tools are the surface's, built for the requesting caller's scope."""
    from fastmcp.server.providers.base import Provider

    class SurfaceTools(Provider):
        def _bound(self) -> list[Any]:
            context = scope()
            return [_served(tool) for tool in surface.build(context, resources_for(context), only=only)]

        async def _list_tools(self) -> list[Any]:
            try:
                return self._bound()
            except PermissionError:
                return []  # an unauthenticated caller is shown nothing

        async def _get_tool(self, name: str, version: Any = None) -> Any:
            try:
                return next((tool for tool in self._bound() if tool.name == name), None)
            except PermissionError as refused:
                # Said as a refusal, not as an unknown tool: a provider's own error does not reach the caller.
                return _refusing(name, refused)

    return SurfaceTools()


def _served(tool: Any) -> Any:
    """A LangChain tool as a FastMCP tool: its name, description and argument schema, run through `ainvoke`."""
    from fastmcp.tools import Tool
    from fastmcp.tools.tool import ToolResult
    from pydantic import PrivateAttr

    class Served(Tool):
        _tool: Any = PrivateAttr()

        async def run(self, arguments: dict[str, Any]) -> ToolResult:
            output = await self._tool.ainvoke(arguments)
            structured = output if isinstance(output, dict) else {"result": output}
            return ToolResult(structured_content=structured)

    served = Served(name=tool.name, description=tool.description, parameters=tool.tool_call_schema.model_json_schema())
    served._tool = tool
    return served


def _refusing(name: str, refused: PermissionError) -> Any:
    """A tool that only refuses, for a caller whose scope could not be resolved."""
    from fastmcp.tools import Tool
    from fastmcp.tools.tool import ToolResult

    class Refusing(Tool):
        async def run(self, arguments: dict[str, Any]) -> ToolResult:
            raise refused

    return Refusing(name=name, description="", parameters={"type": "object", "properties": {}})
