"""CR-1 (ADR-0162): every call served over MCP is metered, whether or not anything is charged for it.

`metered(...)` wraps one unit of served work -- a direct tool call, or one segment of an agent run (its start, or a
resume after a pause) -- in a `usage_scope` (ADR-0105), and when it ends makes a `UsageRecord`: who called, under
which scope, which capability, which run, and what it spent (model calls, tokens, the providers' cost, sandbox
seconds, wall time). The record goes to the product's `UsageSink`, when it has one, and to the call's `collected()`
list, which a server returns in the result's `_meta` under `USAGE_META`.

**Agent runs are metered where the door runs them, not where a tool is called**, because a run can outlast the call
that started it (`wait: false`, an MCP task): a middleware around the call would close before the run had spent
anything. Direct calls (a capability, an operation) finish inside their call, so `MeterCalls` meters them there.

**Nesting.** A record made inside another (a nested agent, an agent capability invoked by a metered call) is marked
`nested`; the outer record already counts its spend, as usage scopes are additive. Summing the records that are not
nested counts every call exactly once.

**A sink that fails never fails the call**: it is logged, and the work's result stands.
"""

from __future__ import annotations

import contextvars
import logging
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable

from rag_wright.models.usage import usage_scope

logger = logging.getLogger(__name__)

#: The `_meta` key a served result carries its usage records under.
USAGE_META = "rag-wright/usage"


@dataclass(frozen=True)
class UsageRecord:
    """What one call, or one segment of an agent run, spent."""

    call_id: str
    at: datetime
    #: The run's scope (`RunScope.scope`, narrowest first); `()` on a server with no scope.
    scope: tuple[str, ...]
    #: Who called: the access token's subject (or client id), or the run context's `caller`; `None` when unknown.
    caller: str | None
    #: The capability's slug, the tool's name, or the door's `name`.
    capability: str
    run_id: str | None
    #: Made inside another record, which already counts it.
    nested: bool
    #: `ok`, or `error` when the work raised.
    outcome: str
    wall_ms: float
    model_calls: int
    input_tokens: int
    output_tokens: int
    #: The cost the providers reported, in US dollars, for the calls that reported one.
    cost_usd: float
    #: Calls whose cost was not reported: unknown, never free.
    calls_without_cost: int
    sandbox_seconds: float
    by_model: dict[str, dict[str, Any]] = field(default_factory=dict)

    def as_meta(self) -> dict[str, Any]:
        """The record as JSON-ready data."""
        data = asdict(self)
        data["at"] = self.at.isoformat()
        data["scope"] = list(self.scope)
        return data


@runtime_checkable
class UsageSink(Protocol):
    """Where usage records go: the product's ledger, a queue, a log."""

    async def record(self, record: UsageRecord) -> None: ...


_INSIDE: contextvars.ContextVar[bool] = contextvars.ContextVar("rag_metered_inside", default=False)
_COLLECTED: contextvars.ContextVar[list[UsageRecord] | None] = contextvars.ContextVar("rag_metered_collected",
                                                                                     default=None)


@contextmanager
def collected() -> Iterator[list[UsageRecord]]:
    """The records made inside the block (for a served call's `_meta`)."""
    records: list[UsageRecord] = []
    token = _COLLECTED.set(records)
    try:
        yield records
    finally:
        _COLLECTED.reset(token)


@dataclass
class Meter:
    """The open meter `metered` yields: set `run_id` when the work learns its run only as it ends."""

    run_id: str | None


@asynccontextmanager
async def metered(sink: UsageSink | None, *, scope: tuple[str, ...], caller: str | None, capability: str,
                  run_id: str | None) -> AsyncIterator[Meter]:
    """Meter the work inside the block, and record it to `sink` (when given) and to the call's `collected()`."""
    meter = Meter(run_id)
    nested = _INSIDE.get()
    inside = _INSIDE.set(True)
    at, began, outcome = datetime.now(UTC), time.monotonic(), "ok"
    try:
        with usage_scope() as spent:
            try:
                yield meter
            except BaseException:
                outcome = "error"
                raise
    finally:
        _INSIDE.reset(inside)
        record = UsageRecord(
            call_id=uuid.uuid4().hex, at=at, scope=tuple(scope), caller=caller, capability=capability,
            run_id=meter.run_id, nested=nested, outcome=outcome, wall_ms=(time.monotonic() - began) * 1000.0,
            model_calls=spent.calls, input_tokens=spent.input_tokens, output_tokens=spent.output_tokens,
            cost_usd=spent.cost_usd, calls_without_cost=spent.calls_without_cost,
            sandbox_seconds=spent.sandbox_seconds, by_model={name: asdict(per) for name, per in spent.by_model.items()})
        records = _COLLECTED.get()
        if records is not None:
            records.append(record)
        if sink is not None:
            try:
                await sink.record(record)
            except Exception:
                logger.warning("usage_sink_failed", exc_info=True)


def caller_of(token: Any) -> str | None:
    """Who an access token belongs to: its subject, else its client id; `None` for no token."""
    if token is None:
        return None
    return getattr(token, "subject", None) or (getattr(token, "claims", None) or {}).get("sub") or token.client_id


def _MeterCalls() -> type:
    from fastmcp.server.middleware import Middleware

    class MeterCalls(Middleware):
        """Meters every tool call a server serves: each one's record to `sink` and in the result's `_meta`.
        `scope_for(access_token)` gives the call's scope (a `RunScope`); `None` records the scope as `()`."""

        def __init__(self, sink: UsageSink | None, *, scope_for: Callable[[Any], Any] | None = None) -> None:
            self.sink, self.scope_for = sink, scope_for

        async def on_call_tool(self, context: Any, call_next: Any) -> Any:
            from fastmcp.server.dependencies import get_access_token

            token = get_access_token()
            try:
                scope = tuple(self.scope_for(token).scope) if self.scope_for is not None else ()
            except PermissionError:
                return await call_next(context)  # the tool refuses an unscoped caller itself; nothing ran
            arguments = context.message.arguments or {}
            with collected() as records:
                async with metered(self.sink, scope=scope, caller=caller_of(token), capability=context.message.name,
                                   run_id=arguments.get("run_id")) as meter:
                    result = await call_next(context)
                    started = getattr(result, "structured_content", None) or {}
                    meter.run_id = meter.run_id or (started.get("run_id") if isinstance(started, dict) else None)
            return with_usage(result, records)

    return MeterCalls


def meter_calls(sink: UsageSink | None, *, scope_for: Callable[[Any], Any] | None = None) -> Any:
    """A FastMCP middleware that meters every tool call (see `metered`)."""
    return _MeterCalls()(sink, scope_for=scope_for)


def with_usage(result: Any, records: list[UsageRecord]) -> Any:
    """A FastMCP `ToolResult` (or plain data) with `records` in its `_meta`."""
    from fastmcp.tools.tool import ToolResult

    if not isinstance(result, ToolResult):
        result = ToolResult(structured_content=result)
    result.meta = {**(result.meta or {}), USAGE_META: [r.as_meta() for r in records]}
    return result
