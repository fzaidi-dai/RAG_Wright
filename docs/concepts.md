# Concepts

The mental model behind RAG_Wright, in the order it helps to learn it. Everything here is live in the current
engine; see [`architecture.md`](architecture.md) for how the pieces fit and [`docs/adr/README.md`](adr/README.md)
for the decisions.

## The engine in one paragraph

RAG_Wright turns an unstructured corpus into cited, abstention-willing answers. It parses documents, chunks and
embeds them into a hybrid (dense + sparse) index, extracts a knowledge graph with resolved entities, and answers
questions by retrieving, reranking, and reasoning over that index and graph — always with provenance and
confidence. It is **domain-neutral**: what a document *means* (the vocabulary, the schema, the constraints) lives
in an ontology pack, so the same engine serves contracts, textiles, or policies without a code change.

## Engine vs product (ADR-0052)

This repository is the **engine**. A **product** (a user-facing app) is a separate repository that depends on it,
one way only: **Product → Engine, never the reverse**, enforced in CI by an import-linter rule. The engine stays
domain-retargetable; the product owns UI, orchestration, and domain packs. The engine ships no domain pack
(ADR-0150); its runnable worked example is the neutral [quickstart](quickstart.md) (`examples/quickstart.py`).

## Workspace — how you talk to the engine

A product configures the engine once and opens a workspace:

- **`EngineConfig`** — the whole view of the engine: a `StoreConfig` (how to reach ArcadeDB), model aliases by role,
  the embedding profile, the options catalog (`EngineOptions`: the generic ingest knobs in `IngestOptions`, plus
  each domain pack's own options under `EngineOptions.packs`, keyed by pack name), and `pack` (the path to a domain
  `.ttl`; `None` means no domain pack: only the neutral engine schema -- the vertex types `Chunk`, `Entity`, `Span`,
  `Document` and the edge types `Relationship`, `Mentions`, `EmbeddedIn`, `AttachedTo`).
