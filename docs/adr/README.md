# Architecture Decision Records — index

ADRs are a cross-referenced decision log: a record is never renumbered, and its status line says what replaced or
amended it. Every ADR, with its status, is in the generated table under [All ADRs](#all-adrs) at the end (0120 is the
former duplicate `0015`, renumbered 2026-10-05). The sections before it group them so a newcomer isn't drowned; the
engine-slimming grounding pass (GR-1 to GR-6, `docs/specs/engine-slimming/grounding-ledger.md`) is rewriting them.

**Read first (the pivot):** [ADR-0052](0052-engine-product-split-graphwright-parked.md) — the engine/product split (open-core);
GraphWright parked. It supersedes the earlier two-repo "capability half + Orchestration Spec + GraphWright compiler"
framing that still appears in older ADRs and the root `SPEC.md`/`plan.md`.

## Start here — the current architecture spine

| ADR | What it establishes |
|---|---|
| 0052 | Engine/Product split (open-core); GraphWright parked — **the pivot** |
| 0117 | The engine API layer + capability runtime (engine-as-platform boundary) |
| 0118 | Engine core API vs ARD; the adapter-free `impl_ref` ARD invoker |
| 0066 | The ontology `.ttl` is the single runtime source of truth for domain knowledge (DRAFT) |
| 0067 | Domain-pack retargeting — decouple KG schema + ER from contracts/CUAD/EDGAR (DRAFT) |
| 0007 | The ArcadeDB store seam and hybrid schema (one store) |
| 0033 | One unified contract KG; the three legs are scoped queries over it |
| 0057 | Async engine architecture (true wall-clock cancellation) |
| 0045 | Structured output via client-side XML-tag parsing, app-wide and LLM-agnostic |
| 0103 | A Clause is a PROVISION (numbered section), not a span |
| 0114–0116, 0119 | Classifier-first extraction (SetFit ensemble) + Jev typed-decision model |
| 0030, 0039, 0110 | Model-training standard; self-hosted Modal/A100 substrate; the Qwen serving config |

## Park / supersession map

- GraphWright compiler + the RLM-as-interpreter / dynamic-sub-agent runtime + the OKF experiment → **parked by
  ADR-0052**; ARD registration reframed by **ADR-0117 / ADR-0118**.
- ADR-0052 decision 4 (the reference domain pack stays in the engine) and ADR-0124's ING-8c addendum → superseded
  by **ADR-0150** (the reference pack leaves the engine)
- ADR-0006 → superseded by **ADR-0045** · ADR-0032 → superseded by **ADR-0045**
- ADR-0036 → retired by **ADR-0091** (lookup restored by ADR-0093)
- ADR-0040 → revised by **ADR-0082** (symbolic gate made function-independent)
- ADR-0048 → shelved behind a flag by **ADR-0114**
- ADR-0056 → superseded by **ADR-0057** · ADR-0087 → superseded by **ADR-0088** · ADR-0108 → superseded by **ADR-0110**
- ADR-0012 point 4 (the `en_core_web_sm` wheel-URL pin) → superseded by **ADR-0121** (spaCy is an optional extra;
  the model is a runtime download). The rest of ADR-0012 stands.
- Retirements that are themselves *current* decisions: 0043 retires `cross_corpus_retrieval`; 0047 retires the
  precomputed function gate; 0091 retires the `PartyTo` edge.

## Parked — GraphWright / RLM-interpreter / OKF era (superseded framing; kept for history)

| ADR | Title | Note |
|---|---|---|
| 0003 | ARD registration — schema mirroring and capability kinds | ARD retained; framing reframed by 0117/0118 |
| 0015 | RLM is interpreter + dynamic sub-agents; `grantedSubagents` populated | interpreter runtime parked |
| 0120 | RLM sub-agent identity + dynamic-dispatch trigger | formerly a duplicate 0015; renumbered |
| 0017 | Dynamic-dispatch trigger as a typed `skill_runtime` flag | parked |
| 0018 | The RLM method is the orchestrator's system prompt | parked |
| 0020 | Serialize interpreter sessions per process (KI-1) | no interpreter runtime now |
| 0021 | `capabilityInterface` governed typed I/O on ARD manifests | GraphWright vendor ext → 0117/0118 |
| 0022 | FR-K embedding-free OKF navigation (experimental) | shelved by 0025, retired by 0046 |
| 0023 | Cheap model role for OKF signpost enrichment | OKF retired (0046) |
| 0024 | OKF reader parallelism in a Python PTC tool | OKF retired (0046) |
| 0009 | RLM semantic chunking is a retained, configurable capability | RLM decision, parked for now |
| 0014 | Split FR-C.9 into `generation` and `vision_to_text` | GraphWright discovery-era, parked for now |
| 0016 | RLM is defined by required capabilities, enforced as tests | RLM decision, parked for now |
| 0019 | Recursion in chunking / synthesis | RLM decision, parked for now |

> **Parked, not deleted:** the RLM/generation/vision capability code (authored skill content +
> `rlm_chunking` / `rlm_synthesis` / `generation` / `vision_to_text`) may still exist in the tree, but these RLM/
> GraphWright-era decisions (0009/0014/0016/0019 and the interpreter-runtime + OKF set above) are **parked for
> now** and are not treated as part of the current supported surface. Revive or update them if a future need
> arises.

## Superseded / revised / shelved by a later ADR (kept for history)

