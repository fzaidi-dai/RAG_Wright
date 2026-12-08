# Concepts

The mental model behind RAG_Wright, in the order it helps to learn it. [`architecture.md`](architecture.md) shows how
the pieces fit; [`docs/adr/README.md`](adr/README.md) indexes the decisions.

## The engine in one paragraph

RAG_Wright turns an unstructured corpus into cited answers that abstain when the evidence is missing. It parses
documents, chunks and embeds them into a hybrid (dense plus sparse) index, extracts a knowledge graph (KG) with
resolved entities, and answers questions by retrieving, reranking and reasoning over that index and graph, always
with provenance and confidence. It is **domain-neutral**: what a document means (vocabulary, schema, constraints)
lives in an ontology pack, so one engine serves contracts, textiles or policies without a code change.

## Engine and product (ADR-0052, ADR-0150)

This repository is the **engine**. A **product** (a user-facing app, such as RuleWright for contracts and compliance
or TexWright for textiles) is a separate repository that depends on it, one way only: product to engine, never the
reverse. The product owns its UI, its orchestration and its domain packs; the engine ships no domain pack. Its
runnable worked example is the neutral [quickstart](quickstart.md): a small pack of quality reports
(`examples/quickstart_data/pack.ttl`) ingested by `examples/quickstart.py`.

