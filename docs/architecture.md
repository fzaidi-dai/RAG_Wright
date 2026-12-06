# Architecture

How the engine is structured: the layers, the engine/product boundary, the data flow, and the two seams. For the
mental model read [`concepts.md`](concepts.md) first; for the as-built store, tag-parse, model defaults and
registry (with diagrams) see [`ARCHITECTURE_OVERVIEW.md`](ARCHITECTURE_OVERVIEW.md); decisions are
indexed in [`docs/adr/README.md`](adr/README.md).

## The engine/product boundary (ADR-0052)

```
   ┌─────────────────────────────┐        ┌──────────────────────────────────────────┐
   │  Product (separate repo)     │        │  Engine (this repo, open-core)             │
   │  UI · orchestration ·        │ ─────▶ │  rag_wright.api  (the only public surface) │
   │  domain packs · seam         │ import │  capabilities + ARD runtime · subgraphs    │
   └─────────────────────────────┘  one   │  models seam · store seam · ontology · KG  │
                                     way   └──────────────────────────────────────────┘
```

The dependency is **strictly one way — Product → Engine, never Engine → Product** — so the engine stays
domain-retargetable. A product imports only `rag_wright.api`; it never reaches the store, embedder, or model
implementations. The engine ships no domain pack (ADR-0150): its worked example is the neutral quickstart
(`examples/quickstart.py`), and a domain pack lives in the product that owns it.

## Layers

Everything a product touches is re-exported from `rag_wright.api`; the packages below are the implementation.

