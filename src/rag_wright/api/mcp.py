"""EP-RT-2 (ADR-0117): the generic capability->MCP adapter.

One function, `build_capability_mcp(slug, *, resources)`, exposes ANY catalogued invokable capability as a FastMCP
server with NO bespoke per-capability server code -- the tool's name/title/description are read from the ARD
manifest, and its handler dispatches through the engine invoker (`ainvoke_subgraph`/`invoke_model`) over the bound
workspace. This is the zero-boilerplate path: a new-domain product (or a new engine capability) gets a discoverable
MCP tool for free, the moment the capability is in the ARD catalog.

A pack may still hand-write its own MCP servers: they offer a CURATED tool signature and description. This generic
adapter takes one `inputs` object: typed by the capability's input contract when its manifest declares one
(`input_contract`, CR-7), else an opaque dict dispatched straight to the invoker.

`subgraph`, `model`, `function` and `agent` kinds are supported (the kinds the invoker can dispatch). An `agent` (ADR-0161) gets
a typed tool from its input contract, and `<slug>_answer` and `<slug>_status` beside it: its tool returns its
`AgentResult` -- done with its output, suspended with a question to answer, or degraded. A long agent run outlasts
the call (CR-7) as on the harness's server: MCP progress per run event, the tools served as MCP tasks, and
`wait: false`, which starts it in the background (`running`) to be followed with `<slug>_status`. A `function` with an
`impl_ref` is a tool like a subgraph (ADR-0166). An `agent_skill` with a `skill_ref` is served as a prompt and the
resource `skill://<slug>/SKILL.md`. An `mcp_tool` is already an MCP tool, and is rejected with a clear error.

Store binding is server-side via the `WorkspaceHandle` (issue 0035): the calling agent never supplies a tenant or
store; the workspace is bound when the server is built. Multi-tenant request routing is a product concern (a product
opens one workspace per corpus; `corpus` = the backend db name)."""
from __future__ import annotations

import asyncio
import contextvars
import logging
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping
from typing import Any

from fastmcp import Context, FastMCP
from fastmcp.exceptions import ToolError

from rag_wright.api.invoke import (AgentLimits, _index, ainvoke_agent, ainvoke_function, ainvoke_subgraph, aread_agent,
                                   invoke_model)
from rag_wright.api.credits import Paywall
from rag_wright.api.metering import UsageSink, caller_of, credits_of, meter_calls, metered, reserve
from rag_wright.api.views import HtmlView, PrefabView, add_views
from rag_wright.api.workspace import WorkspaceHandle

_INVOKABLE_KINDS = ("subgraph", "model", "function", "agent")


def _jsonable(obj: Any) -> Any:
    """Normalize an invoker result (a LangGraph state dict, a Pydantic model, or a list of them) to JSON-safe
    data -- the structured content the calling agent receives."""
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    return obj


def scope_resolver(scope_for: Callable[[Any], Any] | None, auth: Any) -> Callable[[], Any]:
    """The call's scope, from its access token, for every tool of a server (`None` with no `scope_for`)."""
    def scope() -> Any:
        from fastmcp.server import dependencies

        token = dependencies.get_access_token()
        if auth is not None and token is None:
            # **No token is no scope.** A transport without auth, or a task whose snapshot did not restore (FastMCP
            # treats that as non-fatal), reaches here with `None`; resolving it would hand the call some default scope.
            raise PermissionError("this server requires an authenticated caller, and the call carried no token")
        return scope_for(token) if scope_for is not None else None

    return scope


def build_capability_mcp(slug: str, *, resources: WorkspaceHandle | None = None,
                         resources_for: Callable[[Any], Any] | None = None, scope_for: Callable[[Any], Any] | None = None,
                         auth: Any = None, name: str | None = None, usage: UsageSink | None = None,
                         paywall: Paywall | None = None, tasks: bool = True) -> FastMCP:
    """Build a FastMCP server exposing the catalogued capability `slug` as one MCP tool, driven by its ARD manifest.

    The tool is named for the capability (its canonical slug -- stable + discoverable), titled with the manifest
    display name, and described by the manifest description. It takes one `inputs` dict (the capability's input
    contract) and dispatches through the engine invoker, returning the result as JSON.

    **Tenancy, as the harness's servers have it (ADR-0159).** One tenant: pass `resources`, the bound workspace. Many:
    pass `scope_for(access_token)` (a `RunScope`) and `resources_for(scope)`, and `auth` (a FastMCP auth provider):
    each call's scope comes from its token, never from an argument, and with `auth` a call without one is refused.
    An agent capability runs, is answered and is read back under the caller's scope.

    Every call is metered (ADR-0162): its `UsageRecord` goes to `usage` when given, and back in the result's
    `_meta` under `USAGE_META`. With a `paywall`, a priced capability (its manifest's `pricing`) is charged from the
    caller's credits, a call the caller cannot cover is refused with the paywall's top-up link, and a `credits` tool
    reads the caller's balance. A run started with `wait: false` is held for before it goes to the background (so one
    the caller cannot cover is refused at once) and charged when it ends. `tasks=False` serves no tool as an MCP task.

    Raises `KeyError` for an unknown slug; `ValueError` for a non-invokable kind, for both `resources` and
    `resources_for`, or for `auth` without `scope_for`."""
    return build_catalog_mcp([slug], resources=resources, resources_for=resources_for, scope_for=scope_for, auth=auth,
                             name=name or f"rag-wright-{slug.replace('_', '-')}", usage=usage, paywall=paywall,
                             tasks=tasks)


