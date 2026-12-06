# Workspaces, configuration and processes

How a product runs the engine for several customers, teams or projects at once: what a workspace is, what each
setting applies to, and how to add, change and remove workspaces. The settings themselves are in
[configuration](configuration.md).

## A workspace

```python
from rag_wright.api import EngineConfig, StoreConfig, open_workspace

ws = open_workspace(EngineConfig(store=StoreConfig.from_env(), models={"general": "qwen3.8-27b-modal-or"}),
                    corpus="acme_contracts")
```

A workspace is one **corpus** (a backend database: its documents, spans, records and graph) opened with one
`EngineConfig`. Pass the opaque handle to every engine call that takes `ws` or `resources=`. Every read and write
goes through the handle's store, so data never crosses corpora.

## What applies where

| scope | what | how you set it |
|---|---|---|
| **per workspace** | the corpus and everything in it, including document metadata | `open_workspace(config, corpus=...)`; `IngestSource(metadata=...)` |
| per workspace | the model for each role (`ModelRole`), including a [self-hosted server's](configuration.md#a-self-hosted-model-server-qwen-on-modal) `model_id` | `EngineConfig.models`, ahead of `RAG_MODEL_<ROLE>` / `RAG_MODEL_ALL`, for every call that takes the workspace |
| per workspace | the embedding profile, the ingestion tuning, each pack's options | `EngineConfig.embeddings`, `EngineConfig.options` |
| **per call** | the caches (parse, chunk, decisions) | the `cache_dir` passed to `aingest` / `evaluate_ingestion` |
| per call | usage metering and trace grouping | `measure_usage()`, `traced_run(...)` around the call |
| per call | the workspace's models for a call that takes no workspace | `with use_workspace_models(ws):` (for example around `parse_document_bytes`) |
| per call | your own context (a user, a request id) inside your hooks | a closure when you build the hook, or a `contextvars.ContextVar` set around the call |
| **per process** | the capability catalog | `register_capability` / `load_pack`, once at startup |
| per process | the serving backend, endpoints, provider routing, timeouts | `RAG_SERVING`, `VLLM_BASE_URL`, `OPENROUTER_*`, `RAG_*_TIMEOUT_S` |
| per process | the decision model's profile (one call can name another in the `jev_decision` input `model`) | `RAG_DECISION_MODEL` |
| per process | the root a pack's trained classifier weights load from | `RAG_MODELS_DIR` |
| per process | where local models run (Metal, CUDA or CPU) | `EMBED_DEVICE`, `DOCLING_DEVICE` |
| per process | one cached handle per corpus | see [Changing a workspace's configuration](#changing-a-workspaces-configuration) |

Concurrent calls for different workspaces in one process are safe: each resolves its own workspace's models, and
metering and trace scopes belong to the call that opened them. On Apple Silicon, PyTorch's Metal backend is not safe
for concurrent use (it aborts the process), so only the BGE embedder and reranker run on Metal, under one
process-wide lock, and Docling runs on CPU. `DOCLING_DEVICE=mps` gives that up. A pack's own torch model takes its
device from `pack_sdk.torch_device`, which never picks Metal unless asked.

## Managing workspaces

1. **One corpus and one `EngineConfig` per tenant.** Map each tenant to a corpus name and keep its config.
2. **One `cache_dir` per tenant.** Caches are keyed by content, so sharing cannot leak text, but a cache per tenant
   keeps retention and deletion per tenant.
3. **Register capabilities once, at startup.** The catalog is per process
   ([known limitation](architecture.md#known-limitations)). Tenants needing different implementations of one slug run
   in separate processes, or use one slug per implementation and choose per tenant.
4. **Keep your context out of the engine's arguments.** Close over it in a hook, or set a context variable; the engine
   carries context variables through its tasks and threads.
5. **Tag documents with your own fields** (`IngestSource(metadata={...})`), filter with
   `kg_read(ws, "Document", where={...})`, and pass the matching document ids to a query's document scope. Spans and
   records do not carry the metadata. A re-ingest adds or updates only the keys it is given; to remove one, set it to
   `None`: `kg_update(ws, "Document", set={"owner": None}, where={"doc_id": doc_id})`.
6. **Process settings are shared.** Tenants needing a different backend, decision model, timeouts or classifier
   weights run in their own process.
7. **One loaded model per process.** The BGE-M3 embedder (about 1 GB) and BGE reranker (about 0.3 GB) load once per
   model, precision and device and are shared by every workspace until the process exits. Their calls queue on one
   lock, so size throughput, not memory, per tenant.

## Changing a workspace's configuration

Open the corpus again with the changed `EngineConfig`; no restart is needed. `open_workspace` caches one handle per
store and corpus, comparing configs by value: an equal config returns the cached handle, a different one returns a
handle that replaces it for later calls. The store connection is reused when store settings and pack are unchanged,
and the query embedder when the embedding profile is unchanged. Calls holding the old handle finish on the old config.
An option object of your own in `EngineOptions.packs` should compare by value (a dataclass or pydantic model does);
otherwise every call builds a fresh handle. `reset=True` drops and recreates the database; it is not a way to change
configuration.

A missing corpus is created on first open (logged). Where a corpus must already exist (a query-only service, a
tenant's explicit override), pass `create=False`: a wrong name raises `LookupError` instead of yielding an empty graph.

## Removing a workspace

`drop_workspace(config, corpus=...)` deletes a corpus's database, index and graph, with no undo. It returns whether
the database existed and forgets the cached handle. A missing or blank `corpus` raises `ValueError`.

For a probe, a measurement or a test, `temporary_workspace` opens a uniquely named corpus and drops it when the block
exits, whether it succeeds or raises:

```python
from rag_wright.api import temporary_workspace

with temporary_workspace(config, prefix="probe") as ws:
    ...  # ingest, query, measure; the corpus is named probe_<12 hex>
```
