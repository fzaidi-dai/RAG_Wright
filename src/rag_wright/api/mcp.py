"""EP-RT-2 (ADR-0117): the generic capability->MCP adapter.

One function, `build_capability_mcp(slug, *, resources)`, exposes ANY catalogued invokable capability as a FastMCP
server with NO bespoke per-capability server code -- the tool's name/title/description are read from the ARD
manifest, and its handler dispatches through the engine invoker (`ainvoke_subgraph`/`invoke_model`) over the bound
workspace. This is the zero-boilerplate path: a new-domain product (or a new engine capability) gets a discoverable
MCP tool for free, the moment the capability is in the ARD catalog.

A pack may still hand-write its own MCP servers (the contract pack did, for its four Tier-1 retrieval legs): they
offer a CURATED, typed tool signature and description. This generic adapter is the complement -- it takes a single opaque `inputs` dict (the capability's
own input contract, dispatched straight to the invoker) rather than a per-capability typed signature, because the
ARD manifest carries no JSON input schema to derive one from.

`subgraph`, `model` and `agent` kinds are supported (the kinds the invoker can dispatch). An `agent` (ADR-0161) gets
a typed tool from its input contract, and `<slug>_answer` and `<slug>_status` beside it: its tool returns its
`AgentResult` -- done with its output, suspended with a question to answer, or degraded. An `mcp_tool` is already an
MCP tool; `function`/`agent_skill` have no invoker adapter yet (EP-API-2c) -- all rejected with a clear error.

Store binding is server-side via the `WorkspaceHandle` (issue 0035): the calling agent never supplies a tenant or
store; the workspace is bound when the server is built. Multi-tenant request routing is a product concern (a product
opens one workspace per corpus; `corpus` = the backend db name)."""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
from typing import Any

from fastmcp import FastMCP

from rag_wright.api.invoke import AgentLimits, _index, ainvoke_agent, ainvoke_subgraph, aread_agent, invoke_model
from rag_wright.api.credits import Paywall
from rag_wright.api.metering import UsageSink, credits_of, meter_calls
from rag_wright.api.workspace import WorkspaceHandle