| package | responsibility | domain-free? |
|---|---|---|
| `api/` | the stable, domain-agnostic public surface: config, workspace, invokers, KG accessors, ids, usage | **yes** (in the enforced source set) |
| `pack_sdk/` | the pack-author tier (PS-8b): re-exports of the engine building blocks a domain pack's code needs beyond `api` (identifiers, the model seam, the LangGraph scaffold, the store protocol, the generic capabilities a pack composes); a pack imports only `api` and `pack_sdk` | **yes** |
| `capabilities/` | the capability catalog + ARD runtime — `CapabilityManifest`, `registry`, `manifests`, the adapter-free `invoke` client; plus the generic primitives (graph query, retrieval core, embedding, disambiguation, entity resolution, the decision model) | **yes** |
| `ingestion/` | the generic ingestion mechanism (ADR-0124): `build_ingestion` (a LangGraph graph over the shared `IngestionStages`, resumable), the default layout segmenter and structural unit grouper, `table_rows`, `evaluate_ingestion` | **yes** |
| `subgraphs/` | the generic LangGraph scaffolding (`scaffold.py`), semantic chunking, graph extraction and observability; domain graphs live in their pack | **yes** |
| `models/` | the model-profile seam: `ModelRole`, `profiles`, `seam`, `tag_structured`, usage/tracing | **yes** |
| `store/` | the single ArcadeDB store behind the seam: `arcadedb` (only the engine types and generic reads/writes; a pack's own store methods live in the pack), `seam` (`KgNode`/`KgEdge`/`NOT_NULL`), `chunk_text` | **yes** |
| `ontology/` | the generic pack-schema reader (`pack_schema`) and the `EntityRegistry` derivation (`registry`) | **yes** |
| `spans/` | `page_map` (page/bbox positions of spans) | **yes** |
| `contracts/` | Pydantic contracts + the shared identifiers (`chunk_id`, `entity_id`) + the ingestion hook contracts | **yes** |
| `corpus/` | the generic document parser, embedded-file extraction, canonicalization and HTTP helpers | **yes** |
| `skills/` | authored `SKILL.md` content for the generic capabilities (a pack keeps its own) | **yes** |
| `util/` | shared capability-agnostic utilities | **yes** |

### The domain-free rule (enforced)

The engine is generic: none of its packages (`api`, `capabilities`, `contracts`, `corpus`, `evals`, `harness`,
`ingestion`, `models`, `ontology`, `pack_sdk`, `skills`, `spans`, `store`, `subgraphs`, `util`) carries a domain,
and it ships no domain pack (ADR-0150). A domain pack lives in the product that owns it and builds on the engine
only through its public tiers (`rag_wright.api` and `rag_wright.pack_sdk`); the dependency is one way, so the engine
cannot import it. Domain knowledge leaking in as text (prompts, skill files, docstrings) is caught by
`tests/arch/test_engine_domain_vocabulary.py`. A pack's domain graphs are the importers, not the imported, because
a domain pipeline is domain-shaped by construction. This is the primitives-vs-domain
distinction: generic primitives stay pure; domain graphs compose them. The third public tier, the agent harness
(`rag_wright.harness`, ADR-0139), has two `forbidden` import-linter contracts in `pyproject.toml`
(`[tool.importlinter]`), run as a pytest test (`tests/arch/test_import_contracts.py`): it reaches the engine only
through `rag_wright.api`, and nothing else in the engine imports it.

## Data flow

### Ingestion (document → KG)

```
parse → chunk → segment → ┬─ extract (typed facts, per unit)   ┐
                          ├─ index  (BGE-M3 dense + sparse)     ├─→ write → ArcadeDB (graph + hybrid index)
                          └─ graph  (entities, resolve → id)    ┘
```

Parse is tiered (text-layer-first, per-page VLM escalation). Chunking is a seam (deterministic single-call default).
Segmentation yields operative spans. Extraction produces typed facts carrying provenance + a `ConfidenceTag`;
expensive stages are content-hash gated so re-ingest is cheap. Entity extraction resolves to a canonical
`entity_id`. Everything lands in the one store, with one `Document` node per document (embedded files and PDF
attachments become child documents linked by `EmbeddedIn` / `AttachedTo`).

A new domain does not build this pipeline: it calls `build_ingestion(extractor, ...)` (in `rag_wright.ingestion`,
re-exported from `rag_wright.api`) with its hooks. The pipeline is a LangGraph graph (`IngestionPipeline.graph`: one
run graph sending each source to a per-document graph of the stages), so a product's ingestion capability is a real
`subgraph`, and a run given a checkpointer and a `run_id` resumes where it stopped. The engine owns parse, chunk, segment, index, group and write;
the domain supplies the extractor and overrides only the hooks it needs. The default segmenter follows the docling
layout and the default unit grouper is structural. A domain with its own document shape overrides more hooks: the
contract reference implementation, now a separate repository, drives the same shared `IngestionStages` with a legal
segmenter, a clause-function span tagger, a provision grouper with a decision-model boundary decider, and its own
clause extractor and writer. See [`concepts.md`](concepts.md#ingestion-the-engines-pipeline-the-domains-extractor-adr-0124).

### Query (question → cited answer)

```
question → embed (dense+sparse) → hybrid fuse → (+ property/metadata boost) → rerank → generate (cited)
                                   │
         graph traversal ─────────┘  (relational answers from entities/edges)
```

Retrieval fuses dense and sparse legs in the store, applies a soft property boost, reranks, and generates an answer
in which **every claim carries a citation** (or the capability abstains). Relational questions are answered from
graph structure. A domain's query capabilities are hardened subgraphs in its pack, built on these primitives, and
can also be exposed over MCP (Model Context Protocol).

## The two seams

- **Store seam** — one ArcadeDB database holds both the hybrid retrieval index and the knowledge graph; capabilities
  use it only through `kg_read`/`kg_write`/`kg_edges`/`entities_by_name` (nodes/edges are `KgNode`/`KgEdge`). LanceDB
  is not a default — it is an eval-gated fallback for the retrieval leg behind the query-skill seam.
- **Model-profile seam** — models are chosen by `ModelRole` and resolved by a profile keyed by model id; OpenRouter
  by default, self-hosted vLLM as a supported mode (`RAG_SERVING`). Structured output uses client-side tag-parse
  (ADR-0045); any provider flags live in the profile, never in a node.

See [`concepts.md`](concepts.md) for both seams in context, and [`configuration.md`](configuration.md) for the
knobs.

## Known limitations

- **One capability catalog per process.** The runtime catalog that `register_capability` fills is shared by every
  workspace in the process, and registering a slug replaces it for all of them, including the later steps of a run
  already in progress. Workspaces in one process can differ in store, corpus and configuration, but not in which
  implementation a slug resolves to. A product whose tenants need different implementations of the same slug runs
  them in separate processes. There is no plan to change this; raise it if a product needs it.
- **One handle per corpus, and per-process settings.** What applies per workspace, per call and per process, and
  how a configuration change for an open corpus takes effect, is in [`workspaces.md`](workspaces.md).

## Pointers

- [`ARCHITECTURE_OVERVIEW.md`](ARCHITECTURE_OVERVIEW.md) — the as-built store and hybrid index, tag-parse, model
  defaults and the capability registry (with diagrams).
- [`docs/specs/engine-platform/SPEC.md`](specs/engine-platform/SPEC.md) — the engine API + capability-runtime
  boundary spec (ADR-0117/0118).
- Key ADRs: 0052 (engine/product split), 0117/0118 (engine API + capability runtime), 0066 (ontology as truth),
  0057 (async engine), 0045 (tag-parse), 0124 (generic ingestion builder and hooks), 0150 (the reference pack leaves
  the engine).
