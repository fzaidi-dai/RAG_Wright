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
from typing import Any

from fastmcp import FastMCP

from rag_wright.api.invoke import _index, ainvoke_agent, ainvoke_subgraph, aread_agent, invoke_model
from rag_wright.api.metering import UsageSink, meter_calls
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


def build_capability_mcp(slug: str, *, resources: WorkspaceHandle, name: str | None = None,
                         usage: UsageSink | None = None) -> FastMCP:
    """Build a FastMCP server exposing the catalogued capability `slug` as one MCP tool, driven by its ARD manifest.

    The tool is named for the capability (its canonical slug -- stable + discoverable), titled with the manifest
    display name, and described by the manifest description. It takes one `inputs` dict (the capability's input
    contract) and dispatches through the engine invoker over `resources` (the bound workspace), returning the result
    as JSON. Every call is metered (ADR-0162): its `UsageRecord` goes to `usage` when given, and back in the result's
    `_meta` under `USAGE_META`.

    Raises `KeyError` for an unknown slug; `ValueError` for a non-invokable kind."""
    idx = _index()
    if slug not in idx:
        raise KeyError(f"unknown capability {slug!r} (not in the ARD catalog)")
    spec = idx[slug]
    if spec.kind not in _INVOKABLE_KINDS:
        raise ValueError(
            f"capability {slug!r} is kind {spec.kind!r}; only {_INVOKABLE_KINDS} are exposable via the generic "
            f"MCP adapter (an mcp_tool is already an MCP tool; function/agent-skill have no invoker adapter yet)")

    mcp: FastMCP = FastMCP(
        name=name or f"rag-wright-{slug.replace('_', '-')}",
        instructions=(
            f"{spec.description}\n\nCall `{slug}` with an `inputs` object carrying the capability's inputs. "
            f"Example queries: {'; '.join(spec.representative_queries)}."),
    )
    mcp.add_middleware(meter_calls(usage))  # every call metered (ADR-0162); `usage` receives the records
    kind = spec.kind
    if kind == "agent":
        _agent_tools(mcp, slug, spec, resources)
        return mcp

    @mcp.tool(name=slug, title=spec.display_name, description=spec.description)
    async def _invoke_capability(inputs: dict) -> dict:
        """Invoke the capability over the bound workspace.

        Args:
            inputs: The capability's input contract (e.g. {"query": ...} for a retrieval leg, or
                {"text": ..., "functions": [...]} for a classifier). Dispatched straight to the engine invoker.

        Returns:
            {"result": <the capability's output as JSON>} -- a uniform envelope (a subgraph's state dict or a
            model's soft-tag list both land under `result`), since the output contract varies by capability.
        """
        if kind == "subgraph":
            out = await ainvoke_subgraph(slug, inputs, resources=resources)
        else:  # model -- sync invoker; offload so the event loop is not blocked by local inference
            out = await asyncio.to_thread(invoke_model, slug, inputs, resources=resources)
        return {"result": _jsonable(out)}

    return mcp


def _agent_tools(mcp: FastMCP, slug: str, spec: Any, resources: Any) -> None:
    """An agent capability's tools: `<slug>` with its input contract as typed arguments, and for an agent that may
    pause `<slug>_answer`; `<slug>_status` reads a run back. Each returns the `AgentResult` as data."""
    from rag_wright.capabilities.manifests import agent_contracts

    given, _returned = agent_contracts(slug)

    async def invoke(inputs: Any) -> dict:
        return _agent_result(await ainvoke_agent(slug, inputs.model_dump(), resources=resources))

    invoke.__annotations__["inputs"] = given
    mcp.tool(name=slug, title=spec.display_name,
             description=f"{spec.description} Returns {{status, run_id, output, question, needs, outcome}}: "
                         f"`done` with the output, `suspended` with a question to answer"
                         f"{f' with {slug}_answer' if spec.agent.may_pause else ''}, or `degraded`.")(invoke)

    if spec.agent.may_pause:
        @mcp.tool(name=f"{slug}_answer", description=f"Answer the question a suspended {slug} run asked, and wait "
                                                     "for it to go on. Returns the same as the agent's tool.")
        async def answer(run_id: str, answer: str) -> dict:
            return _agent_result(await ainvoke_agent(slug, {}, resources=resources, run_id=run_id, answer=answer))

    @mcp.tool(name=f"{slug}_status", description=f"Where a {slug} run got to, read back: the same as its tool.")
    async def status(run_id: str) -> dict:
        return _agent_result(await aread_agent(slug, run_id, resources=resources))


def _agent_result(result: Any) -> dict:
    return {"status": result.status, "run_id": result.run_id, "output": _jsonable(result.output),
            "question": result.question, "needs": list(result.needs), "outcome": result.outcome}


def serve_capability_mcp(slug: str, *, resources: WorkspaceHandle, transport: str = "stdio",
                         usage: UsageSink | None = None) -> None:
    """Serve one catalogued capability as an MCP tool over `transport` (default stdio, so an agent can spawn it)."""
    build_capability_mcp(slug, resources=resources, usage=usage).run(transport=transport)