| ADR | Title | Replaced by |
|---|---|---|
| 0006 | Empirical model profiles for structured output under reasoning | 0045 |
| 0032 | NL→type via two-step reason→emit on Gemma | 0045 |
| 0036 | The `PARTY_TO` edge | 0091 (lookup → 0093) |
| 0040 | Neuro-symbolic SHACL validation + narrowed semantic judge | revised by 0082 |
| 0048 | INGEST-LLM-CLASSIFIER (LLM clause classification pass) | shelved by 0114 |
| 0056 | Bound the structured-call retry to one layer | 0057 |
| 0087 | Carry the fused retrieval score on RankedSpan | 0088 |
| 0108 | Qwen3.8-27B single-A100 serving profile (interim) | 0110 |

## Current — everything else (by number)

0001 Stack and core library choices ·
0002 Validation corpus — CUAD + SEC EDGAR ·
0004 Entity disambiguation and canonicalization ·
0005 The relational + multi-hop golden set ·
0008 Unified framework index — LLM-extracted docs alongside Python AST ·
0010 transformers pinned below 5 for the FlagEmbedding reranker ·
0011 CUAD is an extraction benchmark, not a retrieval one — ACORD supplies queries ·
0012 EntityMention carries confidence; no proximity edges ·
0013 Entity resolution matching strategy — exact normalized, closed-world ·
0025 Retrieval pivot — function-classify → property-graph → rerank ·
0026 Demand-driven property schema + extended function taxonomy ·
0027 Route DeepSeek V4 Pro by OpenRouter throughput ·
0028 Deterministic property-grounding judge + Flash→Pro cascade ·
0029 The (b) retrieval pipeline is domain-portable ·
0030 Model-training standard — Modal, checkpointed, best-model, versioned ·
0031 Single-call boundary discovery for structured-contract chunking ·
0033 One unified contract KG; three legs scoped over it ·
0034 Granite 4.1-8b uses `json_schema` structured output ·
0035 Re-back `graph_extraction` with the GP-1B docling-graph extractor ·
0037 The clause template is authoritative hand-maintained code ·
0038 The full 506-contract CUAD KG on a GCP GPU VM + GCS backup ·
0039 Self-hosted open-model stack on Modal/A100 is the product substrate ·
0041 Capability-kind rubric and agent-skill runtime tiers ·
0042 Persist the clause-level span_id; backfill by content-hash join ·
0043 Retire `cross_corpus_retrieval`; standardize on Leg B ·
0044 The IS_EXCEPTION_TO derived relationship (DRAFT) ·
0045 Structured output via client-side XML-tag parsing ·
0046 ACORD folded into the one production KG; OKF span retired ·
0047 Retire the precomputed clause-function pre-filter ·
0049 The generic-customer lens for ingestion/KG moves ·
0050 Async, LangGraph-based ingestion (submit + status) ·
0051 Schema bootstrap + feedback-driven ontology evolution (DRAFT) ·
0052 Engine / Product split (open-core); GraphWright parked ·
0053 Answer-generation output hygiene ·
0054 Remove the KG function label from generator evidence ·
0055 Confidence delivered out-of-band as a hedging directive ·
0057 Async engine architecture ·
0058 Structure-first chunking ·
0059 Retrieval recall decoupled from classification; no silent loss ·
0060 Scope a compliance check to named policy sources ·
0061 Check a subject DOCUMENT per section ·
0062 Tiered OCR — fast engine, scan gate, VLM escalation ·
0063 Per-sentence compliance subject facts ·
0064 Typed properties travel out-of-band on EvidenceItem ·
0065 Deontic type + actor as primary applicability gates ·
0066 The ontology `.ttl` is the single runtime source of truth (DRAFT) ·
0067 Domain-pack retargeting (DRAFT) ·
0068 The compliance actor gate is recall-first ·
0069 The chunker consumes the reading-order body (tables/figures retrievable) ·
0070 Text-layer-first parsing — born-digital is authoritative ·
0071 De-fragmentation — reconstruct paragraphs ·
0072 Clause-extraction guard — skip furniture ·
0073 Lower the born-digital text-layer threshold ·
0074 Retry a docling ExtractionFailed (transient) ·
0075 Per-page VLM escalation ·
0076 The shared BGE model is serialized across threads ·
0077 Function classification runs concurrently across chunks ·
0078 A dedicated executor for network-bound extraction ·
0079 Product default granite-4.1-8b → 4.2-8b + OpenRouter routing ·
0080 Nested-schema tag parsing + re-ask-then-omit degrade ·
0081 Function-independent thematic-group clause extraction ·
0082 The symbolic clause-validation gate becomes function-INDEPENDENT ·
0083 Extraction offload carries trace context across the executor hop ·
0084 Gleaning configurable; off on the query leg ·
0085 Query constraint extraction via client-side tag-parse ·
0086 Recover OpenRouter's real cost from the streaming path ·
0088 A per-span relevance VERDICT on the corpus retrieval path ·
0089 The forced-structured path emits a Langfuse generation ·
0090 Extract AFFILIATE_OF during ingestion ·
0091 Retire the `PartyTo` edge and `party_clause_linking` ·
0092 `write_graph` idempotent; endpoint filters use `outV()`/`inV()` ·
0093 `entities_by_name` — a name→entity lookup on the Store seam ·
0094 A workspace `documents` scope on retrieval and traversal ·
0095 Carry parse-time page provenance through to the span ·
0096 Keyword-fallback normalization for value-bearing list dimensions ·
0097 The ingest extraction models are caller-configurable ·
0098 The `documents` scope is per-invoke on typed-property retrieval ·
0099 An MCP tool never takes a model-supplied tenant ·
0100 A model string carries its own access — profile-based routing ·
0101 Untagged spans reach clause extraction; aspect gate removed ·
0102 Open descriptive list-dims retain verbatim ·
0103 A Clause is a PROVISION, not a span ·
0104 Dense floor-protection in Leg B ·
0105 In-band model usage accounting ·
0106 Judge-only document signals stay off the citation ·
0107 Page provenance on a Requirement ·
0109 Cutting Qwen3.8-27B cold start toward sub-60s ·
0110 FP8 KV cache — Qwen3.8-27B 16K at ≥20× concurrency on one A100 ·
0111 Pin Qwen3.8-27b to DeepInfra's bf16 endpoint (superseded by 0125) ·
0112 Relax the `deepagents` pin to a `>=0.7.15` floor ·
0113 Real span durations, TTFT, retrieval spans, provider generation ids ·
0114 Trained SetFit ensemble is the default clause-function classifier ·
0115 Classifier-only Step-3a property extraction ·
0116 Soft function-scoping for the classifier lane ·
0117 The engine API layer + capability runtime ·
0118 Engine core API vs ARD — adapter-free `impl_ref` client ·
0119 Jev typed-decision model for compliance closed-set decisions ·
0121 spaCy is an optional extra; its model is a runtime download (supersedes ADR-0012 point 4) ·
0122 Provision-boundary detection is deterministic-first with a decision-model (Jev) fallback for the residue ·
0123 Batched engine releases via release-please; products consume releases via Dependabot ·
0124 A generic ingestion builder with domain hooks; the legal pipeline becomes the reference instantiation ·
0125 Qwen3.8-27b on OpenRouter is unpinned (no provider routing; supersedes 0111) ·
0126 Which span represents a unit is a domain hook; the reference pack votes over operative spans ·
0127 Retire the OKF code ·
0128 Two public tiers: `rag_wright.api` for products, `rag_wright.pack_sdk` for packs ·
0129 The shipped Laya temperatures stay as fitted; scikit-learn floor at 1.9.1 ·
0130 A product deploys the self-hosted model server from the engine and uses it like any model ·
0131 No default server key anywhere; a model's concurrency ceiling travels with its id ·
0132 The model server cold-starts from a Modal GPU memory snapshot, behind a public-route gate ·
0133 The model-call deadline follows the configured timeout; a thinking model's structured output is capped by its profile ·
0134 Skills for product developers are linked into each product repo, never installed globally ·
0135 The model seam gives each event loop its own async HTTP client ·
0136 A spreadsheet table cut at its blank rows is glued back together after the parse ·
0137 A generated answer states the evidence's support every time, and "none" is an abstention ·
0138 PDF parses run one at a time, and the engine reaches pdfium through one locked door ·
0139 The agent harness substrate is engine scope ·
0140 One model family on Metal, under one process lock ·
0141 The cap's hard split cuts between lines and repeats a table's header ·
0142 The default record writer keeps one edge per type and endpoints ·
0143 A float is written and compared as a double ·
0144 One loaded BGE model per process, with its one lock ·
0145 ArcadeDB 26.11.1, with a start-up warm and a one-time rebuild of the vector indexes ·
0146 The harness routes with a decision model, with the LLM below a threshold ·
0147 The default decision model is Perplexity's decider while Jev is unavailable ·
0148 Large results are passed by reference, held in the LangGraph store ·
0149 Deploying on Modal is a shipped skill with three recipes, not a capability kind

