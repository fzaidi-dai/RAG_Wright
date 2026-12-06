# Spec: RAG_Wright, the engine

Version 0.2 (rewritten 2026-12-06 against the code, engine-slimming GR-7). This is the requirement set of the
RAG_Wright **engine**: what it holds, what it does and the identifiers it guarantees. Every requirement keeps its
original number (FR-S, FR-C, FR-I, FR-Q) and states what the engine does today, with a status:

- **Built**: the requirement holds as written.
- **Built differently**: the need is met, by a different design; the ADR says why.
- **Internal**: built, but not on a public tier.
- **Retired** or **superseded**: no longer a requirement; the ADR says what replaced it.

The decision history is `docs/adr/` (every ADR with its status in `docs/adr/README.md`). The architecture is
`docs/architecture.md`; the public surface is the generated `docs/api/`.

## 1. Objective

A domain-neutral retrieval engine: it turns a product's documents into a cited, searchable index and a knowledge
graph in one store, and answers questions over them with citations, abstaining when the evidence does not support an
answer. It is model-neutral: every model call goes through a profile (OpenRouter, a self-hosted vLLM server, or a
local model), never a hard-coded provider.

The engine is the open-core half of a product (ADR-0052). A **product** is a separate repository that depends on the
engine, one way only, and owns its domain: the ontology `.ttl`, the extractor, the registry of real entities, the
UI, the jobs and the evaluation set (ADR-0066, ADR-0067, ADR-0150, ADR-0152). The engine carries no domain; its
worked example is the neutral quickstart (`examples/quickstart.py`). RuleWright (contracts and compliance) and
TexWright (textiles) are products built on it. GraphWright, the orchestration compiler, is parked (ADR-0052): there
is no compiler step, and a product builds its own orchestration, usually on the engine's agent harness.

Success is correct, cited, abstention-willing answers with provenance and confidence on every fact, over a corpus
that updates incrementally and resumes after a failure.

## 2. Assumptions

1. The corpus is documents (PDF, Office files, spreadsheets, scans, markdown), not a live analytical database.
   Structured data stays in its own system and is referenced by the shared `entity_id` (FR-S.3).
2. Every model call goes through the model-profile seam (ADR-0100): a model id carries its backend and access, and a
   product picks its models by configuration. No model family is a default the engine assumes.
3. A product supplies its domain: the pack's `.ttl` declares its record and entity types (ADR-0066), its extractor
   produces records (ADR-0124), and its registry holds its real entities (ADR-0067). Where a product has no
   registry, resolution leaves names unlinked; it never invents an id (closed-world, ADR-0013).

## 3. Scope

**In scope:** the single ArcadeDB store (retrieval index plus knowledge graph); the identifiers and provenance; the
capabilities (parsing, chunking, embedding, hybrid search, reranking, graph extraction scaffolding, entity
disambiguation and resolution, generation, vision-to-text, RLM, the decision model); the generic ingestion builder
with domain hooks; the evaluation toolkit; the three public tiers (`rag_wright.api` for a product,
`rag_wright.pack_sdk` for a pack, `rag_wright.harness` for its agent, ADR-0128, ADR-0139); ARD registration of
capabilities (ADR-0003); and the skills shipped to product developers (ADR-0134).

**Out of scope:** a domain (any pack, its data, its evaluation set); a product's UI, jobs, tenancy and orchestration;
multi-vector (ColBERT) embeddings; a joint image-and-text embedder; a materialized canonical entity skeleton, until
cross-entity traversal needs one.

## 4. Tech stack

Python with uv, pytest and Pydantic. Parsing: Docling, with tiered OCR and vision-model escalation for degraded scans
(ADR-0062, ADR-0155). Store: ArcadeDB 26.11.1 (ADR-0007, ADR-0145), holding dense and sparse vector indexes with
server-side fusion and the knowledge graph in one database. Embeddings: BGE-M3 (dense plus sparse from one model).
Reranker: a BGE cross-encoder. Orchestration inside the engine: LangGraph (ingestion, ADR-0124) and Deep Agents (the
harness and the RLM agent). Structured output: client-side tag parsing (ADR-0045). Decision model: Jev, through the
Decisions API (ADR-0119, ADR-0147). Releases: release-please to PyPI (ADR-0123).

