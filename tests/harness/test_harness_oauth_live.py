"""MCP-5 live: the whole OAuth flow, as Claude and ChatGPT run it, against a local Keycloak.

The client is the MCP SDK's own OAuth client (the flow Claude Code runs), with a scripted person in place of a
browser (`tests/harness/keycloak.py`). Each test ends with a tool call that only an authorized caller can make, under
the scope its token's subject names.

- resource server: Keycloak is the authorization server; the client registers there (DCR), signs in with PKCE, and the
  token carries the MCP URL as its audience.
- OIDC proxy: our server is the authorization server and Keycloak the person's provider; the client registers by DCR,
  or presents the real Client ID Metadata Document Claude Code or ChatGPT publishes, which the proxy fetches.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from langchain_core.messages import AIMessage

from rag_wright.harness import AgentDoor, build_agent_mcp
from rag_wright.harness.oauth import McpAuth, mcp_auth
from tests.harness.fabric import FabricContext, _fabric, _resources, _settings, scripted
from tests.harness.keycloak import realm, signed_in

pytestmark = pytest.mark.oauth

RESOURCE_PORT = 8766
#: One port per proxy variant: a port just closed may not be free for the next one.
PROXY_PORTS = {"dcr": 8765, "claude-code-cimd": 8767, "chatgpt-cimd": 8768, "refresh": 8769}
CLAUDE_CODE_CIMD = "https://claude.ai/oauth/claude-code-client-metadata"
CHATGPT_CIMD = "https://chatgpt.com/oauth/client.json"
CHATGPT_REDIRECT = "https://chatgpt.com/connector_platform_oauth_redirect"
#: The last authorization response a test client received, for a test whose flow is refused after it.
_LAST_CALLBACK: dict = {}


class _Tokens:
    def __init__(self) -> None:
        self.tokens = self.client = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens) -> None:
        self.tokens = tokens

    async def get_client_info(self):
        return self.client

    async def set_client_info(self, info) -> None:
        self.client = info


def _server(auth: Any, subjects: list):
    door = AgentDoor(definition=_fabric(), resources_for=lambda context: _resources(), settings=_settings(),
                     model=scripted(AIMessage(content="Three jerseys.")))

    def scope_for(token):
        subjects.append(token.claims.get("sub"))
        return FabricContext(account=str(token.claims.get("sub")), season="ss26", collection="resort")

    return build_agent_mcp(door, scope_for=scope_for, auth=auth)


async def _ask_through_oauth(url: str, *, redirect_uri: str, metadata_url: str | None = None,
                             kept: _Tokens | None = None) -> tuple[dict, dict]:
    """Connect to `url` as an OAuth MCP client, sign in, and ask the agent; the answer and the authorization
    response the client received."""
    from fastmcp import Client
    from fastmcp.client.transports import StreamableHttpTransport
    from mcp.client.auth import OAuthClientProvider
    from mcp.shared.auth import OAuthClientMetadata

    answered: dict = {}

    async def redirect_handler(authorize_url: str) -> None:
        answered["callback"] = await asyncio.to_thread(signed_in, authorize_url, redirect_uri.split("?")[0])
        _LAST_CALLBACK["url"] = answered["callback"]

    async def callback_handler() -> tuple[str, str | None]:
        query = parse_qs(urlparse(answered["callback"]).query)
        answered["query"] = query
        return query["code"][0], query.get("state", [None])[0]

    oauth = OAuthClientProvider(
        url, OAuthClientMetadata(redirect_uris=[redirect_uri], client_name="rag-wright live test",
                                 grant_types=["authorization_code", "refresh_token"], response_types=["code"],
                                 token_endpoint_auth_method="none"),
        kept if kept is not None else _Tokens(), redirect_handler=redirect_handler, callback_handler=callback_handler,
        client_metadata_url=metadata_url)
    async with Client(StreamableHttpTransport(url, auth=oauth)) as client:
        done = (await client.call_tool("ask", {"message": "Find me a jersey."})).data
    return done, answered["query"]


@pytest.fixture(scope="module")
def keycloak() -> dict:
    return realm(f"mcp-{uuid.uuid4().hex[:8]}",
                 proxy_redirects=[f"http://127.0.0.1:{port}/auth/callback" for port in PROXY_PORTS.values()],
                 audience=f"http://127.0.0.1:{RESOURCE_PORT}/mcp")


async def test_A_RESOURCE_SERVER_TAKES_A_KEYCLOAK_TOKEN_A_CLIENT_REGISTERED_FOR_BY_DCR(keycloak) -> None:
    from fastmcp.utilities.tests import run_server_async

    subjects: list = []
    auth = mcp_auth(McpAuth(mode="resource_server", resource_url=f"http://127.0.0.1:{RESOURCE_PORT}/mcp",
                            issuer=keycloak["issuer"], jwks_uri=keycloak["jwks_uri"]))
    async with run_server_async(_server(auth, subjects), port=RESOURCE_PORT) as url:
        done, query = await _ask_through_oauth(url, redirect_uri="http://localhost:41234/callback")

    assert done["outcome"] == "complete" and subjects and subjects[0], (done, subjects)
    assert query["iss"] == [keycloak["issuer"]], "Keycloak names itself in the response (RFC 9207)"
    print(f"\nresource server: signed in by DCR at Keycloak, subject {subjects[0]}")


def _proxy_config(keycloak: dict, port: int) -> McpAuth:
    return McpAuth(mode="oidc_proxy", resource_url=f"http://127.0.0.1:{port}/mcp",
                   discovery_url=keycloak["discovery_url"], client_id=keycloak["client_id"],
                   forward_resource=False)


@pytest.mark.parametrize("client", [
    pytest.param({"redirect_uri": "http://localhost:41235/callback"}, id="dcr"),
    pytest.param({"redirect_uri": "http://localhost:41236/callback", "metadata_url": CLAUDE_CODE_CIMD},
                 id="claude-code-cimd"),
])
async def test_THE_PROXY_SIGNS_A_CLIENT_IN_THROUGH_KEYCLOAK(keycloak, monkeypatch, request, client) -> None:
    from fastmcp.utilities.tests import run_server_async

    monkeypatch.setenv("MCP_OAUTH_CLIENT_SECRET", keycloak["client_secret"])
    monkeypatch.setenv("MCP_OAUTH_SIGNING_KEY", f"live-{uuid.uuid4().hex}-signing-key")
    port = PROXY_PORTS[request.node.callspec.id]
    subjects: list = []
    server = _server(mcp_auth(_proxy_config(keycloak, port)), subjects)
    async with run_server_async(server, port=port) as url:
        done, query = await _ask_through_oauth(url, **client)

    assert done["outcome"] == "complete" and subjects and subjects[0], (done, subjects)
    assert query["iss"] == [f"http://127.0.0.1:{port}/"], "the proxy names itself in the response (RFC 9207)"
    print(f"\nproxy ({client.get('metadata_url', 'DCR')}): signed in through Keycloak, subject {subjects[0]}")


async def test_THE_PROXY_ISSUES_CHATGPT_A_CODE_AND_HOLDS_IT_TO_ITS_OWN_KEY(keycloak, monkeypatch) -> None:
    """ChatGPT's real CIMD document, fetched by the proxy: the person signs in and the code goes to ChatGPT's stable
    redirect with `iss`. The document prefers `private_key_jwt`, so redeeming the code takes an assertion signed with
    ChatGPT's own key: without it the exchange is refused, which is the protection, and why a test cannot finish it."""
    from fastmcp.utilities.tests import run_server_async

    monkeypatch.setenv("MCP_OAUTH_CLIENT_SECRET", keycloak["client_secret"])
    monkeypatch.setenv("MCP_OAUTH_SIGNING_KEY", f"live-{uuid.uuid4().hex}-signing-key")
    port = PROXY_PORTS["chatgpt-cimd"]
    async with run_server_async(_server(mcp_auth(_proxy_config(keycloak, port)), []), port=port) as url:
        with pytest.raises(Exception, match="client-assertion-type:jwt-bearer") as refused:
            await _ask_through_oauth(url, redirect_uri=CHATGPT_REDIRECT, metadata_url=CHATGPT_CIMD)

    callback = _LAST_CALLBACK["url"]
    query = parse_qs(urlparse(callback).query)
    assert callback.startswith(CHATGPT_REDIRECT) and query.get("code"), callback
    assert query["iss"] == [f"http://127.0.0.1:{port}/"]
    print(f"\nproxy (ChatGPT CIMD): code issued to {CHATGPT_REDIRECT} with iss; redeeming it without ChatGPT's key: "
          f"{str(refused.value)[:90]}")


