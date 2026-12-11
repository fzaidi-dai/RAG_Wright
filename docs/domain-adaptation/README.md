# Building a new domain on the engine

The order a developer follows to build a product for a new domain (contracts, textiles, policies) on the engine. A
domain is **configuration, a `.ttl` pack and capabilities**, never an engine edit (ADR-0052, ADR-0066). Read
[Concepts](../concepts.md) and [Architecture](../architecture.md) first.

The dependency is one-way: the product depends on the engine package and never forks or edits it. The product builds
only on the three public tiers: `rag_wright.api` (the product's seam), `rag_wright.pack_sdk` (the pack's code) and
`rag_wright.harness` (its agents), documented in [the API reference](../api/README.md).

## The steps

0. **Specify the product against the engine.** The `specifying-a-product-on-the-engine` skill maps each requirement
   of the product's spec onto the shapes below, the public API and the open [engine gaps](_engine-gaps.md).
1. **Install** the engine (`uv add rag-wright`), a model provider and the product's own ArcadeDB instance; the store
   and its data are the product's. [Installation](../installation.md).
2. **Configure** an `EngineConfig` and `open_workspace(config, corpus=...)`, one corpus per tenant.
   [Configuration](../configuration.md), [Workspaces](../workspaces.md).
3. **Author the `.ttl` pack**: the schema, value sets, constraints and mappings, and set `EngineConfig(pack=...)`.
   [Ontology authoring](ontology-authoring.md). To find what your pack misses, derive additions from your documents
   (or a database schema) and review them: [Deriving and augmenting a pack](ontology-derivation.md).
4. **Write each capability's eval first**: a gold set, a metric and a gate, before the implementation. The
   `creating-evals` skill, [Evals](../evals.md), [Evals from your experts' files](evals-from-expert-files.md).
5. **Ingest**: `build_ingestion(extractor, ...)` with your hooks, checked first on samples with
   `evaluate_ingestion`. [KG construction](kg-construction.md), the `building-an-ingestion-capability` skill.
   Canonical entities come from a `document_hook`: [Entity resolution](entity-resolution.md).
6. **Build and register your capabilities**, composed from the engine's primitives, in a pack module loaded with
   `load_pack`. [Authoring capabilities](authoring-capabilities.md).
7. **Replace per-unit model calls where it pays** with rules, trained classifiers or a decision model, adopted only
   when the eval says so. [Classification and decision models](classification-and-decision-models.md).
8. **Build the product seam** (tenancy, product tools, presentation) and, with `rag_wright.harness`, the product's
   agents. [A product's seam over the engine](product-seam.md), [the harness](../harness.md).

## Terms

- **Domain pack**: the product's `.ttl`, its capabilities and its classifiers. The engine ships none (ADR-0150).
  Its neutral worked example is the [Quickstart](../quickstart.md) (`examples/quickstart.py`, pack
  `examples/quickstart_data/pack.ttl`). The contract and compliance reference lives in the RuleWright reference
  repository; TexWright (textiles) is another product on the engine.
- **The capability catalog starts empty**, the engine's own generic capabilities included: register the ones you
  use from `engine_capabilities()` ([Authoring capabilities](authoring-capabilities.md)).

Skills for a coding agent: `specifying-a-product-on-the-engine`, `building-an-ingestion-capability`,
`creating-evals`, `deriving-an-ontology`, `classifier-opportunity-analysis`, `decision-model`, `setfit`, `laya`, `authoring-a-capability`,
`building-an-agent-harness`, `building-a-product-backend`, `building-a-product-frontend`.