## All ADRs

Generated from each ADR's status line; do not edit by hand.

<!-- adr-index:start (generated by scripts/build_adr_index.py) -->
| ADR | Title | Status | Date |
|---|---|---|---|
| [0001](0001-stack-and-library-choices.md) | Stack and core library choices | accepted, amended by ADR-0008, amended by ADR-0121 | 2026-07-04 |
| 0002 | Validation corpus — CUAD plus SEC EDGAR | moved to the RuleWright reference implementation (ADR-0150) | 2026-07-04 |
| [0003](0003-ard-registration-and-capability-kinds.md) | ARD registration — schema mirroring and capability kinds | accepted, amended by ADR-0014, amended by ADR-0041, amended by ADR-0118 | 2026-07-05 |
| [0004](0004-entity-disambiguation.md) | Entity disambiguation and canonicalization | accepted, amended by ADR-0067, amended by ADR-0151 | 2026-07-07 |
| 0005 | The relational + multi-hop golden set | moved to the RuleWright reference implementation (ADR-0150) | 2026-07-07 |
| [0006](0006-model-profile.md) | Empirical model profiles for structured output under reasoning | accepted, amended by ADR-0027, amended by ADR-0032, amended by ADR-0045, amended by ADR-0100 | 2026-07-07 |
| [0007](0007-arcadedb-store-schema.md) | The ArcadeDB store seam and hybrid schema | accepted, amended by ADR-0025, amended by ADR-0124, amended by ADR-0145 | 2026-07-07 |
| [0008](0008-unified-framework-index-docs-grounding.md) | Unified framework index — LLM-extracted docs alongside Python AST | accepted | 2026-07-07 |
| [0009](0009-rlm-chunking-retained-as-configurable-capability.md) | RLM semantic chunking is a retained, configurable capability — GATE-2 measures it, it does not delete it | accepted, amended by ADR-0058 | 2026-07-11 |
| [0010](0010-transformers-pinned-below-5-for-flagembedding-reranker.md) | transformers pinned below 5 for the FlagEmbedding reranker | superseded, superseded by ADR-0114 | 2026-07-11 |
| 0011 | CUAD is an extraction benchmark, not a retrieval one — ACORD supplies retrieval queries; LLM-generated queries are rejected as circular | moved to the RuleWright reference implementation (ADR-0150) | 2026-07-12 |
| [0012](0012-entity-mention-confidence-no-proximity-edges.md) | EntityMention carries confidence; the spaCy path emits mentions, never proximity edges | accepted, amended by ADR-0035, amended by ADR-0121 | 2026-07-13 |
| [0013](0013-entity-resolution-matching-strategy.md) | Entity resolution matching strategy — exact normalized, closed-world | accepted, amended by ADR-0067 | 2026-07-13 |
| [0014](0014-split-generation-and-vision-to-text.md) | Split FR-C.9 into `generation` and `vision_to_text` (discovery dilution) | accepted | 2026-07-14 |
| [0015](0015-rlm-dynamic-subagents-and-granted-subagents.md) | RLM is interpreter + dynamic sub-agents; `grantedSubagents` is populated (self-dispatching) | accepted, amended by ADR-0112 | 2026-07-15 |
| [0016](0016-rlm-defined-by-required-capabilities-enforced-as-tests.md) | RLM is defined by required capabilities, enforced as tests | accepted | 2026-07-15 |
| [0017](0017-dynamic-dispatch-trigger-as-typed-flag.md) | The dynamic-dispatch trigger is a typed `skill_runtime` flag, not a magic word in text | accepted | 2026-07-15 |
| [0018](0018-rlm-method-is-the-orchestrator-system-prompt.md) | The RLM method is the orchestrator's system prompt, not a lazy skill source | accepted | 2026-07-15 |
| [0019](0019-recursion-is-optional-for-chunking-required-for-synthesis.md) | Recursion is available-when-warranted for chunking, intrinsic to synthesis | accepted | 2026-07-15 |
| [0020](0020-serialize-interpreter-sessions-per-process-ki1.md) | Interpreter sessions must not coexist in one process (KI-1); serialize the interpreter step across concurrent document graphs | accepted | 2026-07-16 |
| [0021](0021-capability-interface-governed-typed-io.md) | Emit a governed typed I/O interface (`capabilityInterface`) on authored ARD manifests | accepted, amended by ADR-0118 | 2026-07-20 |
| [0022](0022-fr-k-embedding-free-okf-navigation-experimental.md) | FR-K, an embedding-free OKF knowledge-navigation retrieval path (experimental, gated) | superseded, superseded by ADR-0025 | 2026-07-22 |
| [0023](0023-cheap-model-for-okf-enrichment.md) | A cheap model role for OKF signpost enrichment (Gemma-4-26b-a4b), this task only | retired | 2026-07-22 |
| [0024](0024-reader-parallelism-lives-in-python-not-the-interpreter.md) | OKF reader parallelism lives in a Python PTC tool, not sub-agent dispatch | retired | 2026-07-22 |
| [0025](0025-retrieval-pivot-function-classify-property-graph-rerank.md) | ACORD recall is expert-graded and method-invariant — pivot to function-classify → property-graph → rerank | accepted, amended by ADR-0047, amended by ADR-0103 | 2026-07-23 |
| 0026 | Demand-driven property schema + extended function taxonomy (T57) | moved to the RuleWright reference implementation (ADR-0150) | 2026-07-23 |
| [0027](0027-openrouter-provider-routing-by-throughput.md) | Route DeepSeek V4 Pro by OpenRouter throughput (provider flag in the profile) | accepted | 2026-07-24 |
| 0028 | Deterministic property-grounding judge + Flash→Pro extraction cascade | moved to the RuleWright reference implementation (ADR-0150) | 2026-07-24 |
| 0029 | The (b) retrieval pipeline is domain-portable; coupling is isolated to trained artifacts + two schemas | moved to the RuleWright reference implementation (ADR-0150) | 2026-07-26 |
| [0030](0030-model-training-standard-modal-reusable-checkpointed.md) | Model-training standard — Modal, reusable registered training assets, mandatory checkpointing / best-model / versioning | accepted | 2026-07-26 |
| [0031](0031-single-call-chunking-for-structured-contracts.md) | Single-call boundary discovery (+ deterministic repair) for structured-contract chunking | accepted, amended by ADR-0058 | 2026-07-26 |
| [0032](0032-nl-to-type-two-step-reason-emit-on-gemma.md) | NL->type via two-step reason->emit on the GENERAL model (Gemma) | accepted, amended by ADR-0045, amended by ADR-0100 | 2026-07-26 |
| [0033](0033-unified-contract-kg-three-legs-one-graph.md) | One unified contract KG; the three legs are scoped queries over it | accepted, amended by ADR-0046, amended by ADR-0067 | 2026-07-28 |
| [0034](0034-granite-json-schema-structured-output-profile.md) | Granite 4.1-8b uses `json_schema` structured output (model-profile seam) | superseded, superseded by ADR-0045, superseded by ADR-0079 | 2026-07-29 |
| [0035](0035-graph-extraction-rebacked-with-gp1b-retire-hybrid.md) | Re-back `graph_extraction` with the GP-1B docling-graph extractor; retire the T23-27 hybrid | accepted, amended by ADR-0118, amended by ADR-0124, amended by ADR-0150 | 2026-07-31 |
| 0036 | The `Party <-> Contract` unifying link (`PARTY_TO` edge) | moved to the RuleWright reference implementation (ADR-0150) | 2026-07-31 |
| [0037](0037-clause-template-is-authoritative-code-not-generated.md) | The clause template is authoritative hand-maintained code, not a regenerated artifact | superseded, superseded by ADR-0066 | 2026-07-31 |
| [0038](0038-full-cuad-kg-on-gcp-gpu-vm-and-gcs-backup.md) | The full 506-contract CUAD KG is built on a GCP GPU VM and backed up to GCS | accepted, amended by ADR-0039 | 2026-08-03 |
| [0039](0039-self-hosted-open-model-stack-on-modal-a100.md) | Self-hosted open-model stack on Modal/A100 is the product substrate (no foundation-model-API dependency) | accepted, amended by ADR-0079, amended by ADR-0100, amended by ADR-0110, amended by ADR-0125, amended by ADR-0149 | 2026-08-03 |
| 0040 | Neuro-symbolic extraction fidelity — ontology-driven SHACL validation + a narrowed semantic-judge | moved to the RuleWright reference implementation (ADR-0150) | 2026-08-03 |
| [0041](0041-capability-kind-rubric-and-agent-skill-runtime-tiers.md) | Capability-kind rubric and agent-skill runtime tiers (SKILL-SPLIT) | accepted | 2026-08-05 |
| 0042 | Persist the clause-level span_id, and backfill it by content-hash join | moved to the RuleWright reference implementation (ADR-0150) | 2026-08-07 |
| 0043 | Retire cross_corpus_retrieval; standardize on typed_property_retrieval (Leg B) | moved to the RuleWright reference implementation (ADR-0150) | 2026-08-07 |
| 0044 | The IS_EXCEPTION_TO derived relationship (cap ↔ uncapped carve-out) | moved to the RuleWright reference implementation (ADR-0150) | 2026-08-07 |
| [0045](0045-client-side-tag-parse-structured-output.md) | Structured output via client-side XML-tag parsing, app-wide and LLM-agnostic | accepted, amended by ADR-0080, amended by ADR-0081 | 2026-08-08 |
| 0046 | ACORD folded into the one production KG (ADR-0033 realized); the OKF span field retired | moved to the RuleWright reference implementation (ADR-0150) | 2026-08-09 |
| 0047 | Retire the precomputed clause-function pre-filter (Option B); it is not load-bearing for recall | moved to the RuleWright reference implementation (ADR-0150) | 2026-08-09 |
| 0048 | INGEST-LLM-CLASSIFIER — LLM clause classification (multi-label + confidence) as a non-destructive, upsert-style reclassify pass | moved to the RuleWright reference implementation (ADR-0150) | 2026-08-09 |
| [0049](0049-generic-customer-lens-for-ingestion.md) | The generic-customer lens — evaluate every ingestion/KG move by what a new customer inherits | accepted, amended by ADR-0052, amended by ADR-0150 | 2026-08-10 |
| [0050](0050-async-langgraph-ingestion.md) | Async, LangGraph-based ingestion (job submit + status, not a blocking run) | accepted, amended by ADR-0124, amended by ADR-0152 | 2026-08-10 |
| [0051](0051-schema-bootstrap-and-feedback-driven-ontology-evolution.md) | Schema bootstrap + feedback-driven ontology evolution (the living ontology) | proposed | 2026-08-12 |
| [0052](0052-engine-product-split-graphwright-parked.md) | Engine / Product split (open-core); GraphWright parked | accepted, amended by ADR-0139, amended by ADR-0150 | 2026-08-12 |
| [0053](0053-answer-prose-output-hygiene.md) | Answer-generation output hygiene — internal annotations never leak into user-facing prose | accepted, amended by ADR-0055, amended by ADR-0064, amended by ADR-0137 | 2026-08-18 |
| 0054 | Remove the KG function label (`[auto-tag: TYPE]`) from generator evidence | moved to the RuleWright reference implementation (ADR-0150) | 2026-08-18 |
| [0055](0055-confidence-out-of-band.md) | Confidence delivered out-of-band as a hedging directive, not an inline evidence marker | accepted | 2026-08-18 |
| [0056](0056-bound-structured-retry-wall-clock.md) | Bound the structured-call retry to one layer (no stacked retry budgets) | accepted, amended by ADR-0057 | 2026-08-18 |
| [0057](0057-async-engine-architecture.md) | Async engine architecture (true wall-clock cancellation, no sync pipeline) | accepted, amended by ADR-0133, amended by ADR-0135, amended by ADR-0150, amended by ADR-0153 | 2026-08-18 |
| [0058](0058-structure-first-chunking.md) | Structure-first chunking (deterministic default, tag-parse model fallback, dynamic-agent seam) | accepted, amended by ADR-0059 | 2026-08-19 |
| [0059](0059-recall-decoupled-from-classification-and-visible-partial-loss.md) | Retrieval recall is decoupled from classification; structure survives ingest; a partial loss is never silent | accepted, amended by ADR-0124, amended by ADR-0150 | 2026-08-19 |
| 0060 | Scope a compliance check to named policy sources (a database-side `sources` filter) | moved to the RuleWright reference implementation (ADR-0150) | 2026-08-20 |
| 0061 | Check a subject DOCUMENT for compliance, segmented per section | moved to the RuleWright reference implementation (ADR-0150) | 2026-08-20 |
| [0062](0062-tiered-ocr-scan-quality-vlm-escalation.md) | Tiered OCR — fast engine, scan-quality gate, VLM escalation, PARTIAL fallback | accepted, amended by ADR-0070, amended by ADR-0075, amended by ADR-0124, amended by ADR-0155 | 2026-08-20 |
| 0063 | Per-sentence compliance subject facts (the `facts_fn` seam; sentence segmentation as the default) | moved to the RuleWright reference implementation (ADR-0150) | 2026-08-30 |
| [0064](0064-typed-properties-out-of-band-on-evidence.md) | Typed properties travel out-of-band on EvidenceItem (not in the evidence text) | accepted, amended by ADR-0150 | 2026-08-30 |
| 0065 | Deontic type + actor as the primary applicability gates (query-side compliance), FTC tables demoted to curated overrides | moved to the RuleWright reference implementation (ADR-0150) | 2026-08-31 |
| [0066](0066-ontology-ttl-single-source-of-truth.md) | The ontology `.ttl` is the single runtime source of truth for domain knowledge | accepted, amended by ADR-0067, amended by ADR-0124, amended by ADR-0150 | 2026-08-31 |
| [0067](0067-domain-pack-retargeting.md) | Domain-pack retargeting — decouple the KG schema + entity resolution from contracts/CUAD/EDGAR | accepted, amended by ADR-0124, amended by ADR-0150, amended by ADR-0154 | 2026-09-01 |
| 0068 | The compliance actor gate is recall-first — compatible unless the ontology declares roles disjoint; skipped pairs are reported | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-01 |
| [0069](0069-reading-order-chunking-tables-figures-retrievable.md) | The chunker consumes the reading-order body (text + tables + figures), so tabular/figure content is retrievable — not only `document.texts` | accepted, amended by ADR-0124, amended by ADR-0141 | 2026-09-03 |
| [0070](0070-text-layer-first-parsing-no-false-vlm-escalation.md) | Text-layer-first parsing — a born-digital page is authoritative and is never OCR-escalated | accepted, amended by ADR-0073, amended by ADR-0075 | 2026-09-04 |
| [0071](0071-defragmentation-reconstruct-paragraphs-from-line-items.md) | De-fragmentation — reconstruct paragraphs from docling's per-line items | accepted, amended by ADR-0124 | 2026-09-04 |
| 0072 | Clause-extraction guard — skip furniture, don't retry a deterministic failure | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-04 |
| [0073](0073-born-digital-threshold-sparse-pages-no-vlm-escalation.md) | Lower the born-digital text-layer threshold so a sparse real page is not VLM-escalated | accepted | 2026-09-04 |
| 0074 | Retry a docling ExtractionFailed — it captures transient errors, not only deterministic ones | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-04 |
| [0075](0075-per-page-vlm-escalation.md) | Per-page VLM escalation — VLM only the degraded pages, not the whole document | accepted, amended by ADR-0155 | 2026-09-04 |
| [0076](0076-thread-safe-shared-embedder-reranker.md) | The shared BGE model (embedder + reranker) is serialized across threads | accepted, amended by ADR-0140, amended by ADR-0144 | 2026-09-04 |
| 0077 | Function classification runs concurrently across chunks, bounded by one shared semaphore | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-04 |
| [0078](0078-dedicated-extraction-executor.md) | A dedicated, env-sized executor for network-bound extraction (not the CPU-derived default) | retired | 2026-09-04 |
| [0079](0079-product-default-granite-4.2-openrouter-routing.md) | Product default moves granite-4.1-8b → granite-4.2-8b, with reasoning-off + OpenRouter provider routing | superseded, superseded by ADR-0100 | 2026-09-04 |
| [0080](0080-nested-tag-parse-and-degrade.md) | Nested-schema client-side tag parsing + re-ask-then-omit-to-default degrade | accepted | 2026-09-05 |
| 0081 | Function-independent thematic-group clause extraction (tag-parse), behind a seam flag | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-05 |
| 0082 | The symbolic clause-validation gate becomes function-INDEPENDENT (revises ADR-0040) | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-05 |
| [0083](0083-executor-hop-trace-context-capture.md) | extraction offload carries the trace context across the executor hop | retired | 2026-09-08 |
| 0084 | gleaning is configurable; off on the query leg | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-08 |
| [0085](0085-query-constraint-extraction-tagparse.md) | query constraint extraction moves to client-side tag-parse | accepted, amended by ADR-0150 | 2026-09-08 |
| [0086](0086-streaming-cost-capture.md) | recover OpenRouter's real cost from the streaming path | accepted | 2026-09-08 |
| [0087](0087-retrieval-relevance-score-on-rankedspan.md) | carry the fused retrieval score on RankedSpan (a relevance floor signal) | superseded, superseded by ADR-0088 | 2026-09-09 |
| [0088](0088-per-span-relevance-verdict.md) | a per-span relevance VERDICT on the corpus retrieval path (not a score) | accepted, amended by ADR-0150 | 2026-09-09 |
| [0089](0089-structured-output-generation-tracing.md) | the forced-structured path emits a Langfuse generation (with real cost) | accepted, amended by ADR-0105 | 2026-09-09 |
| 0090 | extract AFFILIATE_OF (corporate affiliation) during ingestion | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-09 |
| 0091 | retire the `PartyTo` (Entity → Contract) edge and its `party_clause_linking` capability | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-09 |
| [0092](0092-idempotent-write-graph.md) | `write_graph` is idempotent on its own (create-if-absent), and endpoint filters use `outV()`/`inV()` | accepted | 2026-09-09 |
| [0093](0093-entities-by-name-seam.md) | `entities_by_name` — a name→entity lookup on the Store seam (restores what `all_entities` removal broke) | accepted, amended by ADR-0151 | 2026-09-09 |
| [0094](0094-workspace-document-scope.md) | a workspace `documents` scope on corpus retrieval and graph traversal (store-side) | accepted, amended by ADR-0098 | 2026-09-10 |
| [0095](0095-span-page-provenance.md) | carry parse-time page provenance through to the span (CU-B5) | accepted, amended by ADR-0124 | 2026-09-10 |
| 0096 | keyword-fallback normalization for value-bearing list dimensions (carve_out et al.) | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-10 |
| 0097 | the ingest extraction models are caller-configurable (extract_model / list_model / samples) | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-10 |
| 0098 | the `documents` workspace scope is per-invoke on typed-property retrieval (not build-time) | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-10 |
| [0099](0099-mcp-tools-never-take-a-model-supplied-tenant.md) | an MCP tool never takes a model-supplied tenant; the store is caller-bound per session | accepted, amended by ADR-0117 | 2026-09-11 |
| [0100](0100-profile-based-model-routing.md) | a model string carries its own access — profile-based per-model routing | accepted, amended by ADR-0125 | 2026-09-11 |
| 0101 | untagged spans reach clause extraction; the aspect gate is removed | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-12 |
| 0102 | open descriptive list-dims retain verbatim; damage synonyms via the ontology | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-12 |
| 0103 | a Clause is a PROVISION (numbered section), not a span | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-12 |
| 0104 | dense floor-protection in Leg B (a strong dense match always survives RRF) | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-12 |
| [0105](0105-in-band-model-usage-accounting.md) | in-band model usage accounting (usage returned with the answer, no Langfuse round-trip) | accepted, amended by ADR-0150 | 2026-09-13 |
| 0106 | judge-only document signals stay off the citation; verbatim vs assembled is flagged | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-14 |
| 0107 | page provenance on a Requirement (the policy side of a finding can point into its document) | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-14 |
| [0108](0108-qwen3-27b-single-a100-serving-profile.md) | Qwen3.8-27B serves on a single A100-80GB; max_model_len is the concurrency lever | superseded, superseded by ADR-0110 | 2026-09-16 |
| [0109](0109-vllm-cold-start-reduction.md) | cutting Qwen3.8-27B cold start toward sub-60s — the reframe, and why the Modal GPU snapshot path is newly viable | accepted, amended by ADR-0132 | 2026-09-16 |
| [0110](0110-fp8-kv-cache-16k-single-a100.md) | FP8 KV cache lets Qwen3.8-27B serve 16K context at ≥20× concurrency on one A100-80GB | accepted | 2026-09-18 |
| [0111](0111-pin-qwen3-27b-deepinfra-bf16.md) | pin Qwen3.8-27b to DeepInfra's bf16 endpoint on OpenRouter (engine-wide) | superseded, superseded by ADR-0125 | 2026-09-20 |
| [0112](0112-relax-deepagents-pin-to-floor.md) | relax the `deepagents` pin from `==0.6.12` to a `>=0.7.15` floor | accepted | 2026-09-20 |
| [0113](0113-llm-span-instrumentation-for-latency-attribution.md) | real span durations, TTFT, retrieval spans, and provider generation ids (issue 0048, part 1) | accepted | 2026-09-20 |
| 0114 | Trained SetFit ensemble is the default clause-function classifier (LLM shelved behind a flag) | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-29 |
| 0115 | Classifier-only Step-3a property extraction (21-dim best-of-both fleet + one residual numeric LLM call) | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-30 |
| 0116 | Soft function-scoping for the classifier lane (the "classifiers can't abstain" fix) | moved to the RuleWright reference implementation (ADR-0150) | 2026-09-30 |
| [0117](0117-engine-api-layer-and-capability-runtime.md) | The engine API layer + capability runtime (the engine-as-platform boundary) | accepted, amended by ADR-0118, amended by ADR-0150, amended by ADR-0156 | 2026-10-02 |
| [0118](0118-engine-core-api-vs-ard-adapter-free-impl-ref-client.md) | Engine core API vs ARD — generic primitives are core, the invoker is an adapter-free `impl_ref` ARD client | accepted | 2026-10-03 |
| [0119](0119-jev-typed-decision-model-for-compliance-closed-set-fields.md) | Jev typed-decision model for the compliance closed-set decisions | accepted, amended by ADR-0147, amended by ADR-0150 | 2026-10-05 |
| [0120](0120-rlm-sub-agent-identity-dynamic-dispatch-trigger.md) | RLM sub-agent identity, and the dynamic-dispatch trigger under hydrated instructions | accepted | 2026-07-15 |
| [0121](0121-spacy-optional-extra-model-runtime-download.md) | spaCy is an optional extra; its model is a runtime download (supersedes ADR-0012's wheel-URL pin) | accepted | 2026-10-05 |
| 0122 | Provision-boundary detection is deterministic-first with a decision-model fallback for the residue | moved to the RuleWright reference implementation (ADR-0150) | 2026-10-06 |
| [0123](0123-batched-releases-release-please-and-consumer-dependabot.md) | Batched engine releases via release-please; products consume releases via Dependabot | accepted | 2026-10-07 |
| [0124](0124-generic-ingestion-builder-and-hooks.md) | A generic ingestion builder with domain hooks; the legal pipeline becomes the reference instantiation | accepted, amended by ADR-0126, amended by ADR-0136, amended by ADR-0141, amended by ADR-0142, amended by ADR-0150, amended by ADR-0155 | 2026-10-07 |
| [0125](0125-qwen-openrouter-unpinned.md) | Qwen3.8-27b on OpenRouter is unpinned (no provider routing) | accepted, amended by ADR-0150 | 2026-10-09 |
| [0126](0126-unit-representative-hook-and-the-reference-vote.md) | Which span represents a unit is a domain hook; the reference pack votes over operative spans | accepted | 2026-10-09 |
| [0127](0127-retire-the-okf-code.md) | Retire the OKF code | accepted | 2026-10-09 |
| [0128](0128-two-public-tiers-api-and-pack-sdk.md) | Two public tiers: `rag_wright.api` for products, `rag_wright.pack_sdk` for packs | accepted | 2026-10-09 |
| [0129](0129-laya-temperatures-and-the-sklearn-floor.md) | The shipped Laya temperatures stay as fitted; scikit-learn floor at 1.9.1 | accepted | 2026-10-10 |
| [0130](0130-deploy-the-self-hosted-model-server-from-the-engine.md) | A product deploys the self-hosted model server from the engine and uses it like any model | accepted | 2026-10-10 |
| [0131](0131-model-server-hardening-after-rulewright-review.md) | No default server key anywhere; a model's concurrency ceiling travels with its id | accepted | 2026-10-11 |
| [0132](0132-model-server-cold-start-from-a-gpu-snapshot.md) | The model server cold-starts from a Modal GPU memory snapshot, behind a public-route gate | accepted | 2026-10-11 |
| [0133](0133-model-call-deadline-follows-the-timeout-and-a-thinking-cap.md) | The model-call deadline follows the configured timeout, and a thinking model's structured output is capped by its profile | accepted | 2026-10-11 |
| [0134](0134-skills-for-product-developers-are-linked-per-project-never-globally.md) | Skills for product developers are linked into each product repo, never installed globally | accepted | 2026-10-12 |
| [0135](0135-the-seam-gives-each-event-loop-its-own-async-http-client.md) | The model seam gives each event loop its own async HTTP client | accepted | 2026-10-12 |
| [0136](0136-spreadsheet-tables-are-glued-back-across-blank-rows.md) | A spreadsheet table cut at its blank rows is glued back together after the parse | accepted | 2026-10-12 |
| [0137](0137-generated-answers-state-their-support-and-none-is-an-abstention.md) | A generated answer states the evidence's support every time, and "none" is an abstention | accepted | 2026-10-12 |
| [0138](0138-the-engine-reaches-pdfium-through-one-locked-door.md) | PDF parses run one at a time, and the engine reaches pdfium through one locked door | accepted | 2026-10-12 |
| [0139](0139-the-agent-harness-substrate-is-engine-scope.md) | The agent harness substrate is engine scope | accepted | 2026-10-12 |
| [0140](0140-one-model-family-on-metal.md) | One model family on Metal, under one process lock | accepted | 2026-10-29 |
| [0141](0141-the-hard-split-cuts-between-lines-and-repeats-a-tables-header.md) | The cap's hard split cuts between lines and repeats a table's header | accepted | 2026-11-05 |
| [0142](0142-the-default-writer-keeps-one-edge-per-type-and-endpoints.md) | The default record writer keeps one edge per type and endpoints | accepted | 2026-11-07 |
| [0143](0143-a-float-is-written-and-compared-as-a-double.md) | A float is written and compared as a double | accepted | 2026-11-11 |
| [0144](0144-one-loaded-bge-model-per-process.md) | One loaded BGE model per process, with its one lock | accepted | 2026-11-11 |
| [0145](0145-arcadedb-26-11-1-and-vector-index-upkeep.md) | ArcadeDB 26.11.1, with a start-up warm and a one-time rebuild of the vector indexes | accepted | 2026-11-12 |
| [0146](0146-the-harness-routes-with-a-decision-model.md) | The harness routes with a decision model, with the LLM below a threshold | accepted | 2026-11-13 |
| [0147](0147-the-default-decision-model-while-jev-is-unavailable.md) | The default decision model is Perplexity's decider while Jev is unavailable | accepted | 2026-11-26 |
| [0148](0148-large-results-passed-by-reference.md) | Large results are passed by reference, held in the LangGraph store | accepted | 2026-12-02 |
| [0149](0149-deploying-on-modal-is-a-skill-not-a-capability.md) | Deploying on Modal is a shipped skill with three recipes, not a capability kind | accepted | 2026-12-05 |
| [0150](0150-the-reference-pack-leaves-the-engine.md) | The contract and compliance reference pack leaves the engine | accepted | 2026-12-06 |
| [0151](0151-entity-disambiguation-rules-as-built.md) | Entity disambiguation keeps the rules it was built with | accepted | 2026-12-06 |
| [0152](0152-ingestion-jobs-are-a-products.md) | An ingestion job's record, status tools and cancel belong to the product | accepted | 2026-12-06 |
| [0153](0153-sync-conveniences-over-the-async-core.md) | A few synchronous conveniences stay over the async core | accepted | 2026-12-06 |
| [0154](0154-registry-ticker-is-a-generic-identifier.md) | The entity registry's `ticker` is a generic optional identifier | accepted | 2026-12-06 |
| [0155](0155-ocr-verdicts-reach-the-report.md) | Unreadable OCR pages reach the ingest report, and only OCR'd pages are judged | accepted | 2026-12-06 |
| [0156](0156-invokers-as-built.md) | The capability invokers are the ones built; the others wait for a first use | accepted | 2026-12-06 |
<!-- adr-index:end -->