def build_catalog_mcp(slugs: Iterable[str], *, resources: WorkspaceHandle | None = None,
                      resources_for: Callable[[Any], Any] | None = None, scope_for: Callable[[Any], Any] | None = None,
                      auth: Any = None, name: str = "rag-wright-capabilities", usage: UsageSink | None = None,
                      paywall: Paywall | None = None, tasks: bool = True,
                      views: Mapping[str, HtmlView | PrefabView] | None = None) -> FastMCP:
    """`build_capability_mcp` for several capabilities on one server: each its own tool (an agent its three).
    `views` (`{tool name: HtmlView | PrefabView}`, ADR-0164) shows a tool's result in a view on hosts that support
    MCP Apps."""
    if resources is not None and resources_for is not None:
        raise ValueError("pass resources (one tenant) or resources_for (each caller's scope), not both")
    if auth is not None and scope_for is None:
        raise ValueError("a server with auth needs scope_for, to give each caller its scope")
    if paywall is not None and scope_for is None:
        raise ValueError("a server with a paywall needs scope_for, to know which account pays")
    specs = [_spec(slug) for slug in slugs]
    scope = scope_resolver(scope_for, auth)

    def bound() -> tuple[Any, Any]:
        """The call's scope and its resources."""
        tenant = scope()
        return tenant, (resources if resources_for is None else resources_for(tenant))

    mcp: FastMCP = FastMCP(name=name, auth=auth, instructions="\n\n".join(
        f"`{spec.slug}`: {spec.description} Call it with an `inputs` object carrying the capability's inputs. "
        f"Example queries: {'; '.join(spec.representative_queries)}." for spec in specs))
    # every call metered (ADR-0162); `usage` receives the records
    priced = {spec.slug: spec.pricing for spec in specs if spec.pricing is not None}

    def pricing_for(tool: str, arguments: dict) -> Any:
        """A capability's own tool starts its work; an agent's `_answer` resumes it; nothing else is priced. A run sent
        to the background (`wait: false`) is charged there, when it ends."""
        if arguments.get("wait") is False:
            return None
        if tool in priced:
            return priced[tool], True
        answered = tool.removesuffix("_answer")
        return (priced[answered], False) if tool != answered and answered in priced else None

    mcp.add_middleware(meter_calls(usage, scope_for=(lambda _token: scope()) if scope_for is not None else None,
                                   paywall=paywall, pricing_for=pricing_for))
    for spec in specs:
        if spec.kind == "agent":
            _agent_tools(mcp, spec, bound, _Later(spec.slug, priced.get(spec.slug), usage, paywall),
                         tasks=tasks)
        elif spec.kind == "agent_skill":
            _skill(mcp, spec)
        else:
            _capability_tool(mcp, spec, bound)
    if paywall is not None:
        @mcp.tool(name="credits", description="Your credits: all you have, what running calls hold, what is available, "
                                              "and where to buy more.")
        async def credits() -> dict:
            return await credits_of(paywall, scope())
    return add_views(mcp, views or {})


def _spec(slug: str) -> Any:
    idx = _index()
    if slug not in idx:
        raise KeyError(f"unknown capability {slug!r} (not in the ARD catalog)")
    spec = idx[slug]
    if spec.kind == "agent_skill":
        from rag_wright.capabilities import manifests

        if not manifests.MANIFEST_SPECS[slug].skill_ref:
            raise ValueError(f"skill {slug!r} declares no skill_ref, the SKILL.md it would be served from")
        return spec
    if spec.kind not in _INVOKABLE_KINDS:
        raise ValueError(
            f"capability {slug!r} is kind {spec.kind!r}; only {_INVOKABLE_KINDS} and an agent_skill with a skill_ref "
            f"are exposable via the generic MCP adapter (an mcp_tool is already an MCP tool)")
    return spec


