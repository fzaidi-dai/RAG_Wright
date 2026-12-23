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

from rag_wright.api.credits import InsufficientCredits, Paywall, PaymentRequired, hold_for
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
    #: The part of `input_tokens` read from a provider's cache.
    cached_input_tokens: int = 0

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


async def reserve(paywall: Paywall | None, pricing: Any, *, scope: Any, run_id: str | None, starts: bool = True) -> str | None:
    """Hold the most a priced call can cost, before it runs: its hold's key, or `None` when nothing is charged (no
    paywall, no price, or work nested in a charged call). Raises `PaymentRequired` when the paying account cannot
    cover it. `metered(..., reserved=key)` then charges that hold: a caller that hands the work to the background
    reserves first, so a call that cannot be paid for is refused at once."""
    if paywall is None or pricing is None or _INSIDE.get():
        return None
    key = uuid.uuid4().hex
    try:
        await paywall.ledger_of(scope).hold(paywall.account_for(scope), hold_for(pricing, starts=starts), key=key,
                                            run_id=run_id)
    except InsufficientCredits as refused:
        raise PaymentRequired(refused, paywall.top_up_url) from None
    return key


@asynccontextmanager
async def metered(sink: UsageSink | None, *, scope: Any, caller: str | None, capability: str, run_id: str | None,
                  paywall: Paywall | None = None, pricing: Any = None, starts: bool = True,
                  reserved: str | None = None) -> AsyncIterator[Meter]:
    """Meter the work inside the block, and record it to `sink` (when given) and to the call's `collected()`.

    `scope` is the run's `RunScope` (or its `scope` tuple). With a `paywall` and a `pricing`, the work is charged
    (CR-5): held for the most it can cost before it starts -- `PaymentRequired` when the paying account cannot cover
    it, and nothing runs -- then settled for what it cost. `starts` says whether it starts a run (and pays
    `per_call`) or resumes one; `reserved` is a hold `reserve` already made for this work. Work nested inside other
    metered work is never charged: the outer call pays."""
    meter = Meter(run_id)
    nested = _INSIDE.get()
    parts = tuple(getattr(scope, "scope", scope) or ())
    key = reserved or await reserve(paywall, pricing, scope=scope, run_id=run_id, starts=starts)
    charging = key is not None
    if charging:
        ledger = paywall.ledger_of(scope)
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
            call_id=key if charging else uuid.uuid4().hex, at=at, scope=parts, caller=caller, capability=capability,
            run_id=meter.run_id, nested=nested, outcome=outcome, wall_ms=(time.monotonic() - began) * 1000.0,
            model_calls=spent.calls, input_tokens=spent.input_tokens, output_tokens=spent.output_tokens,
            cost_usd=spent.cost_usd, calls_without_cost=spent.calls_without_cost,
            sandbox_seconds=spent.sandbox_seconds, by_model={name: asdict(per) for name, per in spent.by_model.items()},
            cached_input_tokens=spent.cached_input_tokens)
        if charging:
            charged = paywall.charge(pricing, record, starts=starts, ok=outcome == "ok")
            try:
                await ledger.settle(key, charged, run_id=meter.run_id, detail={"capability": capability, "caller": caller,
                                                          "cost_usd": record.cost_usd, "model_calls": record.model_calls})
            except Exception:  # the work is done and stands; its hold stays open for the product to settle
                logger.error("credit_settle_failed", extra={"key": key, "charged": charged}, exc_info=True)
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
        `scope_for(access_token)` gives the call's scope (a `RunScope`); `None` records the scope as `()`. With a
        `paywall`, a tool `pricing_for(name, arguments)` prices -- `(Pricing, starts)` or `None` -- is charged, and one the
        caller's account cannot cover is refused with the top-up link."""

        def __init__(self, sink: UsageSink | None, *, scope_for: Callable[[Any], Any] | None = None,
                     paywall: Paywall | None = None, pricing_for: Callable[[str, dict], Any] | None = None) -> None:
            self.sink, self.scope_for, self.paywall, self.pricing_for = sink, scope_for, paywall, pricing_for

        async def on_call_tool(self, context: Any, call_next: Any) -> Any:
            from fastmcp.server.dependencies import get_access_token

            if _submitted_as_task(context):
                return await call_next(context)  # nothing runs here: the tool meters itself in the task worker
            token = get_access_token()
            try:
                scope = self.scope_for(token) if self.scope_for is not None else ()
            except PermissionError:
                return await call_next(context)  # the tool refuses an unscoped caller itself; nothing ran
            name, arguments = context.message.name, context.message.arguments or {}
            priced = self.pricing_for(name, arguments) if self.pricing_for and self.paywall else None
            pricing, starts = priced or (None, True)
            with collected() as records:
                try:
                    async with metered(self.sink, scope=scope, caller=caller_of(token), capability=name,
                                       run_id=arguments.get("run_id"), paywall=self.paywall, pricing=pricing,
                                       starts=starts) as meter:
                        result = await call_next(context)
                        started = getattr(result, "structured_content", None) or {}
                        meter.run_id = meter.run_id or (started.get("run_id") if isinstance(started, dict) else None)
                except PaymentRequired as refused:
                    return payment_required(refused)
            return with_usage(result, records)

    return MeterCalls


def _submitted_as_task(context: Any) -> bool:
    """Whether the call is an MCP task: answered with a task handle at once, its tool run later by the task worker."""
    try:
        return bool(context.fastmcp_context.request_context.experimental.is_task)
    except (AttributeError, LookupError):
        return False


def meter_calls(sink: UsageSink | None, *, scope_for: Callable[[Any], Any] | None = None,
                paywall: Paywall | None = None, pricing_for: Callable[[str, dict], Any] | None = None) -> Any:
    """A FastMCP middleware that meters every tool call (see `metered`), and charges the priced ones."""
    return _MeterCalls()(sink, scope_for=scope_for, paywall=paywall, pricing_for=pricing_for)


def payment_required(refused: PaymentRequired) -> Any:
    """A refused call as a tool error the client shows: the top-up link in its text and in its data."""
    from mcp.types import TextContent

    from fastmcp.tools.tool import ToolResult

    return ToolResult(content=[TextContent(type="text", text=str(refused))],
                      structured_content={"payment_required": refused.as_data()}, is_error=True)


async def credits_of(paywall: Paywall, scope: Any) -> dict[str, Any]:
    """The caller's credits, for a server's `credits` tool."""
    balance = await paywall.ledger_of(scope).balance(paywall.account_for(scope))
    return {"credits": balance.credits, "held": balance.held, "available": balance.available,
            "top_up_url": paywall.top_up_url}


def with_usage(result: Any, records: list[UsageRecord]) -> Any:
    """A FastMCP `ToolResult` (or plain data) with `records` in its `_meta`."""
    from fastmcp.tools.tool import ToolResult

    if not isinstance(result, ToolResult):
        result = ToolResult(structured_content=result)
    result.meta = {**(result.meta or {}), USAGE_META: [r.as_meta() for r in records]}
    return result