## 5. Shared store, identifiers and the capability catalog

### FR-S. Shared store and identifiers

- **FR-S.1 One store. Built.** One ArcadeDB database holds the retrieval index and the knowledge graph; a span and the
  records that cite it are written to the same database, so there is no cross-store join. `build_ingestion` indexes
  **spans** (each with its dense and sparse vectors and citation fields), not one record per chunk (ADR-0124).
- **FR-S.2 `chunk_id`. Built.** Source-document id, chunk index and a hash of the chunk's content
  (`contracts/identifiers.py`). Fixed: changing the scheme breaks the link between chunks and graph nodes, so it is an
  ask-first change.
- **FR-S.3 `entity_id`. Built differently.** The canonical id from the product's registry (`EntityRegistry`,
  closed-world), shared with any external system that names the same entity. The engine assumes no particular source
  (ADR-0067, ADR-0154).
- **FR-S.4 Provenance and confidence. Built.** Text carries its document and span; every graph fact carries
  `EXTRACTED`, `INFERRED` or `AMBIGUOUS` (`ConfidenceTag`) and the span it came from. No claim without a citation
  (FR-Q.6).
- **FR-S.5 Reached through governed interfaces. Built differently.** A product reaches the engine through the
  Python tiers; a workspace (`open_workspace`) binds the store, models and schema, so a caller never builds a store
  (ADR-0117). The `Store` protocol is the seam; ArcadeDB is its implementation. Any catalogued subgraph or model
  capability can be exposed as an MCP tool (`build_capability_mcp`), and no tool takes a tenant from the model
  (ADR-0099, guarded). The fallback retrieval store (LanceDB) and a Graphify store were never needed and are not built.

### FR-C. Capability catalog

A capability is a registered unit with a kind (ADR-0117). The engine's catalog (`capabilities/registry.py`) holds
eleven canonical slugs; seven have an ARD manifest and are published with `engine_capabilities()`. The runtime
catalog starts empty: a product registers what it uses (`register_capability`, `load_pack`, ADR-0118). Only subgraph
and model capabilities are invokable by name (ADR-0156). URNs embed the slug (`urn:air:dreamai.io:rag_wright:<slug>`).
Core functions that every product calls directly (parsing, embedding, search, reranking, graph reads) are public API
functions, not slugs (ADR-0118).

- **FR-C.1 Parsing. Built differently** (a core API function, not a slug). Docling parses PDF, Office files,
  spreadsheets and scans once, cached by content hash (`api.parse_document`, `aparse_document`). Hidden sheets,
  embedded files and PDF attachments are handled; degraded scan pages are escalated to a vision model, and pages
  still unreadable are reported (`DocumentReport.ocr_unreadable_pages`) with a product's own judge optional
  (`IngestionTuning.page_judge`, ADR-0155).
- **FR-C.2 Embedding. Built differently** (core, not a slug). BGE-M3 dense and sparse vectors from one model, loaded
  once per process under one lock (ADR-0144); `api.query_embedder`, `pack_sdk.workspace_embedder`.
- **FR-C.3 Hybrid search. Built differently** (core, not a slug). Store-side fusion of dense and sparse results with
  metadata filters and a dense floor; the public form searches spans (`api.span_search`, `aspan_search`).
- **FR-C.4 Reranking. Built differently** (core, not a slug). A BGE cross-encoder (`pack_sdk.BGEReranker`); the
  caller composes it with search.
- **FR-C.5 Graph query. Built differently** (core, not a slug). Traversal from an entity returns cited `chunk_id`s,
  `entity_id`s and confidence as evidence (`pack_sdk.graph_query`); a product reads the graph with `api.kg_read`,
  `kg_edges` and `entities_by_name`.
- **FR-C.6 Graph extraction (`graph_extraction`). Built differently.** A generic parallel LangGraph fan-out over the
  extractors a pack supplies (`build_graph_extraction`); the engine ships no extractor (ADR-0124, ADR-0150).
