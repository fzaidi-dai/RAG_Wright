"""RAG_Wright: the open-core RAG ENGINE (RAG_Capability_Spec.md v0.1; engine/product split, ADR-0052).

This package builds and registers the FR-C capabilities (parsing, chunking, embedding, hybrid search,
reranking, graph extraction, entity resolution, ontology and registry derivation, reasoning and generation,
and the RLM skill) as ordinary tested software, AND the ingestion and query pipelines that compose them --
ordinary hardened LangGraph subgraphs, not a compiler output (GraphWright is PARKED, ADR-0052). Each capability
is registered under its FR-C name for Agentic Resource Discovery (ARD, `urn:air`).

The engine is ASYNC end to end (ADR-0057): every model call runs under a true wall-clock deadline, and the public
ingestion and query entrypoints are `async` (synchronous conveniences stay, ADR-0153). A product reaches the engine
through `rag_wright.api`, `rag_wright.pack_sdk` and `rag_wright.harness` (docs/api/). Dependency direction is strict
and one-way: Product -> Engine, never Engine -> Product.
"""
