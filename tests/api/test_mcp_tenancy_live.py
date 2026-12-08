"""CR-2 live (ADR-0162): a real agent capability served over streamable HTTP with OAuth, to two tenants.

Tokens are signed JWTs (a local key pair, the resource-server mode a product runs behind its identity provider);
the agent runs on a real model. Each tenant's call runs and is metered under the scope its token names, and the
other tenant cannot read the run.
"""

from __future__ import annotations

import socket

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from fastmcp.utilities.tests import run_server_async

import examples.agent_quickstart as desk
from rag_wright.api import build_capability_mcp
from rag_wright.capabilities import manifests as m
from rag_wright.capabilities import registry as r
from rag_wright.harness.oauth import McpAuth, mcp_auth

pytestmark = pytest.mark.model

ISSUER = "https://idp.example.com/realms/acme"


async def test_A_REAL_AGENT_OVER_HTTP_RUNS_UNDER_EACH_CALLERS_SCOPE(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastmcp.server.auth.providers.jwt import RSAKeyPair

    monkeypatch.setattr(m, "MANIFEST_SPECS", {})
    monkeypatch.setattr(r, "_canonical_slugs", set(r.ENGINE_CAPABILITY_SLUGS))
    monkeypatch.setenv("DESK_AGENT_MODEL", "qwen3.8-27b-modal-or")
    desk.register()
    desk.DOORS.clear()
    records = []

    class Sink:
        async def record(self, record):
            records.append(record)

    keys = RSAKeyPair.generate()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    resource = f"http://127.0.0.1:{port}/mcp"
    auth = mcp_auth(McpAuth(mode="resource_server", resource_url=resource, issuer=ISSUER,
                            public_key=keys.public_key, scopes=("mcp:use",)))
    server = build_capability_mcp(
        desk.SLUG, auth=auth, usage=Sink(), resources_for=lambda tenant: None,
        scope_for=lambda token: desk.DeskContext(organisation=token.claims["sub"], line="line-1"))

    def token(subject: str) -> str:
        return keys.create_token(subject=subject, issuer=ISSUER, audience=resource, scopes=["mcp:use"])

    async with run_server_async(server, port=port) as url:
        async with Client(url, auth=token("acme")) as acme:
            done = (await acme.call_tool(desk.SLUG, {"inputs": {"question": "How many plates have the Stains fault?"}})).data
            read = (await acme.call_tool(f"{desk.SLUG}_status", {"run_id": done["run_id"]})).data
        async with Client(url, auth=token("globex")) as globex:
            with pytest.raises(ToolError):
                await globex.call_tool(f"{desk.SLUG}_status", {"run_id": done["run_id"]})

    top = [rec for rec in records if not rec.nested and rec.capability == desk.SLUG]
    print(f"[live] acme: {done['status']} {done['output']}; read back {read['status']}; "
          f"record {top[0].scope} {top[0].caller} {top[0].model_calls} calls ${top[0].cost_usd:.5f}", flush=True)
    assert done["status"] == "done" and read["status"] == "done" and read["run_id"] == done["run_id"]
    assert (top[0].scope, top[0].caller, top[0].run_id) == (("acme", "line-1"), "acme", done["run_id"])
    assert top[0].model_calls > 0 and top[0].cost_usd > 0