- **`open_workspace(config, *, corpus, reset=False) -> WorkspaceHandle`** — resolves and caches a workspace and
  ensures the schema. `corpus` is the backend database name (tenancy is the product's concern). The returned
  `WorkspaceHandle` is opaque: the store and embedder are private; you pass the handle to the invokers and the KG
  accessors. The whole public surface is imported from **`rag_wright.api`**.

## Capabilities and ARD — the unit of work

A **capability** is a named, discoverable unit of work (ARD = Agentic Resource Discovery). Each is declared by a
**`CapabilityManifest`** (`slug`, `kind`, `display_name`, `description`, `representative_queries`, optional
`impl_ref`, …) and registered under a canonical slug. There are five kinds a developer uses:

| kind | what it is | how it runs |
|---|---|---|
| `subgraph` | a composite pipeline (e.g. an ingestion, retrieval, or QA graph) | `ainvoke_subgraph(name, inputs, resources=ws)` |
| `model` | a model-backed decision (a classifier, a typed-decision model, an LLM step) | `invoke_model` / `ainvoke_model(name, inputs, resources=ws)` |
| `function` | a deterministic function other capabilities compose | imported directly |
| `agent_skill` | authored SKILL.md knowledge loaded into an agent | loaded, not called |
| `mcp_tool` | a capability exposed over MCP | served by an MCP server |

(The ARD format also defines a `dagster_asset` kind, from the GraphWright era; the engine uses none.)

The engine's catalog holds eleven canonical slugs (`canonical_capability_slugs()`); seven carry a manifest and are
offered by `engine_capabilities()`:

| slug | kind | what it does | manifest |
|---|---|---|---|
| `generation` | agent_skill | the cited, abstaining answer generator (ADR-0137) | yes |
| `vision_to_text` | agent_skill | transcribes page images at ingestion | yes |
| `rlm_method` | agent_skill | the RLM method (interpreter plus sub-agents), required by the two below | yes |
| `rlm_chunking` | agent_skill | RLM chunking of a long section | yes |
| `rlm_synthesis` | agent_skill | recursive synthesis over candidate chunks | yes |
| `span_relevance_judgment` | agent_skill | a per-span relevance verdict (`ajudge_spans`) | yes |
| `jev_decision` | model | a typed decision from the decision model (ADR-0119) | yes |
| `graph_extraction` | subgraph | the fan-out over a pack's extractors (`build_graph_extraction`) | no: composed by import |
| `entity_disambiguation` | function | normalize, reject and cluster entity mentions (ADR-0151) | no: composed by import |
| `entity_resolution` | function | link clusters to the registry, closed-world | no: composed by import |
| `ontology_registry_derivation` | reserved | planned: derive an ontology for a domain that has none ready-made (SPEC FR-C.8) | no: not built yet |

Parsing, embedding, search, reranking and graph reads are not capabilities: they are public functions every product
calls directly (ADR-0118).

Three things matter for a new domain:

- **Invocable-by-name vs composed-by-import.** A capability with an `impl_ref` ("module:attr" pointing at a
  `(resources, inputs) -> result` factory) is invoked **by name** through the engine — zero engine edits. Capabilities
  without one (most `function`s) are composed by direct import.
- **The catalog ships empty, and the product owns it.** The runtime ARD catalog (`MANIFEST_SPECS`) is empty on
  install and import; nothing in the engine registers capabilities on a product's behalf. A product registers what it
  invokes, once, at startup in its seam: its own pack (`load_pack`), the engine's domain-neutral capabilities it uses
  (`engine_capabilities()` offers their definitions). The invoker
  resolves `impl_ref` lazily — there is no central adapter table.
- **Packs and canonical slugs.** A registration is accepted only for a canonical slug. The engine's own generic
  capabilities (generation, the RLM skills, vision-to-text, the `jev_decision` decision model, span relevance
  judgment) are listed by `engine_capabilities()`; a pack adds its own slugs with `register_canonical_slugs(...)`
  (the current set is `canonical_capability_slugs()`). A capability pack is a module that exposes `register()`, and
  `load_pack("<module>")` imports it and calls `register()` (a pack built on another registers that one first). All
  of these are imported from `rag_wright.api`.

Discovery is `capability_index()` (the flat `slug → kind + description` listing) or `discover(task, resources=ws)`
(embedding-ranked selection over the live catalog, for an agent planning over the engine). Authoring one is the
[`authoring-a-capability`](domain-adaptation/authoring-capabilities.md) workflow.

### Two rules every capability follows

- **Neuro-symbolic.** The knowledge graph grounds, constrains and asserts facts, and supplies structured context; the
  model reasons over that structure, in a bounded call over a symbolic gate plus retrieved evidence, never the whole
  document in a prompt. Every claim carries a citation. Deterministic work stays deterministic and testable; a model
  is used only where it earns its place.
- **An MCP tool never takes a tenant from the model.** A tool never accepts a tenant, database or scope as an
  argument, because the model fills arguments and a tenant argument is a cross-tenant read one token away. The
  workspace is bound when the server is built (`build_capability_mcp(slug, resources=ws)`), and a guard test fails
  the build if any tool takes such an argument (ADR-0099). Tenancy itself is the product's policy.

## The two seams

The engine isolates its two external dependencies behind seams, so neither leaks into capability code:

- **The store seam.** One store, **ArcadeDB**, holds *both* the hybrid retrieval index and the knowledge graph — no
  cross-store join to keep consistent. Capabilities read and write it through `kg_read` / `kg_write` / `kg_edges` /
  `entities_by_name` over the workspace handle (nodes/edges are `KgNode` / `KgEdge`), never by touching the store
  class.
- **The model-profile seam.** Models are selected by **role** (`ModelRole`: e.g. `STRUCTURED_REASONING` for
  extraction/grading, `GENERAL` for reasoning/generation/vision, `SUMMARIZATION` for chunking) and resolved to a
  concrete model by a **profile**, keyed by model id. OpenRouter is the default; a self-hosted open-model endpoint
  (vLLM) is a supported mode. Structured output and any provider flags live in the profile, never hardcoded in a
  node. A decision model (e.g. Jev) is reached through a `DecisionModelProfile`.

## Knowledge lives in the ontology (ADR-0066)

Domain **knowledge** is declarative and lives in a `.ttl` pack: closed value sets, the schema (classes, properties,
KG edge types), constraints (e.g. applicability, cardinality — authored as SHACL), and
mappings/synonyms. **Code holds mechanism only** (the pipeline, the router, the judge). A new customer domain is a
new pack, not an engine edit — load it with `EngineConfig(pack=…)`. When a generated artifact must carry concerns
the ontology can't express (e.g. prompt engineering), the source of truth stays the ontology and the overlay is
*generated* from it with CI-enforced zero drift — never hand-edited into code.

## Ingestion: the engine's pipeline, the domain's extractor (ADR-0124)

A new domain does not write an ingestion pipeline; it passes hooks to the engine's:

```python
pipeline = build_ingestion(extractor, segmenter=None, span_tagger=None, unit_grouper=None,
                           boundary_decider=None, unit_representative=None, writer=None, tuning=None,
                           document_hook=None, chunk_discoverer=None)
report = await pipeline.aingest(ws, sources, cache_dir="cache/")
```

- **It is a LangGraph graph.** `pipeline.graph(ws, cache_dir=...)` is the compiled run: each source goes through the
  per-document graph (parse, chunk, segment, index, extract, write, the document hook, the `Document` node, then its
  embedded files through the same graph), at most `document_concurrency` documents at a time; a stage that fails
  dead-letters its document, never the run. `aingest` runs it, and with `checkpointer=` and `run_id=` an interrupted
  run resumes from each document's last finished stage.

- **The engine owns the mechanism:** parse (PDF, Office, spreadsheets incl. hidden sheets), chunk, segment each chunk
  into spans that tile it, index the spans (dense + sparse), group spans into extraction **units**, run the
  extractor on each unit concurrently, write, and record one `Document` node per document. Embedded files and PDF
  attachments are ingested through the same pipeline as child documents, linked with `EmbeddedIn` (child to parent)
  and `AttachedTo` (child to the table-row span it belongs to). Every hook's output is checked against its contract.
- **The domain supplies the `extractor`** (a `Unit` in, a `UnitExtraction` of typed `KgNode`/`KgEdge` records out;
  each fact node or edge carries a `span_id` from that unit and a `confidence`, while a node without a `span_id` is
  shared vocabulary such as a value or taxonomy node). Every other hook is optional: the default segmenter follows the
  docling layout, the default unit grouper is structural (headings start units, record tables become one unit per
  row), and the default writer uses `kg_write`. `document_hook(ws, source_document, chunks)` runs once per document
  after its records are written (for example, a domain's entity graph).
- **Inputs and tuning.** `sources` are paths or `IngestSource` objects (a per-document `doc_id`, `table_mode` of
  `auto`/`record`/`block`, `include_hidden_sheets`, and your own `metadata`, stored on the document's `Document`
  node). Every structural threshold is in `IngestionTuning`; set it from
  `evaluate_ingestion(sources, cache_dir=...)`, which scores tiling, layout respect, table-row integrity and coverage
  on your own samples without any model call, and (given your span tagger and a small gold set of unit labels) how
  well units are labelled. `table_rows(source_document)` reads a parsed table's rows from the
  cell grid, whole even when the chunker split the table.

The contract reference implementation, now a separate repository, drives these same stages with legal hooks. Hook signatures are in the
[API reference](api/README.md) ("Hook protocols"); the decision record is
[ADR-0124](adr/0124-generic-ingestion-builder-and-hooks.md); the new-domain walkthrough is
[KG construction](domain-adaptation/kg-construction.md).

## The knowledge graph

Ingestion produces two graphs in the one store: an **entity KG** (who/what and how they connect) and a **property
graph** (the typed facts read from each unit). Two identifiers are load-bearing and fixed:

- **`chunk_id`** = source-document id + chunk index + content hash.
- **`entity_id`** = the canonical registry id.

They link chunks to graph nodes, so changing either scheme is an ask-first change. Every fact carries
**provenance** (source document + chunk/span) and a **confidence** tag (`EXTRACTED`, `INFERRED`, or `AMBIGUOUS`);
expensive ingestion stages are content-hash gated so re-ingest is cheap. The rule downstream is absolute: **no
claim without a citation.**

## The worked example

The engine ships no domain pack (ADR-0150). Its own neutral worked example is the quickstart: a small `.ttl` pack of
quality reports (`examples/quickstart_data/pack.ttl`, one `ReportSection` record type) ingested with
`build_ingestion` by `examples/quickstart.py`. The contract/compliance pack that used to ship here is now the contract
reference implementation, a separate repository.

## Next

- [Architecture](architecture.md) — the layers and data flow, and the domain-free import boundary.
- [Building a new domain](domain-adaptation/) — ontology, KG construction, entity resolution, capabilities, evals.
- [Quickstart](quickstart.md) — open a workspace, ingest, and ask a question.
