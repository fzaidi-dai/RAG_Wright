# Engine gaps surfaced by the domain-adaptation docs

Writing the engine docs + the domain-adaptation guide (engine-prep WS2/WS4) surfaced places where the engine's
surface still assumed the contract/compliance domain (whose reference implementation has since left the engine for a
separate repository, ADR-0150), or where a seam a new domain needs is not yet exposed. These are **engine
follow-ups**, not blockers (a new domain works today via the documented paths), but they are the real "does a new customer benefit?" items. The genuine engine ones are cross-posted into
`docs/specs/engine-platform/TASKS.md`.

## Open (engine follow-ups)

### G1: No public seam for a domain's entity resolver / registry (mostly closed)
- **Closed part:** `build_ingestion(..., document_hook=)` is a public per-document seam (the hook
  `(ws, source_document, chunks)` runs once per document after its records are written), and the entity-graph
  building blocks are public in `rag_wright.pack_sdk` (PS-8b): `build_graph_extraction`, `disambiguate`,
  `resolve_entities`, `GraphWriter` (built with `pack_store(ws, GraphWriter, checkpoint_dir=...)`), `EntityRules`,
  `EntityRegistry` / `RegistryRecord`, the extraction contracts and the identifiers. Recipe in
  [entity resolution](entity-resolution.md).
- **Still open:** no resolver/registry hook on `EngineConfig`; `entity_resolution` and `entity_disambiguation` remain
  internal pipeline steps (ADR-0118), not invocable by name.
- Surfaced: PREP-4.4.

### G2: The public config/env names carry contract-domain vocabulary (closed)
- **Closed part:** the `Clause` (and other contract) KG types are no longer in the default schema; `pack=None`
  creates only the engine types (ING-8a).
- **Closed by ING-8d:** `IngestOptions` holds only the generic `tuning`; a pack's own knobs go under
  `EngineOptions.packs[...]`; the span fields are `document_id`, `primary_tag`, `tags` (`parent_okf_path` left the
  engine `Span`). The contract domain's env vars left the engine with its pack.
- **Closed by ING-8e:** the generic store no longer carries contract- or compliance-shaped methods or types (those
  left with the pack, ADR-0150), and the span reads are per document (`spans_by_document`,
  `all_spans_by_document`).
- Surfaced: PREP-4.1 audit.

### G5: Pack and manifest helpers are not on `rag_wright.api` (closed)
- `CapabilityManifest`, `load_pack`, `engine_capabilities`, `register_canonical_slugs` and
  `canonical_capability_slugs` are re-exported from `rag_wright.api` (2026-10-07; the same objects as their
  `rag_wright.capabilities.*` homes).

### G6: A domain's decision-model boundary decider has no cache or repeatability
- **Where:** `build_ingestion(boundary_decider=)` takes any async decider, but the engine has no decision cache and
  no decision-model-backed residue decider. The contract domain's pack had both; they left the engine with it
  (ADR-0150).
- **Impact:** a domain that adjudicates its boundary residue with the decision model (Jev) pays for every call again
  on a re-ingest, and its boundaries can change between runs (Jev is not repeatable call to call).
- **Proposed:** a generic `cached_decider` in the engine (keyed by the decision model, the prompt and the batch).

### G7: No generic reader for decision criteria authored in a pack `.ttl`
- **Where:** a pack can author its decision options and criteria in the ontology (a criterion and an order per
  option, [ontology authoring](ontology-authoring.md)), but the engine reads only the schema vocabulary; the contract
  domain's reader for its criteria was pack code and left the engine with it (ADR-0150).
- **Impact:** a domain writes its own small `rdflib` reader for its criteria.
- **Proposed:** a generic reader in `ontology.pack_schema` (or similar) over an engine-namespaced criterion
  vocabulary.

### G8: The default record writer is not fully idempotent (closed by PS-63)
- **Where:** with no `writer=`, `build_ingestion` wrote with the store's `kg_write`: nodes were upserted by their key,
  but edges were created (`CREATE EDGE`).
