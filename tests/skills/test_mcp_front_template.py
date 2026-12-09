"""CR-8 (ADR-0162): the `building-a-product-backend` skill's MCP front template RUNS, against a local backend.

The backend is a small FastAPI app with its own bearer-token tenancy, a run envelope and an `X-Usage` header; the
front is the template's `build_mcp_front` over the app's OpenAPI document, reaching it through an ASGI transport (no
network). The caller's token reaches the backend, the envelope comes back unchanged, the backend's spend is in the
front's usage record and charged, and a caller who cannot pay is refused before the backend is called.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, Header, HTTPException, Response
from fastmcp import Client
from fastmcp.exceptions import ToolError

import fastmcp.server.dependencies as deps
from rag_wright.api import InMemoryLedger, Paywall
from rag_wright.pack_sdk import Pricing

_TEMPLATE = (Path(__file__).resolve().parents[2] / "src" / "rag_wright" / ".agents" / "skills"
             / "building-a-product-backend" / "templates" / "mcp_front.py")
TOP_UP = "https://portal.example.com/credits"
BACKEND_CALLS: list[str] = []


def _template():
    spec = importlib.util.spec_from_file_location("mcp_front_template", _TEMPLATE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _backend() -> FastAPI:
    app = FastAPI()
    tokens = {"tok-acme": "acme", "tok-globex": "globex"}

    @app.post("/runs", operation_id="start_inspection")
    def start_inspection(question: str, response: Response, authorization: str = Header(default="")) -> dict:
        tenant = tokens.get(authorization.removeprefix("Bearer "))
        if tenant is None:
            raise HTTPException(401, "unknown caller")
        BACKEND_CALLS.append(tenant)
        response.headers["X-Usage"] = json.dumps([
            {"model": "m-large", "calls": 3, "input_tokens": 1200, "output_tokens": 300, "cost_usd": 0.002},
            {"model": "m-small", "input_tokens": 400, "output_tokens": 100, "cost_usd": 0.0005}])
        return {"run_id": f"run-{tenant}", "status": "done", "output": {"answer": f"{tenant}: 158 plates"}}

    return app


def _as(monkeypatch, token: str | None, subject: str | None = None) -> None:
    caller = None if token is None else SimpleNamespace(token=token, subject=subject, claims={"sub": subject},
                                                        client_id="c")
    monkeypatch.setattr(deps, "get_access_token", lambda: caller)


def _front(ledger=None, records=None):
    class Sink:
        async def record(self, record):
            records.append(record)

    app = _backend()
    return _template().build_mcp_front(
        app.openapi(), base_url="http://backend.local", transport=httpx.ASGITransport(app),
        scope_for=lambda token: (token.subject,) if token is not None else (),
        prices={"start_inspection": Pricing(per_call=2, metered=True, maximum=50)},
        paywall=None if ledger is None else Paywall(ledger=ledger, credits_per_usd=10_000, top_up_url=TOP_UP),
        usage=None if records is None else Sink())


async def test_THE_CALLERS_TOKEN_REACHES_THE_BACKEND_AND_ITS_ENVELOPE_COMES_BACK(monkeypatch) -> None:
    BACKEND_CALLS.clear()
    async with Client(_front()) as client:
        assert {tool.name for tool in await client.list_tools()} == {"start_inspection"}
        _as(monkeypatch, "tok-globex", "globex")
        done = (await client.call_tool("start_inspection", {"question": "Pastry?"})).structured_content
        _as(monkeypatch, None)
        with pytest.raises(ToolError, match="401"):
            await client.call_tool("start_inspection", {"question": "Pastry?"})
    assert done == {"run_id": "run-globex", "status": "done", "output": {"answer": "globex: 158 plates"}}
    assert BACKEND_CALLS == ["globex"], "the backend scoped the call by the caller's own token"


async def test_THE_BACKENDS_SPEND_IS_METERED_AND_CHARGED_AT_THE_FRONT(monkeypatch) -> None:
    BACKEND_CALLS.clear()
    ledger, records = InMemoryLedger(), []
    await ledger.grant("acme", 100, key="buy-1")
    _as(monkeypatch, "tok-acme", "acme")
    async with Client(_front(ledger, records)) as client:
        await client.call_tool("start_inspection", {"question": "Pastry?"})

    (record,) = records
    assert (record.model_calls, record.input_tokens, record.output_tokens) == (4, 1600, 400)
    assert record.cost_usd == pytest.approx(0.0025) and record.caller == "acme" and record.run_id == "run-acme"
    (charge,) = [e for e in await ledger.history("acme") if e.kind == "charge"]
    assert charge.credits == 2 + 25 and (await ledger.balance("acme")).held == 0  # per_call + $0.0025 x 10,000


async def test_A_CALLER_WHO_CANNOT_PAY_IS_REFUSED_BEFORE_THE_BACKEND_IS_CALLED(monkeypatch) -> None:
    BACKEND_CALLS.clear()
    _as(monkeypatch, "tok-acme", "acme")
    async with Client(_front(InMemoryLedger())) as client:
        refused = await client.call_tool("start_inspection", {"question": "Pastry?"}, raise_on_error=False)
    assert refused.is_error and TOP_UP in refused.content[0].text and BACKEND_CALLS == []
