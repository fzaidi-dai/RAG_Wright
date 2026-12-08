"""CR-5 live (ADR-0162): a real agent capability, priced, charged from a durable ledger over HTTP with OAuth.

The plate inspection desk with a metered price, served over streamable HTTP to signed-JWT callers, charged from a
`SqliteLedger` on a real model: a funded tenant's call is charged its `per_call` price plus what it really cost; a
tenant without credits is refused with the top-up link before any model call; each reads its credits.
"""

from __future__ import annotations

import dataclasses
import math
import socket

import pytest
from fastmcp import Client
from fastmcp.utilities.tests import run_server_async

import examples.agent_quickstart as desk
from rag_wright.api import Paywall, SqliteLedger, build_capability_mcp
from rag_wright.capabilities import manifests as m
from rag_wright.capabilities import registry as r
from rag_wright.harness.oauth import McpAuth, mcp_auth
from rag_wright.pack_sdk import Pricing

pytestmark = pytest.mark.model

ISSUER = "https://idp.example.com/realms/acme"
TOP_UP = "https://portal.example.com/credits"


async def test_A_REAL_PRICED_AGENT_IS_CHARGED_WHAT_IT_COST_AND_A_BROKE_TENANT_IS_REFUSED(monkeypatch, tmp_path) -> None:
    from fastmcp.server.auth.providers.jwt import RSAKeyPair

    monkeypatch.setattr(m, "MANIFEST_SPECS", {})
    monkeypatch.setattr(r, "_canonical_slugs", set(r.ENGINE_CAPABILITY_SLUGS))
    monkeypatch.setenv("DESK_AGENT_MODEL", "qwen3.8-27b-modal-or")
    desk.register()
    desk.DOORS.clear()
    m.MANIFEST_SPECS[desk.SLUG] = dataclasses.replace(
        m.MANIFEST_SPECS[desk.SLUG], pricing=Pricing(per_call=5, metered=True, input_per_1k=1, output_per_1k=2, minimum=1, maximum=200))
    ledger = SqliteLedger(tmp_path / "credits.db")
    await ledger.grant("acme", 300, key="checkout-acme")
    records = []

    class Sink:
        async def record(self, record):
            records.append(record)

    keys = RSAKeyPair.generate()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    resource = f"http://127.0.0.1:{port}/mcp"
    server = build_capability_mcp(
        desk.SLUG, usage=Sink(), resources_for=lambda tenant: None,
        auth=mcp_auth(McpAuth(mode="resource_server", resource_url=resource, issuer=ISSUER,
                              public_key=keys.public_key, scopes=("mcp:use",))),
        scope_for=lambda token: desk.DeskContext(organisation=token.claims["sub"], line="line-1"),
        paywall=Paywall(ledger=ledger, credits_per_usd=10_000, top_up_url=TOP_UP))

    def token(subject: str) -> str:
        return keys.create_token(subject=subject, issuer=ISSUER, audience=resource, scopes=["mcp:use"])

    question = {"inputs": {"question": "How many plates have the Pastry fault?"}}
    async with run_server_async(server, port=port) as url:
        async with Client(url, auth=token("acme")) as acme:
            done = (await acme.call_tool(desk.SLUG, question)).data
            acme_credits = (await acme.call_tool("credits", {})).data
        async with Client(url, auth=token("globex")) as globex:
            refused = await globex.call_tool(desk.SLUG, question, raise_on_error=False)

    (record,) = [rec for rec in records if not rec.nested and rec.capability == desk.SLUG]
    used = record.cost_usd * 10_000 + record.input_tokens * 1 / 1000 + record.output_tokens * 2 / 1000
    expected = 5 + min(max(math.ceil(used), 1), 200)
    (charge,) = [e for e in await ledger.history("acme") if e.kind == "charge"]
    print(f"[live] acme: {done['output']}; {record.model_calls} calls ${record.cost_usd:.5f} -> charged {charge.credits} "
          f"credits; credits now {acme_credits}; globex: {refused.content[0].text}", flush=True)
    assert done["status"] == "done" and charge.credits == expected and charge.run_id == done["run_id"]
    assert acme_credits["available"] == 300 - expected and acme_credits["held"] == 0
    assert refused.is_error and TOP_UP in refused.content[0].text
    assert [rec.capability for rec in records].count(desk.SLUG) == 1, "the refused call ran nothing"
