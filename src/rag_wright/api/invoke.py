"""EP-API-2 / EP-CORE-2 (ADR-0117, ADR-0118): the engine's capability invoker -- an adapter-free ARD *client*.

Progressive loading, like an agent holding skill name+metadata and loading the full thing on demand:
  * a LIGHT index (`slug -> manifest spec`) is built ONCE from the ARD manifest specs (no capability IMPLEMENTATION
    is imported) -- the "cards" layer, for discovery + knowing what exists;
  * on invoke, the capability's `impl_ref` (a "module:attr" vendor-extension pointer on its manifest) is imported
    LAZILY via `capability_impl` and called -- so there is NO central engine-owned adapter dict. A developer who
    registers a capability with an `impl_ref` makes it invocable with zero engine edits (ADR-0118).
The ARD registry stays metadata (ADR-0003: a string pointer, never a callable). Each per-kind invoker takes an
opaque `WorkspaceHandle` as resources and wraps the call in a trace span; model usage/cost is captured by the
CALLER's `api.measure_usage()` (EP-API-5). Subgraph hardening (retry/dead-letter) comes from the LangGraph scaffold."""
from __future__ import annotations

import asyncio
import dataclasses
from dataclasses import dataclass
from collections.abc import Callable
from typing import Any, Literal

from pydantic import ValidationError

from rag_wright.capabilities.invoke import capability_impl
from rag_wright.api.workspace import WorkspaceHandle, use_workspace_models
from rag_wright.models.tracing import traced_step

def _index() -> dict[str, Any]:
    """The light capability index (`slug -> manifest spec`): the LIVE runtime ARD catalog the developer populates
    (EP-CORE-3). Read fresh each call so a just-registered capability is seen; carries only metadata (kind/
    description/impl_ref/representative_queries), never an implementation."""
    from rag_wright.capabilities.manifests import MANIFEST_SPECS

    return MANIFEST_SPECS


def capability_index() -> dict[str, dict]:
    """Public discovery index: `{slug: {kind, description}}` for every catalogued capability (the 'cards')."""
    return {slug: {"kind": s.kind, "description": s.description} for slug, s in _index().items()}


def _validate(name: str, kind: str) -> None:
    """Validate a capability name against the ARD catalog (name known, kind matches). Raises KeyError/ValueError."""
    idx = _index()
    if name not in idx:
        raise KeyError(f"unknown capability {name!r} (not in the ARD catalog)")
    if idx[name].kind != kind:
        raise ValueError(f"capability {name!r} is kind {idx[name].kind!r}, not {kind!r}")


async def ainvoke_subgraph(name: str, inputs: dict, *, resources: WorkspaceHandle) -> Any:
    """Invoke a subgraph-kind capability by name over the workspace, inside a trace span. The implementation is
    resolved lazily from the manifest `impl_ref` (no central adapter dict). Retry/dead-letter comes from the
    LangGraph scaffold the subgraph is built on; usage is captured by the caller's `measure_usage()` (EP-API-5)."""
    _validate(name, "subgraph")
    factory = capability_impl(name)  # resolves impl_ref -> the co-located `ainvoke(resources, inputs)`
    with use_workspace_models(resources), traced_step(f"invoke:{name}"):  # PS-14: the workspace's models
        return await factory(resources, inputs)


def invoke_model(name: str, inputs: dict, *, resources: WorkspaceHandle) -> Any:
    """Invoke a model-kind capability by name (SYNCHRONOUSLY). Validated against the ARD catalog, then resolved via
    `impl_ref` and dispatched -- the SAME path the ingestion pipeline routes through (one production path, no second
    hand-built fleet). `resources` is accepted for API uniformity but model capabilities are store-independent.
    Usage is the caller's `measure_usage()` scope (EP-API-5). A model impl may be async (I/O-bound, e.g. an
    LLM-backed cap) -- those cannot be invoked here; call `ainvoke_model` instead (we refuse rather than silently
    return an un-awaited coroutine)."""
    _validate(name, "model")
    factory = capability_impl(name)
    if asyncio.iscoroutinefunction(factory):
        raise TypeError(
            f"capability {name!r} has an async impl; call ainvoke_model() instead of invoke_model()")
    with use_workspace_models(resources), traced_step(f"invoke:{name}"):
        return factory(resources, inputs)


async def ainvoke_function(name: str, inputs: dict, *, resources: Any) -> Any:
    """Invoke a function-kind capability by name (ADR-0166): its `impl_ref` is a `(resources, inputs) -> result`
    callable, awaited when async and run in a worker thread when not, inside a trace span."""
    _validate(name, "function")
    factory = capability_impl(name)
    with traced_step(f"invoke:{name}"):
        if asyncio.iscoroutinefunction(factory):
            return await factory(resources, inputs)
        return await asyncio.to_thread(factory, resources, inputs)


