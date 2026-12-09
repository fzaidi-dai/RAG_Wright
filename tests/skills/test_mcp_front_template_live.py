"""CR-8 live (ADR-0162): the MCP front template over a real backend route running a real agent.

The backend is a FastAPI app whose route verifies the caller's JWT, runs the plate inspection desk under the token's
tenant on a real model, and reports its spend in `X-Usage`. The front (the skill's template) is served over
streamable HTTP with OAuth and a paywall: the caller's token is forwarded and accepted by the backend, the run
envelope comes back unchanged, and the call is charged what the backend really spent.
"""

from __future__ import annotations

import json
import math
import socket

import httpx
import pytest
from fastapi import FastAPI, Header, HTTPException, Response
from fastmcp import Client
from fastmcp.utilities.tests import run_server_async

import examples.agent_quickstart as desk
from rag_wright.api import AgentLimits, Paywall, SqliteLedger, ainvoke_agent, measure_usage
from rag_wright.capabilities import manifests as m
from rag_wright.capabilities import registry as r
from rag_wright.harness.oauth import McpAuth, mcp_auth
from rag_wright.pack_sdk import Pricing
from tests.skills.test_mcp_front_template import _template

pytestmark = pytest.mark.model

ISSUER = "https://idp.example.com/realms/acme"


def _backend(verifier) -> FastAPI:
    app = FastAPI()

    @app.post("/inspections", operation_id="inspect_plates")
    async def inspect_plates(question: str, response: Response, authorization: str = Header(default="")) -> dict:
        token = await verifier.verify_token(authorization.removeprefix("Bearer "))
        if token is None:
            raise HTTPException(401, "invalid token")
        tenant = desk.DeskContext(organisation=token.claims["sub"], line="line-1")
        with measure_usage() as spent:
            result = await ainvoke_agent(desk.SLUG, {"question": question}, resources=None,
                                         limits=AgentLimits(scope=tenant))
        response.headers["X-Usage"] = json.dumps([
            {"model": name, "calls": used.calls, "input_tokens": used.input_tokens, "output_tokens": used.output_tokens,
             "cost_usd": None if used.calls_without_cost else used.cost_usd} for name, used in spent.by_model.items()])
        return {"run_id": result.run_id, "status": result.status,
                "output": result.output.model_dump() if result.output else None}

    return app


async def test_A_REAL_BACKEND_RUN_THROUGH_THE_FRONT_IS_SCOPED_BY_THE_CALLERS_TOKEN_AND_CHARGED(monkeypatch, tmp_path):
    from fastmcp.server.auth.providers.jwt import JWTVerifier, RSAKeyPair

    monkeypatch.setattr(m, "MANIFEST_SPECS", {})
    monkeypatch.setattr(r, "_canonical_slugs", set(r.ENGINE_CAPABILITY_SLUGS))
    monkeypatch.setenv("DESK_AGENT_MODEL", "qwen3.8-27b-modal-or")
    desk.register()
    desk.DOORS.clear()
    keys = RSAKeyPair.generate()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    resource = f"http://127.0.0.1:{port}/mcp"
    backend = _backend(JWTVerifier(public_key=keys.public_key, issuer=ISSUER, audience=resource))
    ledger = SqliteLedger(tmp_path / "credits.db")
    await ledger.grant("acme", 500, key="checkout-acme")
    records = []

    class Sink:
        async def record(self, record):
            records.append(record)

    front = _template().build_mcp_front(
        backend.openapi(), base_url="http://backend.local", transport=httpx.ASGITransport(backend),
        auth=mcp_auth(McpAuth(mode="resource_server", resource_url=resource, issuer=ISSUER, public_key=keys.public_key,
                              scopes=("mcp:use",))),
        scope_for=lambda token: (token.claims["sub"],), usage=Sink(),
        prices={"inspect_plates": Pricing(per_call=5, metered=True, minimum=1, maximum=200)},
        paywall=Paywall(ledger=ledger, credits_per_usd=10_000, top_up_url="https://portal.example.com/credits"))
    token = keys.create_token(subject="acme", issuer=ISSUER, audience=resource, scopes=["mcp:use"])

    async with run_server_async(front, port=port) as url:
        async with Client(url, auth=token) as client:
            done = (await client.call_tool("inspect_plates", {"question": "How many plates have the Pastry fault?"}))
            envelope = done.structured_content

    (record,) = records
    (charge,) = [e for e in await ledger.history("acme") if e.kind == "charge"]
    print(f"[live] {envelope}; {record.model_calls} calls, {record.input_tokens}+{record.output_tokens} tokens, "
          f"${record.cost_usd:.5f} -> charged {charge.credits}", flush=True)
    assert envelope["status"] == "done" and record.run_id == envelope["run_id"] and record.model_calls > 0
    assert charge.credits == 5 + min(max(math.ceil(record.cost_usd * 10_000), 1), 200)
    assert (await ledger.balance("acme")).held == 0
