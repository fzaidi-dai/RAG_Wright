# tasks.md: RAG_Wright live ledger

The short, live view of the engine's work. Each workstream keeps its own plan and ledger under `docs/specs/<name>/`;
this file lists where the work is now and what is still open. The full task history from July to December 2026
(T1-T59, the CU, CLS, DEON, ING, PS, EV and other series) is archived at
`docs/archive/misc/tasks-ledger-2026-07-to-2026-12.md`, and the original phased plan at
`docs/archive/misc/plan-v0.1.md`.

## Now

- **Last release:** `rag-wright` 0.22.0 (2026-12-07, PR #31). Release only when asked (`docs/releasing.md`).
- **Last workstream:** harness over MCP, `docs/specs/harness-mcp/plan.md`, COMPLETE 2026-12-07 (ADR-0159): one door
  with the entry tier by configuration, the agent served over MCP (questions inline or returned; long runs as
  progress, MCP tasks or background runs with liveness on Valkey) the product's operations as typed MCP tools,
  and OAuth 2.1 by configuration for Claude and ChatGPT (MCP-5).
- **Active workstream:** agent capabilities (PS-33), `docs/specs/agent-capabilities/plan.md`, approved 2026-12-07.
  **CM-1** done 2026-12-07 (ADR-0160: the chat-manager made chat-only). AG-C1 (code-acting in QuickJS), AG-C2 (sandbox
  profiles, the Modal backend) and AG-C3 (the Python tool bridge) done; next AG-C4 and AG-C5 (ADR-0161), then AG-1 to AG-5.
- **Before it:** engine slimming, `docs/specs/engine-slimming/plan.md`, COMPLETE 2026-12-06 (findings in its
  `grounding-ledger.md`).

## Open items

| Id | What | Owner | Where it is tracked |
|---|---|---|---|
| EV-7 | Human labels from a Langfuse annotation queue into a gold set, with an agreement report (optional) | engine | `docs/specs/evals/plan.md` |
| PS-33 | An `agent` capability kind for a harness compiled to a graph (ADR-0156); in progress as the agent-capabilities workstream | engine | `docs/specs/agent-capabilities/plan.md` |
| openai 3 | Support openai 3: port the loop-local async HTTP client to its httpx (bounded `<3` today, RX-3a) | engine | `docs/specs/engine-slimming/plan.md`, "Found along the way" |
| `ontology_registry_derivation` | Derive an ontology for a domain that has none ready-made, from its corpus, database schemas and more (roadmap; SPEC FR-C.8) | engine | `SPEC.md` section 16 |
| ADR-0015 Q2 | Re-check the RLM agent's assumption on deepagents 0.7.x (`skills/rlm/agent.py` says not re-checked) | engine | ADR-0112 |

## Closed when the history was archived

These rows were still marked `todo` in the old ledgers; none is open work for the engine.

| Id | Why it is closed |
|---|---|
| PS-30 (parse in worker processes) | Done 2026-12-06: `IngestionTuning.parse_processes` (ADR-0158) |
| T30 (prefix and result caching) | Not built; it is open question 3 in `SPEC.md` |
| T31 (MCP skill surface) | Built differently: the generic capability-to-MCP adapter (ADR-0117) |
| T32 (end-to-end scenarios and per-source ablation) | Domain evaluation; it belongs to a product's evaluation set (ADR-0150) |
| T59 (reranker for the property tail) | The reranker is built (`BGEReranker`); the property tail was the contract pack's |
| EP-RT-4 (resumable ingestion) | Built by the LangGraph ingestion workstream (`aingest(checkpointer=, run_id=)`, ADR-0124) |
| EP-SEAM-1 to 3 | Product-side work, done in the products' repos |
| CIC-1b to 1e | Compliance classifiers; they moved with the reference pack (ADR-0150) |
