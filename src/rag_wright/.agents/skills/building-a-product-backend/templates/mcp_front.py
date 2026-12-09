"""An MCP front for a product backend you already run (ADR-0162, scenario 3). Copy it into your product and adapt it.

Your backend keeps its routes, its tenancy and its runs; this server turns its OpenAPI document into MCP tools
(`FastMCP.from_openapi`), so every route you choose is a tool with the route's own typed parameters, and its JSON
answer (your run envelope included) comes back to the caller as the tool's data, unchanged.

- **The caller's token is forwarded.** Each request to the backend carries the MCP caller's own bearer token, so the
  backend authorizes and scopes it exactly as it does for your UI. The front never holds a service credential.
- **Usage is passed through.** The backend reports what a call spent in a response header (`X-Usage`, a JSON list of
  `{"model", "calls", "input_tokens", "output_tokens", "cost_usd"}`, one per model the call used; `cost_usd` null
  when the model reported none); the front records them into the call's meter, so the call's `UsageRecord` carries
  the backend's real model calls, tokens and cost.
- **Metered and charged at the front.** Every call is metered (`meter_calls`); with a paywall, a priced route is held
  for before the request leaves (a caller who cannot pay is refused with your top-up link, and the backend is never
  called) and charged what it really spent.

The backend side, in a route built on the engine::

    with measure_usage() as spent:
        envelope = await run_the_operation(...)
    response.headers["X-Usage"] = json.dumps([{"model": name, "calls": m.calls, "input_tokens": m.input_tokens,
        "output_tokens": m.output_tokens, "cost_usd": None if m.calls_without_cost else m.cost_usd}
        for name, m in spent.by_model.items()])
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any

import httpx
from fastmcp import FastMCP

from rag_wright.api import Paywall, UsageSink, meter_calls, record_usage
from rag_wright.pack_sdk import Pricing

USAGE_HEADER = "X-Usage"


class ForwardCallerToken(httpx.Auth):
    """Send each backend request with the MCP caller's own bearer token (none when the call carried none)."""

    def auth_flow(self, request: httpx.Request):
        from fastmcp.server.dependencies import get_access_token

        token = get_access_token()
        if token is not None:
            request.headers["Authorization"] = f"Bearer {token.token}"
        yield request


async def record_backend_usage(response: httpx.Response) -> None:
    """Count what the backend says this request spent into the call's meter: each model's calls, its tokens and
    cost carried on the first."""
    for spent in json.loads(response.headers.get(USAGE_HEADER) or "[]"):
        cost = spent.get("cost_usd")
        record_usage(spent["model"], input_tokens=spent.get("input_tokens", 0),
                     output_tokens=spent.get("output_tokens", 0), cost=cost)
        for _ in range(spent.get("calls", 1) - 1):
            record_usage(spent["model"], cost=None if cost is None else 0.0)


def build_mcp_front(openapi: dict, *, base_url: str, scope_for: Callable[[Any], Any], auth: Any = None,
                    prices: Mapping[str, Pricing] | None = None, paywall: Paywall | None = None,
                    usage: UsageSink | None = None, name: str = "product", transport: httpx.AsyncBaseTransport | None = None,
                    **openapi_options: Any) -> FastMCP:
    """The MCP front: one tool per route of `openapi` (narrow them with `route_maps=` or `mcp_names=`, passed on to
    `FastMCP.from_openapi`). `scope_for(access_token)` is the caller's scope, as your backend derives it (it decides
    who pays); `prices` maps a tool name to its price. `transport` is for tests (an `httpx.ASGITransport` over your
    app)."""
    client = httpx.AsyncClient(base_url=base_url, auth=ForwardCallerToken(), transport=transport,
                               event_hooks={"response": [record_backend_usage]})
    mcp = FastMCP.from_openapi(openapi, client=client, name=name, auth=auth, **openapi_options)
    prices = dict(prices or {})
    mcp.add_middleware(meter_calls(usage, scope_for=scope_for, paywall=paywall,
                                   pricing_for=lambda tool, _arguments: (prices[tool], True) if tool in prices else None))
    return mcp
