"""OAuth 2.1 for the agent's MCP servers, chosen by configuration.

A third-party agent product (Claude, ChatGPT, ...) connects to a remote MCP server only through the MCP authorization
flow: it reads the server's protected resource metadata (RFC 9728), finds the authorization server, registers itself
(a Client ID Metadata Document, or Dynamic Client Registration), runs the authorization code flow with PKCE (S256),
and sends the access token as a bearer token. `McpAuth` describes how this product takes part, and `mcp_auth(config)`
returns the FastMCP auth provider that `build_agent_mcp` and `build_operations_mcp` take as `auth=`.

**Two shapes, because identity providers differ.**

- `resource_server`: an authorization server that already speaks the MCP flow (DCR or CIMD, PKCE, an audience in the
  token) issues the tokens; this server only checks them (signature against its JWKS, issuer, audience, expiry) and
  advertises where to get one.
- `oidc_proxy`: the product signs people in with a plain OIDC provider (Google, Entra, Okta, ...) that registers no
  clients on demand. This server is then the authorization server toward the MCP client: it publishes the metadata,
  accepts CIMD and DCR, runs PKCE, shows a consent page, and sends the person to the provider to sign in. Its state
  (registered clients, codes, tokens) is encrypted and kept on Valkey when several processes serve.

**What the two clients require, and where each is met** (their docs, 2026-12-07):

- the resource metadata's `resource` is the exact MCP URL, path included, and the token's audience is that URL;
- the first authorization server listed is the issuer (Claude uses only the first);
- an unauthenticated call is a 401 with `WWW-Authenticate: Bearer resource_metadata=...`;
- the authorization server advertises S256, CIMD together with the `none` token endpoint auth method (Claude chooses
  CIMD only then), and a registration endpoint for DCR;
- it returns `iss` on every authorization response and says so (RFC 9207). ChatGPT then uses its stable redirect URI;
  FastMCP's proxy does neither, so `_IssuedResponses` adds both;
- the redirect URIs of the hosted clients are allowed: `DEFAULT_CLIENT_REDIRECTS`.

Secrets never sit in the configuration: it names the environment variables that hold them.
"""

from __future__ import annotations

import json
import os
from typing import Any, Literal
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from pydantic import BaseModel, Field, model_validator