- **FR-C.7 Entity disambiguation and resolution (`entity_disambiguation`, `entity_resolution`). Built.**
  Disambiguation normalizes, rejects non-entities and clusters mentions into proposals; near-duplicates are flagged
  for a human, never merged (ADR-0004, ADR-0151). Keys fold accents and keep every script; a product adds its role
  words and company forms through `EntityRules`. Resolution links clusters and relationship endpoints to the
  registry, closed-world (ADR-0013). Full coreference waits behind a seam.
- **FR-C.8 Ontology and registry (`ontology_registry_derivation`). Built differently today; derivation planned.** A
  pack that has an ontology declares its types in its `.ttl` (`load_kg_schema`, `ensure_pack_schema`, ADR-0066) and
  builds its registry (ADR-0067). The slug is reserved for a planned capability on the engine's roadmap: deriving an
  ontology for a domain that cannot provide a ready-made one, from its corpus, its database schemas and other
  sources, with a model's help or otherwise. Until it is built the slug has no implementation and no manifest.
- **FR-C.9 Generation and vision-to-text (`generation`, `vision_to_text`). Built.** Two capabilities (ADR-0014). The
  answer generator writes grounded, cited answers that state their support, and "none" is an abstention
  (`api.agenerate_answer`, ADR-0137). Vision-to-text transcribes page images at ingestion.
- **FR-C.10 RLM (`rlm_method`, `rlm_chunking`, `rlm_synthesis`). Built.** The authored RLM method (an interpreter
  plus dynamic sub-agents, ADR-0015, ADR-0120) is registered as a shared skill that the chunking and synthesis
  capabilities require.
- **Added since v0.1:** `span_relevance_judgment` (a per-span relevance verdict, `api.ajudge_spans`, ADR-0088) and
  `jev_decision` (the decision model, ADR-0119).
- **Retired:** FR-K, the embedding-free OKF navigation path, and its slugs `okf_compile` and `okf_navigate`
  (ADR-0025 shelved it, ADR-0127 removed the code).

## 6. Ingestion requirements

