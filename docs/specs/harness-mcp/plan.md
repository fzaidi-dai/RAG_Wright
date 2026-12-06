# Harness over MCP

**Status: complete 2026-12-07 (MCP-1 to MCP-4, ADR-0159).**

**Goal.** A product whose harness is the product (no chat interface, possibly no chat-manager) serves its agent to
other agents over MCP: an orchestrator with workers holding the product's capabilities as tools, pausing for
answers, with the scope taken from the authenticated request and never from the model. API routes stay available for
a later UI. Which tier opens a run is configuration, and no surface is coupled to how the tiers are built.

Grounded 2026-12-07 against the harness tier after 0.22.0 and FastMCP 3.4.6 (`Context.elicit`, `report_progress`,
`tool(task=TaskConfig)`, `FastMCP(auth=)`, `get_access_token`).

| Id | What | Verify | Status |
|---|---|---|---|
| MCP-1 | `AgentDoor` (entry tier by configuration, `ask`/`answer`/`read`, a paused run's records kept to its resume) and `build_agent_mcp` (`ask`, `answer`, `status`; one envelope; `scope_for` per call; ADR-0159) | hermetic: both entries pause and finish; a blocked worker's need reaches the caller through the orchestrator; another scope cannot read or answer; no tool takes a scope; scope resolved per call. Live: both entries over MCP on a real model | done 2026-12-07 |
| MCP-2 | Inline elicitation: when the client supports it, ask through `ctx.elicit` and resume in the same call; otherwise the returned pause | hermetic with a client that elicits and one that does not; live | done 2026-12-07: asked inline, declined leaves it waiting, `ask_inline=False`; live on the orchestrator entry (3 calls) |
| MCP-3 | Long runs: a streaming resume on the harness, progress from `RunEvent`s through `report_progress`, background tasks (`TaskConfig`) with a liveness record | hermetic; live run past a client timeout | done 2026-12-07: `stream_resume`; `RunRegistry` (`InMemoryRuns`, `ValkeyRuns`); `AgentDoor.start`/`resume`/`live`, `RunBusy`; progress, `wait: false` and optional MCP tasks; `fastmcp[tasks]` core; Valkey (`valkey/valkey:8`) for the shared queue and registry; over HTTP with bearer tokens each call (a task included) runs under its own token, and with `auth=` a tokenless call is refused; a task asks inline (`input_required`). Live on a real model with Valkey: progress, a task, a background run (6 calls) |
| MCP-4 | A product's operations served as typed MCP tools from its operations registry (the direct-capability subset), with the no-scope guard; the backend skill updated | hermetic guard and parity; live | done 2026-12-07: `build_operations_mcp` (a FastMCP provider building the surface's tools per request; `only` required and checked; tokenless refused with a clear error); mounts beside the agent; skills updated. Live: two accounts' workspaces on ArcadeDB over HTTP with tokens, each counts its own, beside a live agent |
