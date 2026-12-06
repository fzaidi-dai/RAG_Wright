# ADR-0156: The capability invokers are the ones built; the others wait for a first use

**Status:** accepted · **Date:** 2026-12-06 · **Related:** ADR-0117 (the invokers this amends), ADR-0118
(`impl_ref`), PS-33 (an agent capability kind), GR-5 (`docs/specs/engine-slimming/grounding-ledger.md`)

## Context

ADR-0117 named an invoker per capability kind (`ainvoke_subgraph`, `invoke_function` / `ainvoke_function`,
`invoke_model` / `ainvoke_model`, an agent-skill invoker), a uniform light retry and timeout on the function and
model invokers, and a `usage_scope` opened by every invoker. The grounding pass (GR-5) found three of these were
never built. `rag_wright.api.invoke` has `ainvoke_subgraph`, `invoke_model` and `ainvoke_model`. Each validates the
name against the catalog, resolves `impl_ref`, binds the workspace's models and opens a trace span. No product has
asked for the others.

## Decision

1. **Subgraph and model capabilities are the invokable kinds.** A `function`, `agent_skill` or `mcp_tool`
   capability is registered and discoverable but not invoked by name; the catalog says so
   (`capabilities/manifests.py`) and the MCP adapter refuses them. A function or agent-skill invoker is built
   when a first consumer needs one (an agent kind is PS-33).
2. **Retries and timeouts live in the model call layer, not the invoker.** Every model call made through the
   seam has a per-request timeout and the SDK's retries (`models/seam.py`), and a tag-parsed structured call
   re-asks on a parse failure (`models/tag_structured.py`). A subgraph keeps the LangGraph scaffold's retry and
   dead-letter. A second retry around these would multiply the worst case, as it once did (`models/seam.py`).
3. **Usage is measured by the caller.** An invoker opens a trace span; the cost of a call is collected by the
   caller's `measure_usage()` scope (EP-API-5), which covers several invocations at once.

## Consequences

ADR-0117 carries **Amended by: ADR-0156**. The public surface stays as it is.
