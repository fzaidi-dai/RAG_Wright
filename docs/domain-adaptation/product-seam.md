# A product's seam over the engine

The seam is the thin layer between a product's code and the engine: it opens a workspace per tenant, calls engine
capabilities and API functions, adds the product's own concerns and returns engine types for the product to render.
It holds no store class, embedder, model id or id parsing. Worked example: `IncidentSeam` in
`tests/journey/incidents_domain.py`. The architecture behind it is the `building-a-product-backend` skill.

## Call the engine; do not rebuild it

| Concern | Call |
|---|---|
| Store, schema, settings | `open_workspace(config, corpus=...)` with one `EngineConfig` (`pack=` for your `.ttl`) |
| Models and embedding | model ids in `EngineConfig.models`, `EngineConfig.embeddings`; `ws.embedder` to embed a query |
| A product agent's model | `agent_chat_model(<model id>)` (metered and traced) |
| Ingestion, retrieval and answering legs | `ainvoke_subgraph("<capability>", inputs, resources=ws)` |
| One model decision | `invoke_model` / `ainvoke_model("<capability>", inputs, resources=ws)` |
| Parsing | `parse_document` / `aparse_document` / `source_document` |
| Graph, entities, spans, ids | `kg_read` / `kg_write` / `kg_edges` / `entities_by_name` / `span_search` / `span_positions` / `document_of` / `decode_bbox` |
| Usage and cost | `measure_usage()` around a block |
| Your pack's own reads | `pack_store(ws, YourPackStore)` |

## Keep in the seam

Tenancy (which corpus a tenant opens), scoping rules and their errors, domain-tuned variants, guardrails and the
human gate, error contracts, presentation (citations, previews, pagination, what counts as answered), routing usage
and progress to the product's telemetry, data-source adapters, orchestration and the UI. Build each workflow once, as
a tool both the UI and an agent call; agents themselves are built on `rag_wright.harness` ([the harness](../harness.md)).

```python
ws = seam.open(corpus="...")                                          # tenancy
report = await ainvoke_subgraph("..._ingestion", {...}, resources=ws) # a leg, by name
rows = kg_read(ws, "<YourType>", where={...})                         # a generic read
with measure_usage() as totals:                                       # the cost of a block
    answer = await ainvoke_subgraph("..._qa", {...}, resources=ws)
```

Checklist: each seam function is either product-owned (the list above, with its reason) or replaced by an engine
call; one `EngineConfig` replaces any hand-built store, model or embedder; capabilities are invoked by name; ids and
bounding boxes go through the API accessors; and, if the product mirrors the engine's import contracts, the seam
imports only `rag_wright.api`, its contracts and its own pack.
