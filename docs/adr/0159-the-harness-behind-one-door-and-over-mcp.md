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

## Consequences

- PS-33 stays separate: it registers a harness as a capability for the engine's own invokers. It can reuse this
  envelope as its suspended result.
- A run's records live in the door's process; after a restart a resume finds the run in a durable checkpointer but
  starts with fresh records. A served product passes a durable checkpointer.
- Still open in this workstream: progress and background tasks for long runs (MCP-3),
  and the product's operations served as typed MCP tools (MCP-4).