`build_ingestion` (ADR-0124) is the one ingestion pipeline: parse, chunk, segment into spans, tag, group into units,
extract (the pack's hook), write records, index spans. It is a LangGraph graph; a product supplies the extractor and
only the hooks it needs.

- **FR-I.1 Chunking. Built differently.** Chunks are coherent and capped; boundaries come from the document's
  structure first, and a model is asked only for a section over the cap (ADR-0058). A split cuts between lines and
  repeats a table's header (ADR-0141). Chunking is content-hash cached. Summaries are optional; the generic pipeline
  writes none.
- **FR-I.2 A small model for the bulk. Built differently.** Only an over-cap section reaches a model, so there is no
  small-then-large rerun (ADR-0058).
- **FR-I.3 The index record. Built differently.** The pipeline indexes spans with dense and sparse vectors and their
  citation fields (pages, bounding boxes, document offsets), rather than per-chunk summary records.
- **FR-I.4 Graph writing. Built differently.** The pack's extractor yields records that cite spans; the record writer
  upserts nodes and keeps one edge per type and endpoints (ADR-0142). Disambiguation and resolution are available to
  a pack's hook; they are not fixed stages.
- **FR-I.5 Incremental, resumable, idempotent. Built.** Parsing and chunking are content-hash gated; writes are
  upserts; a failed document is dead-lettered and the rest land; an interrupted run resumes by `run_id` with a
  checkpointer. The job around a run (its record, status and cancel) is the product's (ADR-0152).
- **FR-I.6 Tiered models and backpressure. Partly built.** Models are chosen per role (`ModelRole`), and concurrency is
  bounded per stage (`IngestionTuning.document_concurrency`, `extract_concurrency`). A low-priority background mode
  is not built.

## 7. Query requirements

- **FR-Q.1 Hybrid search. Built differently.** As FR-C.3: spans, fused in the store, with filters and a dense floor.
- **FR-Q.2 Reranking. Built differently.** Available to compose (FR-C.4); not wired into `span_search`.
- **FR-Q.3 The graph answer is evidence. Built.** Cited ids and confidence, never treated as truth.
- **FR-Q.4 Fusion. Internal.** A capped union and dedup on `chunk_id` of retrieved and graph-cited chunks, with no
  score fusion (`capabilities/fusion.py`).
- **FR-Q.5 RLM synthesis. Internal.** Recursive synthesis over candidate chunks in an interpreter
  (`capabilities/rlm_synthesis.py`).
- **FR-Q.6 Cited, abstaining answers. Built.** No claim without a citation; the answer states its support, and
  abstains when the evidence does not support one (ADR-0137).

## 8. What the knowledge graph holds

The graph is the relationship layer over the corpus: the records a pack extracts, the entities they name, and the
relationships between them, each citing the span it came from. Heavy structured data stays in its own system,
referenced by `entity_id`. The record and entity types are the pack's, declared in its `.ttl` (ADR-0066).

## 9. Commands

| Task | Command |
|---|---|
| Install in a product | `uv add rag-wright` (optional NER: `uv add 'rag-wright[ner]'`, then `uv run python -m spacy download en_core_web_sm`) |
| Set up this repo | `uv sync` |
| Tests (hermetic) | `uv run pytest` |
| Live tests | `uv run pytest -m store` (also `model`, `parse`, `embed`, `rerank`, `ner`) |
| Lint | `uv run ruff check .` |
| The worked example | `uv run python examples/quickstart.py` (needs ArcadeDB and `.env`) |
| Regenerate the API reference | `bash scripts/build_api_docs.sh` |
| Regenerate the ADR index | `uv run python scripts/build_adr_index.py` |
| Refresh the framework graph | `UV_NO_SYNC=1 HF_HUB_OFFLINE=1 scripts/refresh_framework_graph.sh` |

## 10. Project structure

| Package under `src/rag_wright/` | Role |
|---|---|
| `api` | The product tier: workspaces, ingestion, KG calls, span search, answers, evals, model servers, the MCP adapter |
| `pack_sdk` | The pack-author tier: store access, extractors, the registry, the reranker, model builders |
| `harness` | The agent-harness tier |
| `capabilities` | Capability implementations and the catalog (registry, manifests, ARD, invokers) |
| `ingestion` | `build_ingestion` and its default hooks |
| `subgraphs` | The LangGraph scaffold, graph extraction, observability |
| `store` | The `Store` seam and its ArcadeDB implementation |
| `contracts` | Pydantic contracts: identifiers, chunks, spans, graph, provenance, extraction, ingestion, evals |
| `ontology` | The pack `.ttl` schema loader and the generic `EntityRegistry` |
| `models` | The model-profile seam, roles, tag-parsed structured output, decision-model profiles |
| `skills` | Authored skill runtimes: generation, RLM, span relevance, vision-to-text |
| `corpus` | Document parsing and canonicalization utilities |
| `evals` | The evaluation toolkit (gold sets, scorers, `arun_eval`) |
| `.agents/skills` | The skills shipped to product developers |

## 11. Code style

Plain phrasing, acronyms expanded on first use, no em dashes. Pydantic contracts at every boundary; deterministic
work written so its determinism is testable. The full working rules are in `CLAUDE.md`.

## 12. Testing and evaluation

Every capability is a tested unit with its own contract. Hermetic tests never reach the network (`tests/conftest.py`
fails any unmarked test that does); live tests are marked. Architecture guards keep the public tiers, the import
contracts, the domain vocabulary, the docs and the ADR index honest (`tests/arch/`).

Evaluation is a toolkit, not a corpus (ADR-0150): a product builds its gold set from its experts' files, scores each
capability by kind, and runs it with `arun_eval` (`docs/evals.md`). The engine's own corpus is the neutral
quickstart's; the contract and compliance gold sets live in the RuleWright reference implementation.

## 13. How work is planned

The original phases (a CUAD foundation, then baseline, graph, RLM and OKF phases) are complete or retired. Work now
runs as workstreams, each with its own plan and ledger under `docs/specs/<name>/`, and the resume point is the banner
in `CLAUDE.md`.

## 14. Boundaries

- **Always:** carry provenance and confidence on every fact; gate expensive ingestion stages by content hash; treat
  the graph's answer as evidence; route every model call through the profile seam; register each capability under its
  canonical slug; keep the engine free of any domain.
- **Ask first:** changing the `chunk_id` or `entity_id` scheme; changing this spec; adding a dependency; changing the
  data model or schema; switching models.
- **Never:** let a claim out without a citation; re-chunk an unchanged document; put heavy structured data in the
  graph; hard-code a provider or model flag in code; import a product from the engine.

## 15. Success criteria

Answers are correct, cited and abstain when unsupported, at the bar each product sets with its own evaluation set.
An unchanged corpus re-run does effectively no work, a changed document updates without a rebuild, and an
interrupted run resumes. Every answer is auditable to its spans, and graph facts carry their confidence. The engine
runs unchanged on any model backend a profile names.

## 16. Open questions

Resolved since v0.1: chunking internals (ADR-0058, ADR-0069, ADR-0141); ontology and registry (ADR-0066, ADR-0067);
disambiguation and resolution (ADR-0004, ADR-0013, ADR-0151); store specifics (ADR-0007, ADR-0145); the ingestion
build (ADR-0124, ADR-0152); serving (ADR-0100, ADR-0110, ADR-0130, ADR-0132). The FR-K questions are retired with
FR-K (ADR-0127). Still open:

1. Retrieval parameters beyond the defaults: top-k per stage and the rerank cutoff.
2. Whether a cheap path and an RLM path need routing thresholds, set from latency data.
3. Caching of prompts, interpreter state and sub-call results.
4. A low-priority background ingestion mode beside the bulk mode.
5. Whether to materialize a canonical entity skeleton.
6. Whether a domain LoRA is needed on top of the grounding.
7. How `ontology_registry_derivation` derives an ontology when a domain has none ready-made: from which sources (the
   corpus, database schemas, others), with which mix of a model and deterministic steps, and how a human reviews it.

## 17. Domain portability

A domain is a pack in its product's repo, built only on the public tiers (ADR-0150). Retargeting the engine to a new
domain is writing that pack, not editing the engine:

- **The ontology:** the pack's `.ttl` declares its record and entity types and their vocabularies (ADR-0066).
- **The extractor:** the one required hook of `build_ingestion`, plus any optional hooks (ADR-0124).
- **The registry:** the pack's `EntityRegistry` of real entities; resolution is closed-world against it (ADR-0067).
- **The entity rules:** role words, role phrases and company forms, through `EntityRules` (ADR-0151).
- **The evaluation set:** built from the product's experts' files with the evals toolkit.

The engine stays domain-blind: parsing, chunking, embedding, the store, search, generation, the harness and the
catalog carry no domain, and `tests/arch/test_engine_domain_vocabulary.py` ratchets domain words down. A swap that
forces a change in the engine is a defect in the engine.

The guide is `docs/domain-adaptation/`; the skills are `building-an-ingestion-capability` and
`specifying-a-product-on-the-engine`.

## 18. Glossary

- **Abstention.** Answering "the evidence does not support an answer" rather than inventing one.
- **ARD (Agentic Resource Discovery).** The open standard (`urn:air`) the engine registers its capabilities under,
  for discovery.
- **Capability.** A registered unit with a kind (subgraph, model, function, agent skill, MCP tool) and a canonical
  slug.
- **`chunk_id`.** Source-document id, chunk index and content hash; the link between a chunk and its graph nodes.
- **`entity_id`.** The canonical entity id from the product's registry.
- **Pack.** A product's domain: its `.ttl`, extractor, registry, rules and evaluation set.
- **RLM (Recursive Language Model).** Loading a working set into an interpreter, dispatching slices in code to
  sub-agents, and synthesizing the results.
- **Span.** The cited unit of text the index holds; records cite spans.
- **Workspace.** The handle (`WorkspaceHandle`) that binds one corpus's store, models and schema.