_INVOKABLE_KINDS = ("subgraph", "model", "agent")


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
                         paywall: Paywall | None = None) -> FastMCP:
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
    reads the caller's balance.

    Raises `KeyError` for an unknown slug; `ValueError` for a non-invokable kind, for both `resources` and
    `resources_for`, or for `auth` without `scope_for`."""
    return build_catalog_mcp([slug], resources=resources, resources_for=resources_for, scope_for=scope_for, auth=auth,
                             name=name or f"rag-wright-{slug.replace('_', '-')}", usage=usage, paywall=paywall)


def build_catalog_mcp(slugs: Iterable[str], *, resources: WorkspaceHandle | None = None,
                      resources_for: Callable[[Any], Any] | None = None, scope_for: Callable[[Any], Any] | None = None,
                      auth: Any = None, name: str = "rag-wright-capabilities", usage: UsageSink | None = None,
                      paywall: Paywall | None = None) -> FastMCP:
    """`build_capability_mcp` for several capabilities on one server: each its own tool (an agent its three)."""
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

    def pricing_for(tool: str) -> Any:
        """A capability's own tool starts its work; an agent's `_answer` resumes it; nothing else is priced."""
        if tool in priced:
            return priced[tool], True
        answered = tool.removesuffix("_answer")
        return (priced[answered], False) if tool != answered and answered in priced else None

    mcp.add_middleware(meter_calls(usage, scope_for=(lambda _token: scope()) if scope_for is not None else None,
                                   paywall=paywall, pricing_for=pricing_for))
    for spec in specs:
        (_agent_tools if spec.kind == "agent" else _capability_tool)(mcp, spec, bound)
    if paywall is not None:
        @mcp.tool(name="credits", description="Your credits: all you have, what running calls hold, what is available, "
                                              "and where to buy more.")
        async def credits() -> dict:
            return await credits_of(paywall, scope())
    return mcp


def _spec(slug: str) -> Any:
    idx = _index()
    if slug not in idx:
        raise KeyError(f"unknown capability {slug!r} (not in the ARD catalog)")
    spec = idx[slug]
    if spec.kind not in _INVOKABLE_KINDS:
        raise ValueError(
            f"capability {slug!r} is kind {spec.kind!r}; only {_INVOKABLE_KINDS} are exposable via the generic "
            f"MCP adapter (an mcp_tool is already an MCP tool; function/agent-skill have no invoker adapter yet)")
    return spec


def _capability_tool(mcp: FastMCP, spec: Any, bound: Callable[[], tuple[Any, Any]]) -> None:
    slug, kind = spec.slug, spec.kind

    @mcp.tool(name=slug, title=spec.display_name, description=spec.description)
    async def _invoke_capability(inputs: dict) -> dict:
        """Invoke the capability over the caller's workspace.

        Args:
            inputs: The capability's input contract (e.g. {"query": ...} for a retrieval leg, or
                {"text": ..., "functions": [...]} for a classifier). Dispatched straight to the engine invoker.

        Returns:
            {"result": <the capability's output as JSON>} -- a uniform envelope (a subgraph's state dict or a
            model's soft-tag list both land under `result`), since the output contract varies by capability.
        """
        _tenant, resources = bound()
        if kind == "subgraph":
            out = await ainvoke_subgraph(slug, inputs, resources=resources)
        else:  # model -- sync invoker; offload so the event loop is not blocked by local inference
            out = await asyncio.to_thread(invoke_model, slug, inputs, resources=resources)
        return {"result": _jsonable(out)}


def _agent_tools(mcp: FastMCP, spec: Any, bound: Callable[[], tuple[Any, Any]]) -> None:
    """An agent capability's tools: `<slug>` with its input contract as typed arguments, and for an agent that may
    pause `<slug>_answer`; `<slug>_status` reads a run back. Each returns the `AgentResult` as data, each under the
    caller's scope."""
    from rag_wright.capabilities.manifests import agent_contracts

    slug = spec.slug
    given, _returned = agent_contracts(slug)

    def within() -> tuple[Any, AgentLimits | None]:
        tenant, resources = bound()
        return resources, (AgentLimits(scope=tenant) if tenant is not None else None)

    async def invoke(inputs: Any) -> dict:
        resources, limits = within()
        return _agent_result(await ainvoke_agent(slug, inputs.model_dump(), resources=resources, limits=limits))

    invoke.__annotations__["inputs"] = given
    mcp.tool(name=slug, title=spec.display_name,
             description=f"{spec.description} Returns {{status, run_id, output, question, needs, outcome}}: "
                         f"`done` with the output, `suspended` with a question to answer"
                         f"{f' with {slug}_answer' if spec.agent.may_pause else ''}, or `degraded`.")(invoke)

    if spec.agent.may_pause:
        @mcp.tool(name=f"{slug}_answer", description=f"Answer the question a suspended {slug} run asked, and wait "
                                                     "for it to go on. Returns the same as the agent's tool.")
        async def answer(run_id: str, answer: str) -> dict:
            resources, limits = within()
            return _agent_result(await ainvoke_agent(slug, {}, resources=resources, run_id=run_id, answer=answer,
                                                     limits=limits))

    @mcp.tool(name=f"{slug}_status", description=f"Where a {slug} run got to, read back: the same as its tool.")
    async def status(run_id: str) -> dict:
        resources, limits = within()
        return _agent_result(await aread_agent(slug, run_id, resources=resources, limits=limits))


def _agent_result(result: Any) -> dict:
    return {"status": result.status, "run_id": result.run_id, "output": _jsonable(result.output),
            "question": result.question, "needs": list(result.needs), "outcome": result.outcome}


def serve_capability_mcp(slug: str, *, resources: WorkspaceHandle, transport: str = "stdio",
                         usage: UsageSink | None = None) -> None:
    """Serve one catalogued capability as an MCP tool over `transport` (default stdio, so an agent can spawn it)."""
    build_capability_mcp(slug, resources=resources, usage=usage).run(transport=transport)