async def ainvoke_model(name: str, inputs: dict, *, resources: WorkspaceHandle,
                        sem: asyncio.Semaphore | None = None) -> Any:
    """Invoke a model-kind capability by name, ASYNCHRONOUSLY -- the async surface for model caps (the subgraph
    legs already have `ainvoke_subgraph`). A model impl is one of two shapes, and this routes each honestly:
      * SYNC (CPU-bound local inference -- a classifier/XGBoost fleet): run OFF the event loop in a worker thread
        (`asyncio.to_thread`), so a big batch never blocks the loop;
      * ASYNC (I/O-bound -- an LLM-backed cap calling OpenRouter or a local vLLM client): AWAITED directly, so the
        I/O concurrency is real (not a thread wrapping a blocking call).
    `sem` (an `asyncio.Semaphore`) bounds total in-flight work when a caller fans out a batch -- the same
    backpressure the ingestion pipeline applies. Usage is the caller's `measure_usage()`
    scope (EP-API-5)."""
    _validate(name, "model")
    factory = capability_impl(name)

    async def _run() -> Any:
        with use_workspace_models(resources), traced_step(f"invoke:{name}"):
            if asyncio.iscoroutinefunction(factory):
                return await factory(resources, inputs)
            return await asyncio.to_thread(factory, resources, inputs)

    if sem is None:
        return await _run()
    async with sem:
        return await _run()


#: How deep agent capabilities may nest: the caller is depth 0, an agent it invokes 1, and so on. A deeper call is
#: degraded (outcome `too_deep`) -- which is also what stops an agent that ends up invoking itself.
MAX_AGENT_DEPTH = 3


@dataclass(frozen=True)
class AgentLimits:
    """What a nested agent capability inherits from the run that invokes it (ADR-0161): its depth, the parent's
    deadline (`time.time()` seconds), what the parent may still spend (`model_calls`), and the parent's scope and run,
    so the child runs under the parent's tenancy on a thread keyed under the parent's run. Going over is an outcome,
    never an exception."""

    depth: int = 0
    deadline: float | None = None
    model_calls: int | None = None
    scope: Any = None
    parent_run: str | None = None
    #: The agents above, outermost first (for a message that says how it got this deep).
    chain: tuple[str, ...] = ()
    #: The parent's live share: a harness claims each model call here before making it, so agents running together
    #: cannot pass `model_calls` between them. A port that does not is counted by its turn's `spent` when it ends.
    meter: Any = None


@dataclass(frozen=True)
class AgentTurn:
    """What an agent capability's port returns for one call (`ask` or `answer`): the run, the output it produced as
    plain data (or `None`), and what it waits on a person for (or `None`). The harness's `AgentCapability` makes one;
    the engine API reads it, so it never imports the harness."""

    run_id: str
    output: dict | None = None
    question: str | None = None
    needs: tuple[str, ...] = ()
    #: The run's own word for how it ended (`complete`, `partial`, ...), for a caller to log.
    outcome: str | None = None
    #: What the run spent, for its caller to count as its own (`model_calls`, `input_tokens`, `output_tokens`).
    spent: dict | None = None


@dataclass(frozen=True)
class AgentResult:
    """An agent capability's result (ADR-0161). `done`: `output` is the output contract. `suspended`: it waits on a
    person -- show `question`, then call `ainvoke_agent` again with this `run_id` and the `answer`. `degraded`: it
    produced no output that fits its contract, and `output` is the manifest's degrade value (or `None`); when that is
    because it asked a question it may not pause for (`outcome="paused"`), `question` says what it needed."""

    status: Literal["done", "suspended", "degraded"]
    run_id: str
    output: Any = None
    question: str | None = None
    needs: tuple[str, ...] = ()
    outcome: str | None = None
    spent: dict | None = None