#: The redirect URIs of the hosted agent products, allowed unless the configuration names its own: Claude's web,
#: desktop and mobile apps; ChatGPT's stable and per-connection redirects; and a loopback on any port (Claude Code,
#: and other local clients).
DEFAULT_CLIENT_REDIRECTS: tuple[str, ...] = (
    "https://claude.ai/api/mcp/auth_callback",
    "https://chatgpt.com/connector_platform_oauth_redirect",
    "https://chatgpt.com/connector/oauth/*",
    "http://localhost:*",
    "http://127.0.0.1:*",
)

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class McpAuth(BaseModel):
    """How the agent's MCP server authenticates its callers. See the module docstring for the two modes."""

    model_config = {"frozen": True}

    mode: Literal["resource_server", "oidc_proxy"]
    #: The MCP endpoint's public URL, exactly as a person enters it in their agent product, path included
    #: (`https://mcp.example.com/mcp`). It is the protected resource and the audience every token must carry.
    resource_url: str
    #: Scopes the server requires and advertises.
    scopes: tuple[str, ...] = ()

    # --- resource_server ---
    #: The authorization server's issuer, exactly as its tokens carry it; advertised first.
    issuer: str | None = None
    #: Where its signing keys are published. Or `public_key` (PEM) for a fixed key.
    jwks_uri: str | None = None
    public_key: str | None = None
    #: Further authorization servers to advertise after `issuer`.
    other_authorization_servers: tuple[str, ...] = ()
    algorithm: str = "RS256"

    # --- oidc_proxy ---
    #: The OIDC provider's discovery document (`.../.well-known/openid-configuration`).
    discovery_url: str | None = None
    #: The client this server is registered as at the provider.
    client_id: str | None = None
    #: The environment variable holding that client's secret.
    client_secret_env: str = "MCP_OAUTH_CLIENT_SECRET"
    #: The environment variable holding the key this server signs its own tokens with and encrypts its OAuth state by.
    signing_key_env: str = "MCP_OAUTH_SIGNING_KEY"
    #: Where the OAuth state lives: a Valkey `redis://` URL shared by every process, or `None` for this machine's disk.
    storage_url: str | None = None
    #: The redirect URIs MCP clients may use (patterns: `*` for a port or a path tail).
    redirect_uris: tuple[str, ...] = DEFAULT_CLIENT_REDIRECTS
    #: Ask the person to approve each client (`"remember"`: once per client). Turning it off lets any registered client
    #: obtain a token for a signed-in person without their say: keep it on unless the provider shows its own.
    consent: bool | Literal["remember"] = True
    #: Send the client's `resource` parameter on to the provider (RFC 8707). Off for a provider that refuses it.
    forward_resource: bool = True
    #: Extra parameters for the provider's authorization request (`{"prompt": "consent"}` and the like).
    extra_authorize_params: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _complete(self) -> McpAuth:
        url = urlparse(self.resource_url)
        if url.scheme != "https" and not (url.scheme == "http" and url.hostname in _LOCAL_HOSTS):
            raise ValueError(f"resource_url must be https (http only on a local host): {self.resource_url!r}")
        if not url.path or url.path == "/":
            raise ValueError("resource_url must include the MCP endpoint's path, e.g. https://mcp.example.com/mcp")
        if self.mode == "resource_server":
            if not self.issuer or not (self.jwks_uri or self.public_key):
                raise ValueError("a resource_server needs `issuer` and one of `jwks_uri` or `public_key`")
        elif not self.discovery_url or not self.client_id:
            raise ValueError("an oidc_proxy needs `discovery_url` and `client_id`")
        return self

    @property
    def base_url(self) -> str:
        url = urlparse(self.resource_url)
        return f"{url.scheme}://{url.netloc}"

    @property
    def mcp_path(self) -> str:
        return urlparse(self.resource_url).path


def mcp_auth(config: McpAuth) -> Any:
    """The FastMCP auth provider for `config`. Raises `KeyError` naming a secret's environment variable when unset."""
    if config.mode == "resource_server":
        return _resource_server(config)
    return _oidc_proxy(config)


def _resource_server(config: McpAuth) -> Any:
    from fastmcp.server.auth import RemoteAuthProvider
    from fastmcp.server.auth.providers.jwt import JWTVerifier

    verifier = JWTVerifier(jwks_uri=config.jwks_uri, public_key=config.public_key, issuer=config.issuer,
                           audience=config.resource_url, algorithm=config.algorithm,
                           required_scopes=list(config.scopes) or None)

    class ResourceServer(_AtItsPath, RemoteAuthProvider):
        pass

    provider = ResourceServer(token_verifier=verifier, base_url=config.base_url,
                              authorization_servers=[config.issuer, *config.other_authorization_servers],
                              scopes_supported=list(config.scopes) or None)
    provider._configured_path = config.mcp_path
    return provider


def _oidc_proxy(config: McpAuth) -> Any:
    from fastmcp.server.auth.oidc_proxy import OIDCProxy

    signing_key = _secret(config.signing_key_env)

    class Proxy(_IssuedResponses, _AtItsPath, OIDCProxy):
        pass

    provider = Proxy(config_url=config.discovery_url, client_id=config.client_id,
                     client_secret=_secret(config.client_secret_env), base_url=config.base_url,
                     required_scopes=list(config.scopes) or None,
                     allowed_client_redirect_uris=list(config.redirect_uris), jwt_signing_key=signing_key,
                     client_storage=_storage(config.storage_url, signing_key),
                     require_authorization_consent=config.consent, forward_resource=config.forward_resource,
                     extra_authorize_params=config.extra_authorize_params or None, enable_cimd=True)
    provider._configured_path = config.mcp_path
    return provider


def _secret(env: str) -> str:
    value = os.environ.get(env)
    if not value:
        raise KeyError(f"set {env} (in the environment or .env): the MCP server's OAuth configuration needs it")
    return value