- **Impact:** not only a re-ingest. Within ONE ingest of one document, an edge that several units emit (an entity
  several rows mention, emitted by its key from each unit) landed once per unit, so a traversal over-counted while
  node counts looked right (TexWright, 2026-10-15).
- **Closed by PS-63 (ADR-0142):** the default writer calls `kg_write(..., ensure_edges=True)`: at most one edge per
  (type, from node, to node), within the write, across writes and across concurrent writers, the last props landing,
  in the same one transaction. A domain `writer=` gets the same with `rag_wright.api.kg_write(ws, nodes, edges,
  ensure_edges=True)`; without the flag `kg_write` still keeps parallel edges.

### G9: One domain pack per workspace through the public API
- **Where:** `EngineConfig.pack` takes one `.ttl`. A second pack's schema needs the store-internal
  `ArcadeDBStore.ensure_pack_schema(ttl)`.
- **Proposed:** accept several packs on `EngineConfig`, or a public helper that ensures a pack's schema.

### G10: No SHACL gate in `build_ingestion`
- **Where:** the symbolic SHACL validation gate (ADR-0040 layer 2) was part of the contract domain's own pipeline and
  left the engine with it (ADR-0150). `build_ingestion` enforces the structural checks (`check_tiling`, `check_units`, `check_extraction`) but does not
  validate records against a pack's SHACL shapes.
- **Impact:** a domain that authors shapes validates its records itself (in its extractor or writer).
- **Proposed:** an optional SHACL validation step over the pack's shapes.

### G11: Dead contract-pipeline knobs (closed)
- `IngestOptions.list_model` / `clause_samples` and the pipeline's `list_model=` / `samples=` were removed (ING-8d).

### G12: No config route to register a decision-model profile (closed)
- **Where:** `DECISION_PROFILES` (`rag_wright.models.profiles`) holds only `jev-1.13` and `jev-latest`. An unknown id
  (from `RAG_DECISION_MODEL` or the `model` input of `jev_decision`) gets a default profile that still points at the
  OpenRouter Decisions endpoint with `OPENROUTER_API_KEY`. There is no `EngineConfig` field or env setting for a
  decision profile's endpoint or key.
- **Impact:** swapping in an on-premises decision model (Laya, or any server speaking the Decisions API) needs an
  engine code edit, or mutating the module-level dict from product code (an engine internal).
- **Proposed:** a public way to register a `DecisionModelProfile` (on `EngineConfig`, or an `rag_wright.api` helper).
  The same held for model profiles.
- **Closed by PS-38:** `register_decision_profile` and `DecisionModelProfile`, and `register_model_profile` and
  `ModelProfile`, are on `rag_wright.api`.

### G13: Entity disambiguation is tuned for contract parties and not injectable (mostly closed)
- **Closed by PS-R5b:** the contract role words and phrases moved out of `rag_wright.corpus.canonicalize` into the
  contract domain's ontology (ADR-0066; they left the engine with that pack, ADR-0150); a domain injects its own as
  `EntityRules`
  through `is_entity` / `disambiguate` / `resolve_entities`. The engine keeps only generic organization rules
  (company-form suffixes, alias markers, placeholders, bare broad words).
- **Still open:** the name normalizer is not injectable into `disambiguate` (it is into `EntityRegistry`), and the
  generic `RegistryRecord` still carries `ticker` (an alias the contract domain needed for listed companies).
- Surfaced: ING-5 doc audit.

### G14: ARD publication is not on `rag_wright.api` (closed)
- **Where:** a product registers its capabilities through `rag_wright.api` (`register_capability`, `load_pack`), but
  writing a capability's ARD manifest (`urn:air`) is `rag_wright.capabilities.manifests.publish` / `publish_all`,
  which are not exported. `publish` requires the slug in `canonical_capability_slugs()`.
- **Impact:** ARD registration is part of every capability's definition of done, but a product reaches it only
  through an engine module.
- **Closed by PS-38:** `publish(slug, root=...)` and `publish_all(root=...)` are on `rag_wright.api`.
- Surfaced: ING-5 doc audit.