def _skill(mcp: FastMCP, spec: Any) -> None:
    """An agent_skill served as what MCP has for authored instructions (ADR-0166): a prompt carrying its SKILL.md, for
    a client to load into its own agent, and the same text as a resource, `skill://<slug>/SKILL.md`."""
    from rag_wright.capabilities import manifests

    text = manifests.skill_text(manifests.MANIFEST_SPECS[spec.slug])
    mcp.prompt(name=spec.slug, title=spec.display_name, description=spec.description)(lambda: text)
    mcp.resource(f"skill://{spec.slug}/SKILL.md", name=spec.slug, description=spec.description,
                 mime_type="text/markdown")(lambda: text)


def _capability_tool(mcp: FastMCP, spec: Any, bound: Callable[[], tuple[Any, Any]]) -> None:
    from rag_wright.capabilities.manifests import input_contract

    slug, kind = spec.slug, spec.kind
    contract = input_contract(slug)

    async def invoke(inputs: Any) -> dict:
        """Invoke the capability over the caller's workspace: `inputs` is its input contract (typed when its manifest
        declares one), dispatched to the engine invoker. Returns {"result": <its output as JSON>}, a uniform envelope
        since the output contract varies by capability."""
        _tenant, resources = bound()
        given = inputs.model_dump() if contract is not None else inputs
        if kind == "subgraph":
            out = await ainvoke_subgraph(slug, given, resources=resources)
        elif kind == "function":
            out = await ainvoke_function(slug, given, resources=resources)
        else:  # model -- sync invoker; offload so the event loop is not blocked by local inference
            out = await asyncio.to_thread(invoke_model, slug, given, resources=resources)
        return {"result": _jsonable(out)}

    invoke.__annotations__["inputs"] = contract or dict
    mcp.tool(name=slug, title=spec.display_name, description=spec.description)(invoke)


def _progress(ctx: Context) -> Callable[[Any], Awaitable[None]] | None:
    """Tell the caller of each run event as MCP progress: a running count, and what happened. `None` (the run is not
    streamed) when nobody listens: the call sent no progress token and is not running as an MCP task."""
    from fastmcp.server.dependencies import is_docket_available

    meta = ctx.request_context.meta if ctx.request_context else None
    if (meta is None or meta.progressToken is None) and not (ctx.request_context is None and is_docket_available()):
        return None
    seen = 0

    async def told(event: Any) -> None:
        nonlocal seen
        seen += 1
        await ctx.report_progress(seen, None, f"{event.name} {event.namespace}".strip())

    return told


class _Later:
    """An agent's runs sent to the background (`wait: false`): held for before they leave, so a caller that cannot
    pay is refused at once, metered and charged where they run, and followed by run id until they end."""

    def __init__(self, slug: str, pricing: Any, usage: UsageSink | None, paywall: Paywall | None) -> None:
        self.slug, self.pricing, self.usage, self.paywall = slug, pricing, usage, paywall
        self.runs: dict[str, tuple[Any, asyncio.Task]] = {}

    async def start(self, tenant: Any, run_id: str | None, work: Callable[[str], Awaitable[Any]], *,
                    starts: bool) -> dict:
        from fastmcp.server.dependencies import get_access_token

        run_id = run_id or uuid.uuid4().hex
        # The call itself is metered, so its context counts as charged work, inside which nothing is held again;
        # the run is charged on its own, so it holds and runs in a fresh context.
        key = await asyncio.create_task(
            reserve(self.paywall, self.pricing, scope=tenant, run_id=run_id, starts=starts), context=contextvars.Context())
        caller = caller_of(get_access_token())

        async def run() -> None:
            async with metered(self.usage, scope=tenant, caller=caller, capability=self.slug, run_id=run_id,
                               paywall=self.paywall, pricing=self.pricing, starts=starts, reserved=key):
                await work(run_id)

        task = asyncio.create_task(run(), context=contextvars.Context())
        self.runs[run_id] = (tenant, task)
        task.add_done_callback(lambda done: self._ended(run_id, done))
        return _running(run_id)

    async def charged(self, tenant: Any, work: Callable[[], Awaitable[Any]], *, run_id: str | None,
                      starts: bool) -> Any:
        """Run `work` (an `AgentResult`) metered and charged here: for a call run as an MCP task, which the server's
        metering does not wrap (the task worker runs the tool). A caller who cannot pay is refused as a tool error."""
        from fastmcp.server.dependencies import get_access_token

        from rag_wright.api.credits import PaymentRequired

        try:
            async with metered(self.usage, scope=tenant, caller=caller_of(get_access_token()), capability=self.slug,
                               run_id=run_id, paywall=self.paywall, pricing=self.pricing, starts=starts) as meter:
                result = await work()
                meter.run_id = meter.run_id or result.run_id
        except PaymentRequired as refused:
            raise ToolError(str(refused)) from None
        return result

    def _ended(self, run_id: str, task: asyncio.Task) -> None:
        if task.cancelled() or task.exception() is None:
            self.runs.pop(run_id, None)  # read back from the run itself from now on
        else:
            logging.getLogger(__name__).warning("agent_background_run_failed", exc_info=task.exception())

    def status(self, tenant: Any, run_id: str) -> dict | None:
        """A run of this caller's still in the background, or failed there; `None` to read it back from the run."""
        held = self.runs.get(run_id)
        if held is None or held[0] != tenant:
            return None
        task = held[1]
        if not task.done():
            return _running(run_id)
        self.runs.pop(run_id, None)
        error = task.exception()
        return {**_running(run_id), "status": "failed", "outcome": f"{type(error).__name__}: {error}"}


