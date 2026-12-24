# Configuration

The engine is configured with a typed `EngineConfig` passed to `open_workspace`. Defaults work; override a field
only to trade quality, cost or latency. Environment variables carry secrets and process-wide settings; where both
exist, the config wins. What applies per workspace, per call and per process is in [Workspaces](workspaces.md).

## `EngineConfig`

```python
from rag_wright.api import EngineConfig, EngineOptions, StoreConfig, open_workspace

config = EngineConfig(
    store=StoreConfig(host="localhost", port="2480", user="root", password="<DEV_PASSWORD>"),
    models={},                      # ModelRole value -> model id; empty = defaults
    embeddings={"text": "bge-m3"},  # embedding profile -> embedder
    options=EngineOptions(),        # engine ingest options and each pack's options
    pack=None,                      # path to a domain .ttl; None = the engine's own types only
)
ws = open_workspace(config, corpus="my_corpus")
```

| field | default | meaning |
|---|---|---|
| `store` | required | a `StoreConfig` |
| `models` | `{}` | the model for a `ModelRole`, for example `{"general": "<model id>"}` |
| `embeddings` | `{"text": "bge-m3"}` | embedding profile to embedder |
| `options` | `EngineOptions()` | `ingest` (an `IngestOptions`) and `packs` (each pack's own options, keyed by pack name) |
| `pack` | `None` | a domain `.ttl` whose types are created on top of the engine's (`Document`, `Chunk`, `Span`, `Entity` and their edges) |

`open_workspace(config, *, corpus, reset=False, create=True)`: `corpus` is the database name. A missing database is
created and the creation logged; pass `create=False` where the database must already exist (a query service, an
eval), and a missing one raises `LookupError`. `reset=True` drops and recreates it. Opening a cached corpus with a
different config replaces the cached handle, so a config change applies without a restart.

### `StoreConfig`

| field | default | meaning |
|---|---|---|
| `host`, `port`, `user`, `password` | required | ArcadeDB connection (`port` is the HTTP port, as a string) |
| `backend` | `"arcadedb"` | the only backend |
| `protocol` | `"http"` | `https` for a remote store |
| `conflict_attempts` | `None` | attempts per write on a write conflict (`None`: `ARCADEDB_CONFLICT_ATTEMPTS`, else 20) |
| `conflict_backoff_cap_s` | `None` | longest wait between attempts in seconds (`None`: `ARCADEDB_CONFLICT_BACKOFF_CAP_S`, else 2) |

Concurrent writers to the same page conflict; the store rolls back and retries with a doubling wait. Raise the
budget when many documents write into one graph at once.

`StoreConfig.from_env()` reads `ARCADEDB_HOST` (default `localhost`), `ARCADEDB_PORT` (required), `ARCADEDB_USER`
(default `root`), `ARCADEDB_PASSWORD` (required) and `ARCADEDB_PROTOCOL` (default `http`), for a script or server
without its own config.

### Ingest and pack options

`IngestOptions.tuning` is an `IngestionTuning`: the thresholds of the default ingestion hooks (unit size cap, table
and identifier rules, extraction and document concurrency). `build_ingestion`'s own `tuning=` wins over it. Tune it
with `evaluate_ingestion` on your own samples.

A pack defines its own options type and reads its entry from `EngineOptions.packs`; the engine passes it through
untouched:

```python
from dataclasses import dataclass

from rag_wright.api import EngineConfig, EngineOptions


@dataclass(frozen=True)
class IncidentOptions:
    extract_concurrency: int | None = None


cfg = EngineConfig(store=..., options=EngineOptions(packs={"incidents": IncidentOptions(extract_concurrency=4)}))
```

## Models

Models are chosen by role (`ModelRole`) and resolved through a model profile keyed by model id, never a hardcoded
provider flag.

- **Roles:** `STRUCTURED_REASONING`, `STRUCTURED_REASONING_SECONDARY`, `GENERAL`, `SUMMARIZATION`,
  `FUNCTION_CLASSIFY`, `VISION_OCR` (scanned-page OCR; must be a vision model). Every role defaults to one model,
  the profile `deepseek-flash`: OpenRouter's alias `~deepseek/deepseek-flash-latest`, which follows each new DeepSeek
  Flash release (`deepseek/deepseek-v4.1-flash-1214` on 2026-12-18), text and images (ADR-0165). Qwen3.8-27B stays
  selectable as `qwen3.8-27b-modal-or` (for example `RAG_MODEL_ALL=qwen3.8-27b-modal-or`).
- **Resolution order:** the workspace's `EngineConfig.models`, then `RAG_MODEL_<ROLE>`, then `RAG_MODEL_ALL`, then
  the default. Calls that take a workspace run under its models; wrap a call that does not (for example
  `parse_document_bytes`) in `with use_workspace_models(ws):`.
- **A moving default:** a new Flash release becomes the default with no engine change, so a score can move with it.
  `measure_usage()` records which release served each model's calls (`by_model[...].served_models`). Pin the dated
  id (`deepseek/deepseek-v4.1-flash-1214`, also registered) for an eval or production run that must not move.
- **Serving backend:** `RAG_SERVING=openrouter` (default, needs `OPENROUTER_API_KEY`) or `vllm` (needs
  `VLLM_BASE_URL` and `VLLM_API_KEY`). This and the timeouts are per process.
- **Structured output** is parsed client-side from tags; provider flags live in the profile.
- **Blank PDF pages** are never sent to `VISION_OCR`. A parse cached by an older engine may hold invented text for
  such pages: `find_blank_pages_with_text(cache_dir, sources)` lists them; delete each finding's `cache_files` and
  re-ingest.
- **PDF parses in worker processes:** `IngestionTuning(parse_processes=N)` (default 0) parses PDFs in N spawned
  processes, so they parse side by side and a native pdfium crash ends one document, not the ingest (ADR-0158).
  Each worker costs about 1 to 2 GB and a few seconds to load. A script that runs the ingest must guard it with
  `if __name__ == "__main__":` (a spawned worker imports the main module), and a `page_judge` must be a
  module-level function.
- **Decision models** (such as Jev) use a `DecisionModelProfile` (default `jev-1.14`; `RAG_DECISION_MODEL` picks
  another). A product registers the `jev_decision` capability from `engine_capabilities()`. See the
  `decision-model` skill.

### An agent's chat model

A product's agents get their chat model from the engine by model id, so the product names no vendor in code:

```python
from rag_wright.api import agent_chat_model

model = agent_chat_model("qwen3.8-27b-modal-or", max_retries=0)  # None: the GENERAL role's model
```

The profile sets the backend, endpoint, key and reasoning flags (`agent_extra_body`), and whether the model honours
a forced tool choice (`forced_tool_choice`; read a profile with `profile_for(model_id)`). `agent_call_timeout_s` is how
long one agent call may take before the harness abandons it and makes it again: 60 seconds unless the profile says
otherwise, which a model with long thinking needs. Every call is recorded in
active `measure_usage()` scopes and traced to Langfuse when tracing is on; pass `trace=False` if the caller traces
its own generations. Other keyword arguments go to the chat model (`timeout`, `max_retries`, `max_tokens`,
`callbacks`).

The agent harness (`rag_wright.harness`) uses the same model and tracing settings. Its design and every field a
product declares are in [the agent harness](harness.md). Its one switch: `RAG_QUESTION_ENCODER=off` stops it
embedding tool questions to recognise repeats. An agent whose tools declare no `question_argument` never loads that
model.

## A self-hosted model server (Qwen on Modal)

A product can deploy its own Qwen server on Modal from the engine (FP8 weights on one A100-80GB, 16K context) and use
it as an ordinary model id. Setup: `uv add 'rag-wright[modal]'`, `uv run modal token new`, and a long random
`VLLM_API_KEY` in `.env` (required: the endpoint is public, and deploy and calls refuse to run without it).

```python
from rag_wright.api import (EngineConfig, ModelServerSpec, StoreConfig, adeploy_model_server, open_workspace,
                            stop_model_server)

spec = ModelServerSpec(name="acme-qwen", max_num_seqs=32)   # the Modal app name, and its concurrency target
server = await adeploy_model_server(spec)                    # deploys and waits for /health

ws = open_workspace(EngineConfig(store=StoreConfig.from_env(),
                                 models={"general": server.model_id, "structured_reasoning": server.model_id}),
                    corpus="acme")
```

`server.model_id` (here `qwen3.8-27b-modal@acme-qwen`) carries its own endpoint, so `VLLM_BASE_URL` is not needed.
Another model: register a `ModelProfile` with `register_model_profile`, then name it and the weights, GPU and parsers
in the `ModelServerSpec`; see the
[model-server recipe](../src/rag_wright/.agents/skills/deploying-on-modal-for-engine-products/resources/model-server.md).

- **Reconnect from other processes, and after every restart** (a registered server id lives only in the process that
  registered it), without redeploying: `server = await amodel_server(spec)` (raises
  `ModelServerNotDeployed` if absent), then `await await_model_server(server, timeout_s=...)`. The default timeout
  (1500 s) covers the worst cold start; choose what your startup tolerates.
- **Check without waking it:** `await amodel_server_status(spec)` reports `deployed`, `running` and
  `weights_cached` from Modal's records. Any request to the server starts a cold start or resets its idle window.
- **Cold start:** after 10 idle minutes the container scales to zero. A restore from a GPU memory snapshot is
  ready in seconds, but Modal sometimes boots in full instead (4 to 9 minutes).
- **Cost:** a running container bills. `stop_model_server(name)` (or `astop_model_server`) removes the app and its
  snapshots; the weights stay cached in a Modal Volume.
- **Concurrency:** `aingest` runs up to `document_concurrency x extract_concurrency` extractor calls (default
  2 x 8 = 16) and warns when that can exceed a server's `max_num_seqs`. Keep the sum of all parallel callers below
  it.
- **Timeouts:** structured calls under load can take about a minute; raise `RAG_STRUCTURED_TIMEOUT_S` (default 60)
  for bulk work. `RAG_MODEL_DEADLINE_S` caps one call across its retries (default follows the timeout, at least
  180 s).

[`examples/model_server.py`](../examples/model_server.py) runs all of this; the `qwen-vllm-modal` skill has the
operational detail.

## Environment variables

| variable | purpose |
|---|---|
| `ARCADEDB_HOST` / `ARCADEDB_PORT` / `ARCADEDB_USER` / `ARCADEDB_PASSWORD` / `ARCADEDB_PROTOCOL` | read by `StoreConfig.from_env()` only |
| `ARCADEDB_CONFLICT_ATTEMPTS` / `ARCADEDB_CONFLICT_BACKOFF_CAP_S` | write-conflict retry budget when `StoreConfig` leaves it unset |
| `OPENROUTER_API_KEY` / `OPENROUTER_BASE_URL` / `OPENROUTER_PROVIDER` / `OPENROUTER_ALLOW_FALLBACKS` | OpenRouter access and provider routing |
| `RAG_SERVING` / `VLLM_BASE_URL` / `VLLM_API_KEY` | serving backend (`openrouter` or `vllm`) |
| `STACK_URL` | base URL of a remote encoder stack; unset runs encoders locally |
| `RAG_MODEL_<ROLE>` / `RAG_MODEL_ALL` / `RAG_DECISION_MODEL` | model overrides |
| `RAG_STRUCTURED_TIMEOUT_S` / `RAG_JEV_TIMEOUT_S` / `RAG_RELEVANCE_TIMEOUT_S` / `RAG_MODEL_DEADLINE_S` | call timeouts |
| `RAG_SPACY_MODEL` | spaCy model for the `ner` extra |
| `RAG_MODELS_DIR` | root for trained classifier weights (default `data/models`) |
| `EMBED_DEVICE` / `DOCLING_DEVICE` | device for the local embedder and reranker, and for document parsing. Unset: CUDA when present; on Apple Silicon the embedder and reranker use Metal under one process lock and parsing uses CPU |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_HOST` / `RAG_TRACE_LEVEL` | tracing ([Observability](observability.md)); secrets are taken out before anything is sent, your own kinds with `register_secret_patterns` |
| `RAG_TRAJECTORY_DIR` | a folder to keep each agent run's full record in, in ATIF v2.0 ([Harness](harness.md)); unset, none is kept unless the product registers a store, such as `PostgresTrajectories` |
| `RAG_EVAL_BACKEND` | `local` (default) or `langfuse`, for `arun_eval` ([Evals](evals.md)) |
| `RAG_QUESTION_ENCODER` | `off` disables the harness's repeat detection |
| `MCP_OAUTH_CLIENT_SECRET` / `MCP_OAUTH_SIGNING_KEY` | an agent's MCP server in `oidc_proxy` mode: its client secret at the OIDC provider, and the key it signs its own tokens and encrypts its OAuth state with (names set in `McpAuth`) |
| `FASTMCP_DOCKET_URL` | the MCP task queue for an agent served with `build_agent_mcp`: `memory://` (default, one process) or a Valkey `redis://` URL shared by several processes |

Secrets belong only in a gitignored `.env`.