### G22: No public accessor for a workspace's embedder (closed)
- **Where:** a pack subgraph gets its store with `pack_store(resources, cls)` and its models with
  `resources.model_id(role)`, but the workspace's configured embedder is only `WorkspaceHandle._embedder`
  (engine-internal). `pack_sdk.query_embedder` builds one from the environment, not from the workspace's config.
- **Impact:** a pack capability that embeds its own queries either reads a private attribute (the contract pack
  did) or may embed with a different model than the workspace was indexed with.
- **Proposed:** a public accessor (for example `WorkspaceHandle.embedder()`, or a `pack_sdk` helper taking the
  handle).
- **Closed by PS-38:** `workspace_embedder(ws)` on `rag_wright.pack_sdk` and `WorkspaceHandle.config` (read-only); the
  contract pack's factories moved onto them and onto `pack_store`. PS-39 put the same embedder on `rag_wright.api`
  as the read-only `WorkspaceHandle.embedder`, with `query_embedder()` for code that holds no workspace, because a
  product's seam may not import the pack tier.
- Surfaced: the 2026-10-13 product-starter review.

### G23: Two manifest fields take types that are not public (closed)
- **Where:** `CapabilityManifest.capability_interface` (`CapabilityInterface`) and `skill_runtime` (`SkillRuntime`) are
  typed with classes on neither `rag_wright.api` nor `rag_wright.pack_sdk`.
- **Impact:** a product cannot declare a capability's typed I/O, or an agent skill's runtime, on its manifest.
- **Closed by PS-38:** both are exported from `rag_wright.pack_sdk`.
- Surfaced: the 2026-10-13 product-starter review.