def _running(run_id: str) -> dict:
    return {"status": "running", "run_id": run_id, "output": None, "question": None, "needs": [], "outcome": None}


def _agent_tools(mcp: FastMCP, spec: Any, bound: Callable[[], tuple[Any, Any]], later: _Later, *,
                 tasks: bool) -> None:
    """An agent capability's tools: `<slug>` with its input contract as typed arguments, and for an agent that may
    pause `<slug>_answer`; `<slug>_status` reads a run back. Each returns the `AgentResult` as data, each under the
    caller's scope; `wait: false` returns `running` at once and the run goes on in the background."""
    from fastmcp.server.tasks import TaskConfig

    from rag_wright.capabilities.manifests import agent_contracts

    slug = spec.slug
    given, _returned = agent_contracts(slug)
    as_task = TaskConfig(mode="optional") if tasks else None

    def within() -> tuple[Any, Any, AgentLimits | None]:
        tenant, resources = bound()
        return tenant, resources, (AgentLimits(scope=tenant) if tenant is not None else None)

    async def invoke(inputs: Any, ctx: Context, wait: bool = True) -> dict:
        tenant, resources, limits = within()
        if not wait:
            return await later.start(tenant, None, lambda run_id: ainvoke_agent(
                slug, inputs.model_dump(), resources=resources, run_id=run_id, limits=limits), starts=True)
        work = lambda: ainvoke_agent(slug, inputs.model_dump(), resources=resources, limits=limits,  # noqa: E731
                                     on_event=_progress(ctx))
        if ctx.is_background_task:
            return _agent_result(await later.charged(tenant, work, run_id=None, starts=True))
        return _agent_result(await work())

    invoke.__annotations__["inputs"] = given
    mcp.tool(name=slug, title=spec.display_name, task=as_task,
             description=f"{spec.description} Returns {{status, run_id, output, question, needs, outcome}}: "
                         f"`done` with the output, `suspended` with a question to answer"
                         f"{f' with {slug}_answer' if spec.agent.may_pause else ''}, or `degraded`. "
                         f"`wait: false` starts it in the background (`running`): follow it with {slug}_status.")(invoke)

    if spec.agent.may_pause:
        @mcp.tool(name=f"{slug}_answer", task=as_task,
                  description=f"Answer the question a suspended {slug} run asked, and wait for it to go on "
                              f"(`wait: false`: go on in the background). Returns the same as the agent's tool.")
        async def answer(run_id: str, answer: str, ctx: Context, wait: bool = True) -> dict:
            tenant, resources, limits = within()
            if not wait:
                if (await aread_agent(slug, run_id, resources=resources, limits=limits)).status != "suspended":
                    raise ToolError(f"run {run_id!r} is not waiting on an answer")
                return await later.start(tenant, run_id, lambda run_id: ainvoke_agent(
                    slug, {}, resources=resources, run_id=run_id, answer=answer, limits=limits), starts=False)
            work = lambda: ainvoke_agent(slug, {}, resources=resources, run_id=run_id, answer=answer,  # noqa: E731
                                         limits=limits, on_event=_progress(ctx))
            if ctx.is_background_task:
                return _agent_result(await later.charged(tenant, work, run_id=run_id, starts=False))
            return _agent_result(await work())

    @mcp.tool(name=f"{slug}_status", description=f"Where a {slug} run got to, read back: the same as its tool, or "
                                                 "`running` while it goes on in the background, or `failed`.")
    async def status(run_id: str) -> dict:
        tenant, resources, limits = within()
        return later.status(tenant, run_id) or _agent_result(
            await aread_agent(slug, run_id, resources=resources, limits=limits))


def _agent_result(result: Any) -> dict:
    return {"status": result.status, "run_id": result.run_id, "output": _jsonable(result.output),
            "question": result.question, "needs": list(result.needs), "outcome": result.outcome}


def serve_capability_mcp(slug: str, *, resources: WorkspaceHandle, transport: str = "stdio",
                         usage: UsageSink | None = None) -> None:
    """Serve one catalogued capability as an MCP tool over `transport` (default stdio, so an agent can spawn it)."""
    build_capability_mcp(slug, resources=resources, usage=usage).run(transport=transport)
