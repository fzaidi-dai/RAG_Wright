# tasks.md: RAG_Wright live ledger

The short, live view of the engine's work. Each workstream keeps its own plan and ledger under `docs/specs/<name>/`;
this file lists where the work is now and what is still open. The full task history from July to December 2026
(T1-T59, the CU, CLS, DEON, ING, PS, EV and other series) is archived at
`docs/archive/misc/tasks-ledger-2026-07-to-2026-12.md`, and the original phased plan at
`docs/archive/misc/plan-v0.1.md`.

## Now

- **Last release:** `rag-wright` 0.21.0 (2026-12-04, PR #30). Release only when asked (`docs/releasing.md`).
- **Last workstream:** engine slimming, `docs/specs/engine-slimming/plan.md`, COMPLETE 2026-12-06. Part A (the reference pack leaves the
  engine, ADR-0150) is done. Part B grounds every record against the code: every ADR (GR-1 to GR-6, with the code
  fixes GR-1a, GR-1b, GR-3a) `SPEC.md` (GR-7) and this file (GR-8) and the doc set (GR-9) and the user guides (GR-10) are done; GR-10a and the skills (GR-11) are done; next is GR-12. Findings are in
  `docs/specs/engine-slimming/grounding-ledger.md`.

## Open items

| Id | What | Owner | Where it is tracked |
|---|---|---|---|
| EV-7 | Human labels from a Langfuse annotation queue into a gold set, with an agreement report (optional) | engine | `docs/specs/evals/plan.md` |
| PS-30 | Parse in worker processes: a process pool for the PDF parse step only (later, optional) | engine | `docs/specs/public-surface/plan.md` |
| PS-33 | An `agent` capability kind for a harness compiled to a graph (its own workstream when agreed; ADR-0156) | engine | `docs/specs/public-surface/plan.md` |
| openai 3 | Support openai 3: port the loop-local async HTTP client to its httpx (bounded `<3` today, RX-3a) | engine | `docs/specs/engine-slimming/plan.md`, "Found along the way" |
| `ontology_registry_derivation` | Derive an ontology for a domain that has none ready-made, from its corpus, database schemas and more (roadmap; SPEC FR-C.8) | engine | `SPEC.md` section 16 |
| ADR-0015 Q2 | Re-check the RLM agent's assumption on deepagents 0.7.x (`skills/rlm/agent.py` says not re-checked) | engine | ADR-0112 |

## Closed when the history was archived

These rows were still marked `todo` in the old ledgers; none is open work for the engine.

| Id | Why it is closed |
|---|---|
| T30 (prefix and result caching) | Not built; it is open question 3 in `SPEC.md` |
| T31 (MCP skill surface) | Built differently: the generic capability-to-MCP adapter (ADR-0117) |
| T32 (end-to-end scenarios and per-source ablation) | Domain evaluation; it belongs to a product's evaluation set (ADR-0150) |
| T59 (reranker for the property tail) | The reranker is built (`BGEReranker`); the property tail was the contract pack's |
| EP-RT-4 (resumable ingestion) | Built by the LangGraph ingestion workstream (`aingest(checkpointer=, run_id=)`, ADR-0124) |
| EP-SEAM-1 to 3 | Product-side work, done in the products' repos |
| CIC-1b to 1e | Compliance classifiers; they moved with the reference pack (ADR-0150) |