### G15: No public accessor for the workspace store (pack store extensions take `ws._store`) (closed)
- Closed by PS-7: `pack_store(ws, cls, *args, **kwargs)` (in `rag_wright.api`) builds `cls(<workspace store>, ...)`,
  so a pack store extension (`pack_store(ws, MyPackStore)`, a product pack's own) or another store wrapper
  (`pack_store(ws, GraphWriter, checkpoint_dir=...)`) is built without `ws._store`, which stays private. The guides
  use it.

### G16: No public bytes entry for document parsing (closed)
- Closed by PS-2: `parse_document_bytes(document_id, name, data, *, cache_dir, ...)` and its async twin
  `aparse_document_bytes` are exported from `rag_wright.api`, and `IngestSource(data=..., name=...)` lets
  `build_ingestion` and `evaluate_ingestion` take uploads without temp files (`name`'s extension picks the format).

### G17: `ModelRole` is required by the public API but not exported (closed)
- Closed by PS-1: `ModelRole` is exported from `rag_wright.api` (the same enum), so a product passes it to
  `ws.model_id(role)` and keys `EngineConfig.models` by its values; `model_for` / `PROFILES` stay internal.

### G18: A product cannot meter or trace its own model calls through the public API (closed)
- Closed by PS-3: `record_usage` (a product's own model call, recorded into every active `measure_usage` scope) and
  `traced_run` / `traced_step` (group engine generations with a product's run and steps in Langfuse; no-ops unless
  tracing is configured) are exported from `rag_wright.api`. The generation-level helpers stay internal.

### G19: Answer generation and relevance judgment are not invocable by a product (closed)
- Closed by PS-4: `agenerate_answer(query, evidence, *, ws)` and `ajudge_spans(spans, condition, *, ws)` are exported
  from `rag_wright.api` with their types (`EvidenceItem`, `GeneratedAnswer`, `AnswerKind`, `RelevanceVerdict`,
  `Relevance`, `Condition`); the models come from the workspace's roles (`GENERAL`, `STRUCTURED_REASONING`), and the
  judge returns final, closed-vocabulary verdicts. The query embedder stays internal: retrieval goes through the
  invokers.

### G20: Trained classifier weights are not packaged and the property fleet's location is not configurable (closed)
- Closed by PS-5: trained classifier weights load from one models root, `RAG_MODELS_DIR` (default: the engine
  checkout's `data/models` when it exists, else `./data/models`), resolved by
  `rag_wright.models.weights.models_dir()`. The classifiers this was built for (the contract domain's) and the script
  that fetched their published weights left the engine with that pack (ADR-0150).

### G21: No defined "pack SDK" surface for pack code (closed)
- Closed by PS-6 / PS-8a / PS-8b / PS-8c: `rag_wright.pack_sdk` is the pack-author tier (re-exports of the engine
  building blocks a pack needs beyond `rag_wright.api`, same compatibility promise; `docs/api/pack_sdk.md`); the
  store primitives `kg_count` / `kg_delete` / `kg_update` / `key_range` replaced the contract pack's raw SQL, and
  that pack was held to importing only `api` + `pack_sdk` (ADR-0128) until it left the engine (ADR-0150).

## Resolved during engine-prep (for the record)

- **spaCy is an optional runtime asset**, not a hard/direct-URL dependency — the publish blocker is gone
  (PREP-1.1, ADR-0121).
- **`register_capability` re-exported from `rag_wright.api`** so the public surface is uniformly `rag_wright.api`
  (PREP-1.5). The reference-pack loaders re-exported with it were removed when the pack left (ADR-0150).
- **The contract domain's per-document question answering abstained on every document**, a three-bug chain in that
  pack (provision boundary, clause span ids, a span-read regression), fixed with tests and a live cited answer
  (PREP-2.5 diversion, ADR-0122).
- **G3/G4: the ingestion seam was internal (`abuild_document_ingest`) and the extraction unit was a contract
  provision.** Closed by ING-1 to ING-4b: the public `build_ingestion` with hooks and domain-neutral defaults
  (ADR-0124).
- **Neutral default schema** (ING-8a): `pack=None` creates only the engine types (`Chunk`, `Span`, `Entity`,
  `Relationship`, `Mentions`, `Document`, `EmbeddedIn`, `AttachedTo`).
- **No generic module imports the reference pack** (ING-8b), enforced by an import-linter contract until the pack
  left the engine (ADR-0150); the engine now has no pack to import.
- **`CANONICAL_CAPABILITY_SLUGS` replaced by `canonical_capability_slugs()`**: the engine's own slugs plus those each
  loaded pack adds with `register_canonical_slugs` (ING-8b).
- **Spreadsheets and attachments:** hidden sheets are ingested by default (ING-4a); files embedded in Office
  documents (ING-6) and files attached to a PDF (ING-6b) become linked child documents.
- **Table rows:** `table_rows(source_document)` returns every parsed table's rows as exact cells (`TableRow`), and a
  one-row unit carries its row as `Unit.table_row` (ING-7).

### G24: No public hybrid search or fusion primitive (closed)
- **Where:** the engine's own retrieval legs run hybrid (dense + sparse) span search and rank fusion internally, and
  the authoring guide used to say a capability composes them "by direct import"; neither is on `rag_wright.api` or
  `rag_wright.pack_sdk`.
- **Impact:** a domain's own retrieval capability (similar records, cited answers over its corpus) cannot reuse the
  engine's hybrid index through the public tiers; it falls back to dense similarity (`ws.embedder` + `cosine`) over
  what it embeds itself, beside a structured leg (`kg_read`, `typed_constraint_match_rank`).
- **Proposed:** a public hybrid span search over a workspace (query text, filters, k) returning cited spans, with the
  fusion and reranking it already applies; on `rag_wright.pack_sdk` for pack capabilities.
- **Closed by PS-45:** `span_search(ws, query, *, k, documents, tag, dense_floor)` and `aspan_search` on
  `rag_wright.api` (which pack code may also import): the store-side RRF fusion of the dense and sparse span
  legs plus the dense floor (ADR-0104), returning citation-ready `SpanHit`s. Reranking stays the caller's
  (`BGEReranker`), as it was in the engine's own leg.
- Surfaced: the TexWright specification (2026-10-14).

## Prerequisites a domain provides (not engine gaps)

- **ArcadeDB** (the store), **a model provider** (OpenRouter or self-hosted vLLM), and — only for the NER path —
  the spaCy model (`uv add 'rag-wright[ner]'` + `uv run python -m spacy download en_core_web_sm`). See
  [installation](../installation.md).
