# Engine gaps a new domain meets

Places where a seam a domain needs is not yet public. None blocks a new domain (each has a documented workaround);
each is an engine follow-up. Owner of every open gap: the engine.

## Open

### G1: Entity resolution is not a capability
`disambiguate`, `resolve_entities`, `GraphWriter`, `EntityRules` and the registry are public on
`rag_wright.pack_sdk`, and a domain runs them in a `document_hook` ([Entity resolution](entity-resolution.md)). But
entity disambiguation and resolution are not invokable by name, and `EngineConfig` has no resolver or registry field.
**Action:** register them as `subgraph` capabilities taking a resolver, when a product needs to invoke them by name.

### G6: No cache for a decision-model boundary decider
`build_ingestion(boundary_decider=)` takes any async decider, but the engine has no decision cache. A domain that
asks the decision model pays again on every re-ingest, and its boundaries can change between runs.
**Action:** a generic `cached_decider` keyed by the decision model, the prompt and the batch.

### G7: No reader for decision criteria in a pack
The engine reads only the schema declarations of a pack; a domain reads its decision options and criteria with its
own `rdflib` code ([Ontology authoring](ontology-authoring.md)).
**Action:** a reader beside `load_kg_schema` over an engine-namespaced criterion vocabulary.

### G9: One pack per workspace
`EngineConfig.pack` takes one `.ttl`; a second pack's schema needs the store-internal `ensure_pack_schema`.
**Action:** accept several packs on `EngineConfig`, or a public helper that ensures a pack's schema.

### G10: No SHACL step in `build_ingestion`
Ingestion checks structure (`check_tiling`, `check_units`, `check_extraction`) but not records against a pack's
SHACL shapes; a domain validates in its extractor or writer.
**Action:** an optional SHACL validation step over the pack's shapes.

### G13: The clustering name normalizer is not injectable
`EntityRules` carries role words and company forms, and the key folds accents and keeps every script (ADR-0151), but
`disambiguate` takes no `normalize=` (`EntityRegistry` does), so a domain cannot change how names are keyed for
clustering.
**Action:** an optional normalizer on `disambiguate` and `resolve_entities`, or a field on `EntityRules`.

## Closed

- **G2**: the default schema and config carry no contract vocabulary; pack options live under
  `EngineOptions.packs` (ADR-0124, ADR-0150).
- **G3/G4**: ingestion is the public `build_ingestion` with hooks (ADR-0124).
- **G5, G14**: `CapabilityManifest`, `load_pack`, `engine_capabilities`, `register_canonical_slugs`,
  `canonical_capability_slugs`, `publish` and `publish_all` are on `rag_wright.api`.
- **G8**: the default writer keeps one edge per type and endpoints; `kg_write(..., ensure_edges=True)` (ADR-0142).
- **G11**: the dead contract-pipeline knobs are gone.
- **G12**: `register_decision_profile` / `DecisionModelProfile` and `register_model_profile` / `ModelProfile` are on
  `rag_wright.api`.
- **G13 (part)**: role words and company forms are injectable as `EntityRules`; `RegistryRecord.ticker` is a
  generic optional identifier (ADR-0154).
- **G15**: `pack_store(ws, cls, ...)` builds a store extension without the private store.
- **G16**: `parse_document_bytes`, `aparse_document_bytes` and `IngestSource(data=..., name=...)`.
- **G17**: `ModelRole` is on `rag_wright.api`.
- **G18**: `record_usage`, `traced_run`, `traced_step`.
- **G19**: `agenerate_answer`, `ajudge_spans` and their types.
- **G20**: trained weights load from `RAG_MODELS_DIR`.
- **G21**: `rag_wright.pack_sdk` is the pack-author tier (ADR-0128).
- **G22**: `WorkspaceHandle.embedder`, `query_embedder()`, and `workspace_embedder(ws)` on the pack tier.
- **G23**: `CapabilityInterface` and `SkillRuntime` are on `rag_wright.pack_sdk`.
- **G24**: `span_search` / `aspan_search` on `rag_wright.api` (ADR-0104).

## Not engine gaps

A domain provides ArcadeDB, a model provider, and for the NER path the spaCy model
([Installation](../installation.md)).