async def ainvoke_agent(name: str, inputs: dict, *, resources: Any, run_id: str | None = None,
                        answer: Any = None, limits: AgentLimits | None = None,
                        on_event: Callable[[Any], Any] | None = None) -> AgentResult:
    """Invoke an agent capability by name (ADR-0161): `inputs` checked against its input contract, its `impl_ref`
    factory `(resources) -> port` called, and its output checked against its output contract.

    With `answer`, resumes the suspended run `run_id` (the agent must declare `may_pause`); `inputs` is then unused.
    An output that is missing or does not fit is the graceful-degrade rule's: `degraded`, with the manifest's degrade
    value, never an exception. A pause from an agent that declares it may not pause is degraded too.

    `limits` is what a nesting caller passes down (a harness worker's `agent_tool` does): past `MAX_AGENT_DEPTH` the
    call is degraded (`too_deep`) without running; the port is given the limits to run within. `on_event` is told
    each of the run's events as it happens (the port must take it: the harness's `AgentCapability` does).
    """
    from rag_wright.capabilities.manifests import MANIFEST_SPECS, agent_contracts

    _validate(name, "agent")
    boundary = MANIFEST_SPECS[name].agent
    given, returned = agent_contracts(name)
    if answer is not None and not run_id:
        raise ValueError(f"an answer resumes a suspended run: pass its run_id to ainvoke_agent({name!r}, ...)")
    if answer is not None and not boundary.may_pause:
        raise ValueError(f"agent {name!r} does not pause (may_pause=False), so there is no run to answer")
    limits = limits or AgentLimits()
    if limits.depth > MAX_AGENT_DEPTH:
        degrade = returned.model_validate(boundary.degrade) if boundary.degrade is not None else None
        return AgentResult("degraded", run_id or "", output=degrade, outcome="too_deep")
    within = dataclasses.replace(limits, chain=(*limits.chain, name))
    port = capability_impl(name)(resources)
    told = {"on_event": on_event} if on_event is not None else {}
    with traced_step(f"invoke:{name}"):
        if answer is not None:
            turn = await port.answer(run_id, answer, limits=within, **told)
        else:
            turn = await port.ask(given.model_validate(inputs), run_id=run_id, limits=within, **told)
    return _result(boundary, returned, turn)


async def aread_agent(name: str, run_id: str, *, resources: Any, limits: AgentLimits | None = None) -> AgentResult:
    """Where an agent capability's run `run_id` got to, read back as `ainvoke_agent` would have returned it: for a
    caller that started it and comes back later (the MCP `status` tool). The port must have a `read`. `limits.scope`
    reads it under that scope, as it was run (a run of another scope is not found)."""
    from rag_wright.capabilities.manifests import MANIFEST_SPECS, agent_contracts

    _validate(name, "agent")
    _given, returned = agent_contracts(name)
    port = capability_impl(name)(resources)
    if not hasattr(port, "read"):
        raise NotImplementedError(f"agent {name!r}'s port cannot read a run back (it has no read)")
    return _result(MANIFEST_SPECS[name].agent, returned, await port.read(run_id, limits=limits))


def _result(boundary: Any, returned: type, turn: AgentTurn) -> AgentResult:
    """A port's turn as an `AgentResult`: the output contract, a suspension, or the degrade rule's value."""
    degrade = returned.model_validate(boundary.degrade) if boundary.degrade is not None else None
    if turn.question is not None:
        if boundary.may_pause:
            return AgentResult("suspended", turn.run_id, question=turn.question, needs=turn.needs,
                               outcome=turn.outcome, spent=turn.spent)
        # what it asked comes back with the degrade, so its caller can give it the missing fact and call again
        return AgentResult("degraded", turn.run_id, output=degrade, question=turn.question, needs=turn.needs,
                           outcome="paused", spent=turn.spent)
    try:
        return AgentResult("done", turn.run_id, output=returned.model_validate(turn.output), outcome=turn.outcome,
                           spent=turn.spent)
    except ValidationError:
        return AgentResult("degraded", turn.run_id, output=degrade, outcome=turn.outcome, spent=turn.spent)


def answer_as(contract: type, text: str, *, model_id: str) -> dict | None:
    """`text`, an agent's answer in words, put into `contract`'s fields by one structured call through the
    model-profile seam (client-side tag parsing, ADR-0045; flat contracts), as plain data; `None` when it cannot be."""
    from rag_wright.models.tag_structured import build_tag_structured

    if not text.strip():
        return None
    try:
        converted = build_tag_structured(model_id, contract).invoke(
            f"Restate this answer in the fields asked for, adding nothing it does not say:\n\n{text}")
    except Exception:  # noqa: BLE001 - an answer that cannot be put in the contract is the degrade rule's
        return None
    return converted.model_dump() if converted is not None else None


def _invocable_names() -> dict[str, str]:
    """{name: kind} for every capability that declares an `impl_ref` -- the drift guard asserts each resolves to a
    callable of the declared kind (replaces the old central-adapter-dict binding)."""
    return {slug: s.kind for slug, s in _index().items() if getattr(s, "impl_ref", None)}
