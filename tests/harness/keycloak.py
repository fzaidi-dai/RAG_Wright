"""A local Keycloak for the live OAuth tests, and a person who signs in to it without a browser.

`realm(...)` makes (or remakes) a test realm through Keycloak's admin REST API: a user, a confidential client for the
OIDC proxy, anonymous Dynamic Client Registration for any redirect (the resource-server mode, where Keycloak itself is
the authorization server MCP clients register with), and a default client scope that puts the MCP resource URL in
every token's audience.

`signed_in(authorize_url, redirect_prefix)` plays the person: it follows the authorization request, submits each
page's form (the provider's login with the user's credentials, the MCP server's consent with approval) and returns
the URL the flow finally redirects to under `redirect_prefix`, which carries the code.
"""

from __future__ import annotations

import os
import re
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin

import httpx

KEYCLOAK = os.environ.get("RAG_TEST_KEYCLOAK_URL", "http://127.0.0.1:8180")
USER, PASSWORD = "alice", "alice-password"


def _admin(client: httpx.Client) -> dict:
    token = client.post(f"{KEYCLOAK}/realms/master/protocol/openid-connect/token", data={
        "grant_type": "password", "client_id": "admin-cli", "username": "admin", "password": "admin"}).json()
    return {"Authorization": f"Bearer {token['access_token']}"}


def realm(name: str, *, proxy_redirects: list[str], audience: str) -> dict:
    """Make the realm `name` afresh; return its issuer, discovery URL, and the proxy client's id and secret."""
    with httpx.Client(timeout=30) as client:
        headers = _admin(client)
        base = f"{KEYCLOAK}/admin/realms"
        client.delete(f"{base}/{name}", headers=headers)
        client.post(base, headers=headers, json={"realm": name, "enabled": True}).raise_for_status()
        client.post(f"{base}/{name}/users", headers=headers, json={
            "username": USER, "enabled": True, "email": f"{USER}@example.com", "emailVerified": True,
            "firstName": "Alice", "lastName": "Test",
            "credentials": [{"type": "password", "value": PASSWORD, "temporary": False}]}).raise_for_status()
        client.post(f"{base}/{name}/clients", headers=headers, json={
            "clientId": "mcp-proxy", "enabled": True, "publicClient": False, "secret": "mcp-proxy-secret",
            "standardFlowEnabled": True, "redirectUris": proxy_redirects,
            "attributes": {"pkce.code.challenge.method": "S256"}}).raise_for_status()
        # Every token, whichever client asked for it, carries the MCP resource as its audience: the mapper goes on the
        # built-in `basic` scope, which every client has, registered by DCR or not.
        basic = next(sc["id"] for sc in client.get(f"{base}/{name}/client-scopes", headers=headers).json()
                     if sc["name"] == "basic")
        client.post(f"{base}/{name}/client-scopes/{basic}/protocol-mappers/models", headers=headers, json={
            "name": "mcp-audience", "protocol": "openid-connect", "protocolMapper": "oidc-audience-mapper",
            "config": {"included.custom.audience": audience, "access.token.claim": "true",
                       "id.token.claim": "false"}}).raise_for_status()
        # Anonymous DCR from any host and for any redirect: the trusted-hosts policy would refuse a loopback client.
        policies = client.get(f"{base}/{name}/components", headers=headers,
                              params={"type": "org.keycloak.services.clientregistration.policy.ClientRegistrationPolicy"})
        for policy in policies.json():
            if policy.get("providerId") == "trusted-hosts" and policy.get("subType") == "anonymous":
                client.delete(f"{base}/{name}/components/{policy['id']}", headers=headers).raise_for_status()
    issuer = f"{KEYCLOAK}/realms/{name}"
    return {"issuer": issuer, "discovery_url": f"{issuer}/.well-known/openid-configuration",
            "jwks_uri": f"{issuer}/protocol/openid-connect/certs", "client_id": "mcp-proxy",
            "client_secret": "mcp-proxy-secret"}


class _Form(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.action: str | None = None
        self.method = "get"
        self.fields: dict[str, str] = {}
        self.buttons: list[tuple[str, str]] = []
        self._in_form = False

    def handle_starttag(self, tag: str, attrs: list) -> None:
        a = {k: (v or "") for k, v in attrs}
        if tag == "form" and self.action is None:
            self.action, self.method, self._in_form = a.get("action", ""), a.get("method", "get").lower(), True
        elif tag == "input" and self._in_form and a.get("name"):
            if a.get("type", "text") in ("submit", "button"):
                self.buttons.append((a["name"], a.get("value", "")))
            else:
                self.fields[a["name"]] = a.get("value", "")
        elif tag == "button" and self._in_form and a.get("name"):
            self.buttons.append((a["name"], a.get("value", "")))

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self._in_form = False


class _Browser(httpx.Client):
    """A client that, like a browser, treats a loopback origin as secure: Keycloak's session cookies are `Secure`
    (they are `SameSite=None`), and a browser sends them to `http://127.0.0.1`; httpx alone would not."""

    def build_request(self, *args, **kwargs):
        for cookie in self.cookies.jar:
            if cookie.domain in ("127.0.0.1", "localhost", "localhost.local"):
                cookie.secure = False
        return super().build_request(*args, **kwargs)


def signed_in(authorize_url: str, redirect_prefix: str, *, steps: int = 20) -> str:
    """Follow `authorize_url` as a person would and return the final redirect under `redirect_prefix`."""
    with _Browser(timeout=30, follow_redirects=False) as browser:
        response = browser.get(authorize_url)
        for _ in range(steps):
            if response.is_redirect:
                location = urljoin(str(response.url), response.headers["location"])
                if location.startswith(redirect_prefix):
                    return location
                response = browser.get(location)
                continue
            form = _Form()
            form.feed(response.text)
            if form.action is None:
                raise AssertionError(f"no form and no redirect at {response.url}: {response.status_code} "
                                     f"{re.sub(r'<[^>]+>', ' ', response.text)[:300]}")
            fields = dict(form.fields)
            if "username" in fields or "password" in fields:
                fields.update(username=USER, password=PASSWORD)
            approve = [b for b in form.buttons if re.search(r"approve|allow|accept|yes", f"{b[0]} {b[1]}", re.I)]
            if approve:
                fields[approve[0][0]] = approve[0][1]
            target = urljoin(str(response.url), unescape(form.action)) if form.action else str(response.url)
            response = (browser.post(target, data=fields) if form.method == "post" else
                        browser.get(target, params=fields))
        raise AssertionError(f"the sign-in did not reach {redirect_prefix} in {steps} steps")
