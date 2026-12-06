# A product's seam over the engine

A product's **seam** is the thin layer between its own code and the engine: it opens a workspace per tenant, calls
engine capabilities and API functions with the product's inputs, adds the product's own concerns, and returns engine
types the product renders. Each method is a short composition over `rag_wright.api` and the product's own pack. It
holds no store class, embedder, model id or id-string parsing. Worked example: `tests/journey/incidents_domain.py`
(`IncidentSeam`, a minimal domain). The architecture behind it is the `building-a-product-backend` skill.

## What moves to the engine, and what stays

**Call the engine (never rebuild it in the seam):**

| Concern | Call instead |
|---|---|
| Store connection, schema, settings | `open_workspace(config, corpus=…)` with one `EngineConfig` (`pack=` for your `.ttl`) |
| Model choice, provider, structured output | a model id in `EngineConfig.models`; never build a model object |
| Embedding | `EngineConfig.embeddings`; never build an embedder |
| Ingestion, retrieval and QA legs | `ainvoke_subgraph("<capability>", inputs, resources=ws)` |
| One model act (a classifier, a decision) | `invoke_model` / `ainvoke_model("<capability>", inputs, resources=ws)` |
| Parse a file | `parse_document` / `aparse_document` / `source_document` |
| Graph reads and writes, entity lookup, span positions, ids | `kg_read` / `kg_write` / `kg_edges` / `entities_by_name` / `span_positions` / `document_of` / `decode_bbox` |
| Usage and cost | `measure_usage()` around a block |
| Your pack's own reads | your pack's store extension, `pack_store(ws, YourPackStore)` |

**Keep in the seam (genuinely the product's):**

- **Tenancy:** which corpus each tenant opens, and the policy around opening it.
- **Scoping:** the product's scope rules and their errors.
- **Variants and guardrails:** domain-tuned variants of engine capabilities, guardrails and the human gate.
- **Error contracts:** validation and product-specific exceptions.
- **Presentation:** citation and preview types, result shaping, what counts as answered, pagination.
- **Observability routing:** the engine emits usage and progress; the product routes them to its telemetry.
- **Data sources and orchestration:** corpus adapters, use-case flows, the UI.

The product's own domain adds its `.ttl` pack, its record contracts, its classifiers and its domain capabilities,
registered with `register_capability(...)` and an `impl_ref`, then invoked by name.

## The composition pattern

```python
ws = seam.open(corpus="…")                                            # tenancy
report = await ainvoke_subgraph("…_ingestion", {...}, resources=ws)   # a leg, by name
rows = kg_read(ws, "<YourType>", where={...})                         # a generic read
with measure_usage() as totals:                                       # the cost of a block
    answer = await ainvoke_subgraph("…_qa", {...}, resources=ws)
```

## Checklist

1. For each seam function, ask whether it is generic or already a capability. If so, call the engine instead.
2. One `EngineConfig` and `open_workspace` replace any hand-built store, model or embedder.
3. Capabilities are invoked by name, not rebuilt as graphs in the seam.
4. Ids, bounding boxes and traversals go through the API accessors.
5. What remains is the product's own list above, each with the reason it is product-side.
6. If the product mirrors the engine's import contracts, prove the seam imports only `rag_wright.api`, contracts and
   its own pack, never `rag_wright.store`, an embedder or a model id.
