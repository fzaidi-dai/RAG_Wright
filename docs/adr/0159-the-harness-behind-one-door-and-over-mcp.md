# ADR-0159: A product's agent behind one door, opened at a configured tier, and served over MCP

**Status:** accepted · **Date:** 2026-12-07 · **Related:** ADR-0139 (the harness tier and its run scope), ADR-0099
(no tool takes a tenant from the model), ADR-0156 and PS-33 (an agent capability kind, later), MCP-1
(`docs/specs/harness-mcp/plan.md`)

## Context

A product may have no chat interface: its harness is the product, and other agents call it over MCP. The harness
already had the four run calls (`start_run`, `resume_run`, `read_run`, `stream_run`), pauses for a person
(`ask_the_user`, the workers' batched needs) and a scope the model never sees. What it lacked was a way to open a run
at the orchestrator without hand-wiring the builders, a way to keep a run's records (decisions, spend, calls) between
a pause and its resume across separate calls, and an MCP surface. `build_capability_mcp` serves one catalog capability,
not an agent.

## Decision

1. **`AgentDoor` is the one thing a surface depends on.** It takes the product's `AgentDefinition`, a
   `resources_for(context)` factory, settings, checkpointer, store and an `entry`, and offers `ask`, `answer` and
   `read`. It builds the agent per call (its tools are bound to the call's scope) and keeps a paused run's records by
   its thread until the run stops waiting.
2. **The entry tier is configuration.** `entry` is a string, a key of `ENTRIES` (`"chat_manager"` or
   `"orchestrator"`), checked when the door is made. Nothing else differs between the two, so a product moves between
   them in its settings, not its code; a surface never names a builder.
3. **`build_agent_mcp(door, *, scope_for, auth=None)` serves the door over MCP** with three tools, `ask`, `answer`
   and `status`, each returning one envelope (`run_id`, `outcome`, `answer`, `waiting_on`, `finished`). A pause is
   returned as `waiting_on_a_person` with the question, not held open, so it works with every client and outlives the
   connection. When the client declares it can be asked (MCP elicitation), the question is asked inside the same
   call and the answer resumes the run (MCP-2); a declined or cancelled question leaves the run waiting for
   `answer`, and `ask_inline=False` always returns the pause. `scope_for` turns the request's access token into the run's scope on every call, the resume included;
   no tool has a scope parameter.

4. **A run outlasts the call, for every kind of client (MCP-3).** A call that waits is sent MCP progress, one note
   per run event (`stream_run` and the new `stream_resume`). The tools are optional MCP tasks (SEP-1686): a client
   that speaks the tasks protocol gets a task handle and the run goes on in the server's Docket worker. Any other
   client passes `wait: false`: `AgentDoor.start`/`resume` run it in the background and `status` reports `running`.
   `fastmcp[tasks]` (pydocket) is a core dependency. Tasks (SEP-1686) have since left the MCP specification and
   are expected back as an extension (mcp 1.28 deprecates its experimental tasks API), so a client may or may not
   speak them: the waiting call and `wait: false` are the paths that need nothing from the client, and a plain MCP
   SDK client declaring no task support is tested on both.
5. **Whether a run is alive is its own record.** The stored state cannot say it (`RunOutcome`), so the door keeps a
   `RunRegistry`: `InMemoryRuns` for one process, `ValkeyRuns` for several. Its running mark is a key with a time to
   live renewed by a heartbeat, so a process that died mid-run leaves a mark that expires; a second call on a running
   run is refused (`RunBusy`); a failed attempt's error is kept for a day.
6. **The shared backend is Valkey**, the BSD-licensed Linux Foundation fork, not Redis (source-available from 7.4,
   AGPL from 8). Docket and `ValkeyRuns` speak the protocol through the MIT `redis` client, so either server works;
   the engine's docs and local setup use Valkey.

7. **A product's operations are served as typed MCP tools from its own `ToolSurface` (MCP-4).**
   `build_operations_mcp(surface, *, only, scope_for, resources_for, auth)` builds, per request, the same tools an
   agent run builds for the caller's scope (a FastMCP provider), so each tool is typed from its signature, answers as
   the agent's does, and takes no scope. `only` is required and checked against `exposed_names`: serving an operation
   to other agents is a decision. It mounts beside the agent's server. `ToolSurface` is unchanged, so no product's
   contract moves. The catalog's untyped `build_capability_mcp` stays for engine capabilities.

8. **OAuth 2.1, by configuration (MCP-5).** `McpAuth` + `mcp_auth(config)` give the provider both servers take as
   `auth=`, in one of two shapes. `resource_server`: an authorization server that speaks the MCP flow issues the
   tokens and this server checks them (JWKS or a fixed key, issuer, audience = the exact MCP URL, expiry, scopes).
   `oidc_proxy`: this server is the authorization server toward the MCP client (CIMD and DCR, PKCE S256, a consent
   page, rotating one-time refresh tokens) and signs the person in through the product's OIDC provider; its state is
   encrypted on Valkey when several processes serve. Requirements are Claude's and OpenAI's documented ones
   (2026-12-07). FastMCP's proxy lacks RFC 9207, so the engine adds `iss` to every authorization response and
   `authorization_response_iss_parameter_supported` to the metadata (ChatGPT's stable redirect needs both). The
   hosted clients' redirect URIs are allowed by default. A server mounted away from `resource_url`'s path refuses to
   start. Secrets come from environment variables the configuration names.

## Consequences

- PS-33 stays separate: it registers a harness as a capability for the engine's own invokers. It can reuse this
  envelope as its suspended result.
- A run's records live in the door's process; after a restart a resume finds the run in a durable checkpointer but
  starts with fresh records. A served product passes a durable checkpointer.
- Several server processes need three shared things: a durable checkpointer, `FASTMCP_DOCKET_URL` and a
  `ValkeyRuns`, on the same Valkey for the last two.
- The workstream is complete with MCP-5. A real connection from Claude or ChatGPT needs the server on a public HTTPS
  URL; the live tests cover the same flow against a local Keycloak with Claude Code's and ChatGPT's real CIMD documents.
