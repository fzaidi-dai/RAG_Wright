"""MCP-5 (ADR-0159): OAuth 2.1 for the agent's MCP servers, by configuration, to what Claude and ChatGPT require.

Hermetic: the metadata each mode publishes and the 401 an unauthenticated call gets, checked field by field against
the two clients' documented requirements; tokens with the wrong audience, issuer or expiry refused; RFC 9207 `iss` on
the proxy's authorization responses; the redirect allowlist; configuration that cannot work refused when it is read.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from langchain_core.messages import AIMessage
from starlette.testclient import TestClient

from rag_wright.harness import AgentDoor, build_agent_mcp
from rag_wright.harness.oauth import DEFAULT_CLIENT_REDIRECTS, McpAuth, mcp_auth
from tests.harness.fabric import FabricContext, _fabric, _resources, _settings, scripted

RESOURCE = "https://mcp.example.com/mcp"
ISSUER = "https://idp.example.com/realms/acme"
PROVIDER = {
    "issuer": ISSUER,
    "authorization_endpoint": f"{ISSUER}/protocol/openid-connect/auth",
    "token_endpoint": f"{ISSUER}/protocol/openid-connect/token",
    "jwks_uri": f"{ISSUER}/protocol/openid-connect/certs",
    "response_types_supported": ["code"],
    "subject_types_supported": ["public"],
    "id_token_signing_alg_values_supported": ["RS256"],
}


def _server(auth: Any, seen: list | None = None):
    door = AgentDoor(definition=_fabric(), resources_for=lambda context: _resources(), settings=_settings(),
                     model=scripted(AIMessage(content="Three jerseys.")))

    def scope_for(token):
        if seen is not None:
            seen.append(token.claims.get("sub"))
        return FabricContext(account=token.claims.get("sub", "x"), season="ss26", collection="resort")

    return build_agent_mcp(door, scope_for=scope_for, auth=auth)


def _app(auth: Any, seen: list | None = None):
    return _server(auth, seen).http_app(path="/mcp")


@pytest.fixture
def keys():
    from fastmcp.server.auth.providers.jwt import RSAKeyPair

    return RSAKeyPair.generate()


def _resource_server(keys) -> McpAuth:
    return McpAuth(mode="resource_server", resource_url=RESOURCE, issuer=ISSUER,
                   public_key=keys.public_key, scopes=("mcp:use",))


@pytest.fixture
def proxy(monkeypatch):
    from fastmcp.server.auth.oidc_proxy import OIDCConfiguration, OIDCProxy

    monkeypatch.setenv("MCP_OAUTH_CLIENT_SECRET", "upstream-secret")
    monkeypatch.setenv("MCP_OAUTH_SIGNING_KEY", "a-long-random-signing-key-for-tests-only")
    monkeypatch.setattr(OIDCProxy, "get_oidc_configuration",
                        lambda self, url, strict, timeout_seconds: OIDCConfiguration(**PROVIDER))
    return McpAuth(mode="oidc_proxy", resource_url=RESOURCE, discovery_url=f"{ISSUER}/.well-known/openid-configuration",
                   client_id="mcp-server", consent=False)


def _metadata_of_resource(client: TestClient) -> dict:
    response = client.get("/.well-known/oauth-protected-resource/mcp")
    assert response.status_code == 200, response.text
    return response.json()


# --- configuration ---------------------------------------------------------------------------------------


def test_CONFIGURATION_THAT_CANNOT_WORK_IS_REFUSED_WHEN_IT_IS_READ() -> None:
    with pytest.raises(ValueError, match="https"):
        McpAuth(mode="resource_server", resource_url="http://mcp.example.com/mcp", issuer=ISSUER, jwks_uri="x")
    with pytest.raises(ValueError, match="path"):
        McpAuth(mode="resource_server", resource_url="https://mcp.example.com", issuer=ISSUER, jwks_uri="x")
    with pytest.raises(ValueError, match="issuer"):
        McpAuth(mode="resource_server", resource_url=RESOURCE)
    with pytest.raises(ValueError, match="discovery_url"):
        McpAuth(mode="oidc_proxy", resource_url=RESOURCE)
    McpAuth(mode="resource_server", resource_url="http://localhost:8000/mcp", issuer=ISSUER, jwks_uri="x")


def test_A_MISSING_SECRET_IS_NAMED(monkeypatch) -> None:
    monkeypatch.delenv("MCP_OAUTH_CLIENT_SECRET", raising=False)
    monkeypatch.setenv("MCP_OAUTH_SIGNING_KEY", "k")
    config = McpAuth(mode="oidc_proxy", resource_url=RESOURCE, discovery_url=f"{ISSUER}/x", client_id="c")
    with pytest.raises(KeyError, match="MCP_OAUTH_CLIENT_SECRET"):
        mcp_auth(config)


def test_A_SERVER_MOUNTED_AWAY_FROM_ITS_RESOURCE_URL_REFUSES_TO_START(keys) -> None:
    with pytest.raises(ValueError, match="/agent"):
        _server(mcp_auth(_resource_server(keys))).http_app(path="/agent")


# --- resource server ---------------------------------------------------------------------------------------


def test_THE_RESOURCE_SERVER_PUBLISHES_WHAT_CLAUDE_AND_CHATGPT_READ(keys) -> None:
    client = TestClient(_app(mcp_auth(_resource_server(keys))))

    metadata = _metadata_of_resource(client)
    assert metadata["resource"] == RESOURCE, "the resource is the exact MCP URL, path included"
    assert metadata["authorization_servers"][0].rstrip("/") == ISSUER, "the issuer is listed first"
    assert "mcp:use" in metadata["scopes_supported"]

    unauthenticated = client.post("/mcp", json={})
    assert unauthenticated.status_code == 401
    challenge = unauthenticated.headers["www-authenticate"]
    assert challenge.startswith("Bearer") and "resource_metadata=" in challenge
    assert "/.well-known/oauth-protected-resource/mcp" in challenge


@pytest.mark.parametrize("bad", [
    {"audience": "https://another.example.com/mcp"},
    {"issuer": "https://elsewhere.example.com"},
    {"expires_in_seconds": -60},
])
def test_A_TOKEN_FOR_ANOTHER_AUDIENCE_FROM_ANOTHER_ISSUER_OR_EXPIRED_IS_REFUSED(keys, bad) -> None:
    claims = {"subject": "alice", "issuer": ISSUER, "audience": RESOURCE, "scopes": ["mcp:use"], **bad}
    client = TestClient(_app(mcp_auth(_resource_server(keys))))

    response = client.post("/mcp", headers={"Authorization": f"Bearer {keys.create_token(**claims)}"}, json={})

    assert response.status_code == 401


async def test_A_GOOD_TOKEN_REACHES_THE_AGENT_AND_ITS_SUBJECT_IS_THE_SCOPE(keys) -> None:
    from fastmcp import Client
    from fastmcp.utilities.tests import run_server_async

    seen: list = []
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    resource = f"http://127.0.0.1:{port}/mcp"
    auth = mcp_auth(McpAuth(mode="resource_server", resource_url=resource, issuer=ISSUER,
                            public_key=keys.public_key, scopes=("mcp:use",)))
    token = keys.create_token(subject="alice", issuer=ISSUER, audience=resource, scopes=["mcp:use"])
    async with run_server_async(_server(auth, seen), port=port) as url:
        async with Client(url, auth=token) as client:
            done = (await client.call_tool("ask", {"message": "Find me a jersey."})).data

    assert done["outcome"] == "complete" and seen == ["alice"]


# --- OIDC proxy ----------------------------------------------------------------------------------------------


def _metadata_of_server(client: TestClient) -> dict:
    response = client.get("/.well-known/oauth-authorization-server")
    assert response.status_code == 200, response.text
    return response.json()


def test_THE_PROXY_PUBLISHES_WHAT_CLAUDE_AND_CHATGPT_READ(proxy) -> None:
    client = TestClient(_app(mcp_auth(proxy)))

    resource = _metadata_of_resource(client)
    server = _metadata_of_server(client)

    assert resource["resource"] == RESOURCE
    assert resource["authorization_servers"][0] == server["issuer"], "the PRM's first server is this issuer"
    assert "S256" in server["code_challenge_methods_supported"]
    assert server["client_id_metadata_document_supported"] is True
    assert "none" in server["token_endpoint_auth_methods_supported"], "Claude chooses CIMD only with `none`"
    assert server["registration_endpoint"], "DCR for clients without CIMD"
    assert server["authorization_response_iss_parameter_supported"] is True, "RFC 9207, for ChatGPT's stable redirect"


def test_EVERY_AUTHORIZATION_RESPONSE_CARRIES_THE_ISSUER(proxy) -> None:
    """RFC 9207: an error answered to the client's redirect URI carries `iss`, equal to the metadata's `issuer`."""
    client = TestClient(_app(mcp_auth(proxy)), follow_redirects=False)
    issuer = _metadata_of_server(client)["issuer"]
    registered = client.post("/register", json={"redirect_uris": ["https://claude.ai/api/mcp/auth_callback"],
                                                "token_endpoint_auth_method": "none",
                                                "grant_types": ["authorization_code", "refresh_token"],
                                                "response_types": ["code"]}).json()

    answered = client.get("/authorize", params={
        "client_id": registered["client_id"], "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
        "response_type": "code", "state": "s1", "code_challenge": "x" * 43, "code_challenge_method": "plain",
        "resource": RESOURCE})

    assert answered.status_code in (302, 303, 307), answered.text
    query = parse_qs(urlparse(answered.headers["location"]).query)
    assert query.get("error") and query.get("state") == ["s1"], query
    assert query.get("iss") == [issuer]


def test_A_REQUEST_ONWARD_TO_THE_PROVIDER_IS_NOT_GIVEN_AN_ISSUER() -> None:
    from rag_wright.harness.oauth import _issued

    onward = f"{ISSUER}/auth?response_type=code&client_id=c&state=s&redirect_uri=x".encode()
    assert _issued(b"location", onward, "https://mcp.example.com/") == (b"location", onward)


@pytest.mark.parametrize("uri, allowed", [
    ("https://claude.ai/api/mcp/auth_callback", True),
    ("https://chatgpt.com/connector_platform_oauth_redirect", True),
    ("https://chatgpt.com/connector/oauth/abc123", True),
    ("http://localhost:3118/callback", True),
    ("http://127.0.0.1:50211/callback", True),
    ("https://evil.example.com/callback", False),
    ("http://localhost@evil.example.com/callback", False),
])
def test_THE_HOSTED_CLIENTS_REDIRECTS_ARE_ALLOWED_AND_NO_OTHERS(proxy, uri, allowed) -> None:
    client = TestClient(_app(mcp_auth(proxy)))

    registered = client.post("/register", json={"redirect_uris": [uri], "token_endpoint_auth_method": "none",
                                                "grant_types": ["authorization_code", "refresh_token"],
                                                "response_types": ["code"]})

    assert (registered.status_code == 201) is allowed, (uri, registered.status_code, registered.text)


def test_THE_DEFAULT_REDIRECTS_ARE_THE_DOCUMENTED_ONES() -> None:
    assert DEFAULT_CLIENT_REDIRECTS == (
        "https://claude.ai/api/mcp/auth_callback",
        "https://chatgpt.com/connector_platform_oauth_redirect",
        "https://chatgpt.com/connector/oauth/*",
        "http://localhost:*",
        "http://127.0.0.1:*",
    )


# --- the proxy's state, shared through Valkey ------------------------------------------------------------------


@pytest.mark.valkey
async def test_A_CLIENT_REGISTERED_WITH_ONE_PROCESS_IS_KNOWN_TO_ANOTHER(proxy) -> None:
    import os
    import uuid

    url = os.environ.get("RAG_TEST_VALKEY_URL", "redis://127.0.0.1:6380/0")
    shared = proxy.model_copy(update={"storage_url": url})
    one, two = TestClient(_app(mcp_auth(shared))), TestClient(_app(mcp_auth(shared)))
    redirect = f"http://localhost:4000/callback/{uuid.uuid4().hex}"

    registered = one.post("/register", json={"redirect_uris": [redirect], "token_endpoint_auth_method": "none",
                                             "grant_types": ["authorization_code", "refresh_token"],
                                             "response_types": ["code"]})
    assert registered.status_code == 201
    asked = two.get("/authorize", follow_redirects=False, params={
        "client_id": registered.json()["client_id"], "redirect_uri": redirect, "response_type": "code",
        "state": "s", "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
        "code_challenge_method": "S256", "resource": RESOURCE})

    assert asked.status_code in (302, 303, 307)
    assert urlparse(asked.headers["location"]).netloc == "idp.example.com", "the second process knew the client"
