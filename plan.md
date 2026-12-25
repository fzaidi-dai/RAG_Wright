# plan.md: how RAG_Wright's work is planned

The original phased build plan (Phase 0 to 5, July 2026) is complete or retired, and is archived at
`docs/archive/misc/plan-v0.1.md`. Work now runs as workstreams: each has its own plan and ledger under
`docs/specs/<name>/`, agreed before it starts, and is worked one task at a time with an approval gate (`CLAUDE.md`).

- **What the engine is and guarantees:** `SPEC.md`.
- **Where the work is, and what is open:** `tasks.md`.
- **Why things are the way they are:** `docs/adr/` (every ADR with its status in `docs/adr/README.md`).

| Workstream | Plan and ledger | State |
|---|---|---|
| Evals from failed runs | `docs/specs/agent-run-evals/plan.md` | complete 2026-12-25 |
| ATIF trajectories | `docs/specs/atif/plan.md` | complete 2026-12-24 |
| Worker patterns | `docs/specs/worker-patterns/plan.md` | complete 2026-12-25 |
| Model routing | `docs/specs/model-routing/plan.md` | proposed 2026-12-23; builds on worker patterns |
| MCP Apps | `docs/specs/mcp-apps/plan.md` | complete 2026-12-17 |
| MCP credits | `docs/specs/mcp-credits/plan.md` | complete 2026-12-09 |
| Ontology and registry derivation | `docs/specs/ontology-registry-derivation/plan.md` | active 2026-12-10 |
| Harness over MCP | `docs/specs/harness-mcp/plan.md` | done |
| Engine slimming | `docs/specs/engine-slimming/plan.md` | done |
| Modal deployment | `docs/specs/modal-deployment/plan.md` | done |
| Harness decisions | `docs/specs/harness-decisions/plan.md` | done |
| Public surface | `docs/specs/public-surface/plan.md` | done; PS-33 open (later) |
| Evals | `docs/specs/evals/plan.md` | done; EV-7 optional |
| LangGraph ingestion | `docs/specs/langgraph-ingestion/plan.md` | done |
| Ingestion hooks | `docs/specs/ingestion-hooks/plan.md` | done |
| Engine prep | `docs/specs/engine-prep/plan.md` | done |
| Engine platform | `docs/specs/engine-platform/SPEC.md`, `TASKS.md` | done |
