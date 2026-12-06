# RAG_Wright engine — architecture overview (current state)

Date: 2026-09-05; updated 2026-10-07 (shared ingestion stages, ADR-0124; the neutral default schema; one product
LLM) and 2026-12-06 (the reference pack left the engine, ADR-0150).
A brief, grounded picture of the engine's own layers *right now*: the one store and its hybrid index, how tag-parse
works, the model defaults and the decision-model profile, and the capability registry with ARD (Agentic Resource
Discovery).

> This repo is the **engine** (open-core). A **product** is a separate repo that depends on it and calls the engine
> through `rag_wright.api` (and, optionally, its MCP (Model Context Protocol) capabilities) (ADR-0052). The engine
> ships no domain pack; a domain ingests through the generic `build_ingestion` builder (see `concepts.md`). The
> walkthrough of the contract/compliance ingestion and query pipelines moved with the contract reference
> implementation, now a separate repository.

---

## 1. System at a glance

```mermaid
flowchart LR
  ONT["Ontologies (.ttl)<br/>a domain pack's<br/><b>KNOWLEDGE</b>: vocab / schema / SHACL / synonyms"]
  DOC["Source documents"] --> ING["Ingestion pipeline"]
  ING --> KG[("ArcadeDB — ONE store<br/>hybrid retrieval index + knowledge graph")]
  QRY["Query capabilities"] --> KG
  KG --> QRY
  QRY --> MCP["rag_wright.api / MCP servers → product"]
  ONT -. governs .-> ING
  ONT -. governs .-> QRY
```

Two standing principles shape everything:
- **One store (FR-S.1):** ArcadeDB holds *both* the hybrid retrieval index and the graph — no cross-store join.
- **Ontology = source of truth for KNOWLEDGE; code = MECHANISM (ADR-0066).** Vocab, schema, SHACL constraints,
  and synonyms live in `.ttl`; Python holds only behavior (pipelines, gates, parsers) + the prompt overlay.

---

## 2. The knowledge graph & how it's searched

`store/arcadedb.py`. One ArcadeDB database holds:
- **Schema:** a new database gets only the neutral engine types (`Chunk`, `Entity`, `Span`, `Document`,
  `Relationship`, `Mentions`, `EmbeddedIn`, `AttachedTo`). A pack's own record types come from its `.ttl` and are
  created when the pack's schema is ensured. `ArcadeDBStore` itself names no domain type.
- **Hybrid index** on `Chunk` and `Span`: a **dense** `LSM_VECTOR` (HNSW) BGE-M3 vector (over the chunk summary for
  `Chunk`, the span text for `Span`) **and** a **sparse** `LSM_SPARSE_VECTOR` over the full text.

```mermaid
flowchart LR
  q["query text"] --> emb["BGE-M3 embed<br/>(dense + sparse)"]
  emb --> dv["dense LSM_VECTOR (HNSW)"]
  emb --> sv["sparse LSM_SPARSE_VECTOR"]
  dv --> fuse["vector.fuse"]
  sv --> fuse
  fuse --> pool["candidate pool (+ property/metadata boost)"]
  pool --> rr["rerank (BGE reranker)"]
  rr --> top["top-k, cited"]
```

Population, on the generic `ArcadeDBStore`: `write_graph` (entities + edges), `upsert_span`, and `kg_write` (typed
`KgNode`/`KgEdge` records, what `build_ingestion`'s default writer uses). Search: `hybrid_search` /
`span_hybrid_search` (dense+sparse fuse + boost + rerank), `spans_by_document` / `all_spans_by_document` for a
document's spans, and `graph_neighbors` / `_query` for structural traversal. No claim without a citation (FR-Q.6).

---

## 3. tag-parse (the LLM-agnostic structured-output mechanism, ADR-0045)

Used on **both sides**. Instead of server-side JSON/guided decoding (not portable, breaks on long prose with quotes
and brackets), the model answers in free text with light `<field>value</field>` tags that we parse **client-side**
into the Pydantic contract, with bounded re-ask.

```mermaid
flowchart LR
  sch["Pydantic contract"] --> instr["tag_instructions<br/>(guidance OUTSIDE the tags)"]
  txt["text / prompt"] --> llm["LLM (free text)"]
  instr --> llm
  llm --> parse["parse_tagged<br/>(scalars, enums, nested, list, degrade)"]
  parse --> obj["validated contract instance"]
```

- **Query side:** generation, query understanding, the semantic/reader judges (`models/tag_structured.py`).
- **Ingestion side (ADR-0080/0081):** the chunker's over-cap section refinement and a pack's own structured calls.

---

## 4. Model defaults

Routed through the **model-profile seam** (`models/profiles.py`, `models/seam.py`) — never a hardcoded provider
flag. `RAG_SERVING` selects backend (`openrouter` default / `vllm` self-hosted).

| role | model |
|---|---|
| every `ModelRole` (structured-reasoning and its secondary, general, summarization, function-classify, vision OCR) | **Qwen3.8-27B**, profile `qwen3.8-27b-modal-or` (OpenRouter today; it accepts images, so one served model covers OCR too) |
| typed decisions (`jev_decision`) | **Jev**, `DecisionModelProfile` `jev-1.14` (ADR-0147; `RAG_DECISION_MODEL` overrides) |

Override one role with `RAG_MODEL_<ROLE>`, every role with `RAG_MODEL_ALL`. See ADR-0100/0110 (product LLM routing
and serving) and ADR-0119 (decision model).

---

## 5. Registry & capabilities

Two registries:
- `capabilities/registry.py` — a built capability is registered under a canonical slug **and** emits an
  **ARD** manifest skeleton (`urn:air:…`) for global discoverability (ADR-0052; ARD is standing, GraphWright is
  parked). The canonical slugs are the engine's 11 (`ENGINE_CAPABILITY_SLUGS`) plus each loaded pack's own
  (added with `register_canonical_slugs`).
- `ontology/registry.py` — the domain-neutral `EntityRegistry` used by entity resolution. A pack injects its own
  registry; with an empty closed-world registry, entities stay unlinked unless matched.

**Engine capabilities and where they run:**

| FR-C capability | where |
|---|---|
| Parsing (tiered OCR) | ingestion `parse` |
| Chunking (single-call / RLM discoverer) | ingestion `chunk` |
| Embedding (BGE-M3, dense+sparse) | span indexing, query |
| Hybrid search (dense+sparse fuse) | `hybrid_search` / `span_hybrid_search` |
| Reranking (BGE reranker) | query rerank stage |
| Graph extraction | the extractor hook of `build_ingestion` (a pack's own extractor) |
| Entity resolution | `resolve` (canonical id from the configured registry) |
| Ontology-driven schema/vocab | the `.ttl` layer (all stages) |
| Reasoning & generation | answer generation and the query-side judges (the product LLM, Qwen3.8-27B) |
| Typed decisions (`jev_decision`) | decisions a pack or the harness asks for |
| RLM skill | RLM chunking/synthesis (SKILL.md content) |

---

## Pointers
ADRs `docs/adr/` (esp. 0045 tag-parse, 0052 engine/product, 0066 ontology-as-truth, 0119 the Jev decision model,
0124 the generic ingestion builder and hooks, 0150 the reference pack leaves the engine). Ledger: `tasks.md`.