A product imports only the three public tiers: `rag_wright.api` (its seam), `rag_wright.pack_sdk` (its pack's code)
and `rag_wright.harness` (its agent). The [API reference](api/README.md) is authoritative for all three.

## Workspace: how you talk to the engine

A product builds one **`EngineConfig`** (a `StoreConfig` for ArcadeDB, model aliases by role, the embedding profile,
the options catalog `EngineOptions`, and `pack`, the path to a domain `.ttl` or `None` for the neutral schema only)
and opens a workspace with **`open_workspace(config, corpus=...)`**. `corpus` is the backend database name. The
returned `WorkspaceHandle` is opaque: pass it to the invokers and the KG accessors. Settings are in
[configuration](configuration.md); running many tenants is [workspaces](workspaces.md).

## Capabilities and ARD: the unit of work

A **capability** is a named, discoverable unit of work, published through ARD (Agentic Resource Discovery). Each is
declared by a **`CapabilityManifest`** (`slug`, `kind`, `display_name`, `description`, `representative_queries`,
optional `impl_ref`, and more) and registered under a canonical slug. A developer uses six kinds:

| kind | what it is | how it runs |
|---|---|---|
| `subgraph` | a composite pipeline (an ingestion, retrieval or question-answering graph) | `ainvoke_subgraph(name, inputs, resources=ws)` |
| `model` | a model-backed decision (a classifier, a typed-decision model, an LLM step) | `invoke_model` / `ainvoke_model(name, inputs, resources=ws)` |
| `function` | a deterministic function other capabilities compose | imported directly |
| `agent_skill` | authored SKILL.md knowledge loaded into an agent | loaded, not called |
| `mcp_tool` | a capability exposed over MCP (Model Context Protocol) | served by an MCP server |
| `agent` | a product's agent: several model calls chained by the model, behind typed input and output contracts (`AgentBoundary`) | `ainvoke_agent(name, inputs, resources=ws)`; suspended and resumed with `run_id` and `answer` |

(The ARD format also defines a `dagster_asset` kind; the engine uses none.)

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

Parsing, embedding, search, reranking and graph reads are not capabilities: they are public functions a product
calls directly (ADR-0118).

Three things matter for a new domain:

- **Invocable by name, or composed by import.** A capability with an `impl_ref` ("module:attr", a
  `(resources, inputs) -> result` factory) is invoked by name with no engine edit; the invoker resolves it lazily.
  One without (most `function`s) is imported directly.
- **The catalog ships empty, and the product owns it.** Nothing registers capabilities on a product's behalf. At
  startup the product registers its pack (`load_pack("<module>")` imports the module and calls its `register()`) and
  the engine capabilities it uses (`engine_capabilities()` offers their definitions).
- **Only canonical slugs register.** A pack adds its own with `register_canonical_slugs(...)`.

Discovery is `capability_index()` (a flat `slug -> kind + description` listing) or `discover(task, resources=ws)`
(embedding-ranked selection, for an agent planning over the engine). Authoring one is
[authoring capabilities](domain-adaptation/authoring-capabilities.md).

### Two rules every capability follows

- **Neuro-symbolic.** The knowledge graph grounds, constrains and asserts facts, and supplies structured context; the
  model reasons over that structure, in a bounded call over a symbolic gate plus retrieved evidence, never the whole
  document in a prompt. Every claim carries a citation. Deterministic work stays deterministic and testable; a model
  is used only where it earns its place.
- **An MCP tool never takes a tenant from the model.** A tool never accepts a tenant, database or scope as an
  argument, because the model fills arguments and a tenant argument is a cross-tenant read one token away. The
  workspace is bound when the server is built (`build_capability_mcp(slug, resources=ws)`), or per call from the
  caller's access token (`scope_for=` and `resources_for=`, with `auth=`), and a guard test fails the build if any
  tool takes such an argument (ADR-0099). Tenancy itself is the product's policy.

## The two seams

Two external dependencies sit behind seams (detail in [architecture](architecture.md#the-two-seams)):

- **Store.** One ArcadeDB database holds both the hybrid index and the KG, so there is no cross-store join. Code
  reads and writes it through `kg_read` / `kg_write` / `kg_edges` / `entities_by_name` on the workspace handle
  (records are `KgNode` / `KgEdge`).
- **Model profile.** Models are chosen by role (`ModelRole`) and resolved to a concrete model by a profile keyed by
  model id. OpenRouter is the default; a self-hosted vLLM endpoint is supported. Structured-output settings and
  provider flags live in the profile, never in a node. A decision model (such as Jev) is reached through a
  `DecisionModelProfile`.

## Knowledge lives in the ontology (ADR-0066)

Domain knowledge is declarative and lives in a `.ttl` pack: closed value sets, the schema (classes, properties, KG
edge types), constraints (applicability, cardinality, authored as SHACL) and synonyms. Code holds mechanism only. A
new domain is a new pack, loaded with `EngineConfig(pack=...)`. Where a generated artifact needs something the
ontology cannot express (prompt wording), the overlay is generated from the ontology with CI enforcing zero drift,
never hand-edited into code. See [ontology authoring](domain-adaptation/ontology-authoring.md).

## Ingestion: the engine's pipeline, the domain's extractor (ADR-0124)

A new domain does not write an ingestion pipeline; it passes hooks to the engine's:

```python
pipeline = build_ingestion(extractor, segmenter=None, span_tagger=None, unit_grouper=None,
                           boundary_decider=None, unit_representative=None, writer=None, tuning=None,
                           document_hook=None, chunk_discoverer=None)
report = await pipeline.aingest(ws, sources, cache_dir="cache/")
```

- **The engine owns the mechanism:** parse (PDF, Office, spreadsheets including hidden sheets), chunk, segment each
  chunk into spans that tile it, index the spans, group spans into extraction **units**, run the extractor on each
  unit concurrently, write, and record one `Document` node per document. Embedded files and PDF attachments go
  through the same pipeline as child documents (`EmbeddedIn`, `AttachedTo`). Every hook's output is checked against
  its contract.
- **The domain supplies the `extractor`**: a `Unit` in, a `UnitExtraction` of `KgNode` / `KgEdge` records out, each
  fact carrying a `span_id` from that unit and a `confidence`. Every other hook is optional and has a neutral
  default.
- **It is a LangGraph graph** (`pipeline.graph(ws, cache_dir=...)`). A failing stage dead-letters its document, never
  the run; with `checkpointer=` and `run_id=`, `aingest` resumes an interrupted run.
- **Tuning.** Structural thresholds are in `IngestionTuning`; set them from `evaluate_ingestion(sources, cache_dir=...)`,
  which scores tiling, layout, table rows and coverage on your samples without a model call.

Hook signatures are in the [API reference](api/README.md); the walkthrough is
[KG construction](domain-adaptation/kg-construction.md).

## The knowledge graph

Ingestion produces an **entity KG** (who and what, and how they connect) and a **property graph** (the typed facts
read from each unit) in the one store. Two identifiers are load-bearing and fixed:

- **`chunk_id`** = source-document id + chunk index + content hash.
- **`entity_id`** = the canonical registry id.

They link chunks to graph nodes, so changing either scheme is an ask-first change. Every fact carries provenance
(source document and span) and a confidence tag (`EXTRACTED`, `INFERRED` or `AMBIGUOUS`); expensive stages are
content-hash gated, so a re-ingest is cheap. No claim without a citation.

## Next

- [Architecture](architecture.md): the layers, data flow and import boundary.
- [Building a new domain](domain-adaptation/): ontology, KG construction, entity resolution, capabilities, evals.
- [Quickstart](quickstart.md): open a workspace, ingest, ask a question.