async def test_A_REFRESH_TOKEN_FROM_THE_PROXY_WORKS_ONCE(keycloak, monkeypatch) -> None:
    """OAuth 2.1 for public clients, and Claude's requirement: a refresh returns a new refresh token, and the old one is
    refused (`invalid_grant`) once used."""
    import httpx
    from fastmcp.utilities.tests import run_server_async

    monkeypatch.setenv("MCP_OAUTH_CLIENT_SECRET", keycloak["client_secret"])
    monkeypatch.setenv("MCP_OAUTH_SIGNING_KEY", f"live-{uuid.uuid4().hex}-signing-key")
    port = PROXY_PORTS["refresh"]
    kept = _Tokens()
    async with run_server_async(_server(mcp_auth(_proxy_config(keycloak, port)), []), port=port) as url:
        await _ask_through_oauth(url, redirect_uri="http://localhost:41237/callback", kept=kept)
        first = kept.tokens.refresh_token
        async with httpx.AsyncClient() as http:
            def refresh(token: str):
                return http.post(f"http://127.0.0.1:{port}/token", data={
                    "grant_type": "refresh_token", "refresh_token": token, "client_id": kept.client.client_id})
            renewed = await refresh(first)
            reused = await refresh(first)

    assert renewed.status_code == 200, renewed.text
    assert renewed.json()["refresh_token"] != first, "the refresh token rotates"
    assert reused.status_code in (400, 401) and reused.json()["error"] == "invalid_grant", reused.text
    print("\nproxy refresh: rotated, and the used token refused")