def _storage(url: str | None, signing_key: str) -> Any:
    """The OAuth state on Valkey, encrypted with a key derived from the signing key; `None` keeps FastMCP's default
    (encrypted files on this machine)."""
    if url is None:
        return None
    from key_value.aio.stores.redis import RedisStore
    from key_value.aio.wrappers.encryption import FernetEncryptionWrapper

    return FernetEncryptionWrapper(RedisStore(url=url), source_material=signing_key, salt="rag-wright-mcp-oauth-state")


class _AtItsPath:
    """Refuse to serve the MCP endpoint anywhere but the configured path: the resource URL, and with it every token's
    audience, is that path, so a server mounted elsewhere would advertise one resource and accept tokens for another."""

    _configured_path: str | None = None

    def set_mcp_path(self, mcp_path: str | None) -> None:
        if self._configured_path is not None and mcp_path is not None and mcp_path != self._configured_path:
            raise ValueError(f"the MCP endpoint is served at {mcp_path!r} but McpAuth.resource_url names "
                             f"{self._configured_path!r}: serve it there, or change resource_url")
        super().set_mcp_path(mcp_path)  # type: ignore[misc]


class _IssuedResponses:
    """RFC 9207 for FastMCP's proxy: `iss` on every authorization response, and the metadata saying so."""

    def get_routes(self, mcp_path: str | None = None) -> list[Any]:
        routes = super().get_routes(mcp_path)  # type: ignore[misc]
        issuer = self._issuer()
        for route in routes:
            if hasattr(route, "app"):
                metadata = route.path.startswith("/.well-known/oauth-authorization-server")
                route.app = _IssuerOnResponses(route.app, issuer, metadata=metadata)
        return routes

    def _issuer(self) -> str:
        from pydantic import AnyHttpUrl

        # As the metadata serializes it, so the two compare equal byte for byte.
        return str(AnyHttpUrl(str(getattr(self, "issuer_url", None) or self.base_url)))  # type: ignore[attr-defined]


class _IssuerOnResponses:
    """An ASGI wrapper: adds `iss` to an authorization response (a redirect carrying `state` and a `code` or an
    `error`, not a request onward to the provider) and, on the metadata route, the RFC 9207 flag."""

    def __init__(self, app: Any, issuer: str, *, metadata: bool) -> None:
        self._app, self._issuer, self._metadata = app, issuer, metadata

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self._app(scope, receive, send)
            return
        if self._metadata:
            await self._app(scope, receive, _FlaggedMetadata(send))
            return

        async def sending(message: dict) -> None:
            if message["type"] == "http.response.start" and 300 <= message["status"] < 400:
                message = {**message, "headers": [_issued(k, v, self._issuer) for k, v in message["headers"]]}
            await send(message)

        await self._app(scope, receive, sending)


def _issued(name: bytes, value: bytes, issuer: str) -> tuple[bytes, bytes]:
    if name.lower() != b"location":
        return name, value
    url = urlparse(value.decode())
    query = parse_qs(url.query, keep_blank_values=True)
    answers = "state" in query and ("code" in query or "error" in query)
    if not answers or "response_type" in query or "iss" in query:
        return name, value
    pairs = [(k, v) for k, vs in query.items() for v in vs] + [("iss", issuer)]
    return name, urlunparse(url._replace(query=urlencode(pairs))).encode()


class _FlaggedMetadata:
    """Collects the metadata response and adds `authorization_response_iss_parameter_supported: true`."""

    def __init__(self, send: Any) -> None:
        self._send, self._start, self._body = send, None, b""

    async def __call__(self, message: dict) -> None:
        if message["type"] == "http.response.start":
            self._start = message
            return
        if message["type"] != "http.response.body":
            await self._send(message)
            return
        self._body += message.get("body", b"")
        if message.get("more_body"):
            return
        body = self._body
        if self._start and self._start["status"] == 200:
            document = json.loads(body)
            document["authorization_response_iss_parameter_supported"] = True
            body = json.dumps(document).encode()
        start = self._start or {"type": "http.response.start", "status": 200, "headers": []}
        headers = [(k, v) for k, v in start["headers"] if k.lower() != b"content-length"]
        await self._send({**start, "headers": [*headers, (b"content-length", str(len(body)).encode())]})
        await self._send({"type": "http.response.body", "body": body})
