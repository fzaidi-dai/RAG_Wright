# Configuration

The engine is configured through a typed **`EngineConfig`** passed to `open_workspace` — not through environment
variables. Defaults just work; override a field only to trade quality, cost, or latency. Environment variables
exist as a fallback for non-API callers and for secrets; the config always wins when set.

## `EngineConfig`

```python
from rag_wright.api import EngineConfig, StoreConfig, EngineOptions, IngestOptions, open_workspace

config = EngineConfig(
    store=StoreConfig(host="localhost", port="2480", user="root", password="<DEV_PASSWORD>"),
    models={},                         # ModelRole value -> model alias override (empty = engine defaults)
    embeddings={"text": "bge-m3"},     # embedding profile -> supported embedder
    options=EngineOptions(),           # the knobs catalog: generic ingest knobs + each pack's options
    pack=None,                         # path to a domain .ttl; None = no domain pack (neutral engine schema)
)
ws = open_workspace(config, corpus="my_corpus", reset=False)   # corpus = the backend DB name
```

| field | type | default | meaning |
|---|---|---|---|
| `store` | `StoreConfig` | — (required) | how to reach the store |
| `models` | `dict[str,str]` | `{}` | override the model for a `ModelRole` (e.g. `{"general": "ibm-granite/granite-4.2-8b"}`) |
| `embeddings` | `dict[str,str]` | `{"text": "bge-m3"}` | the embedding profile → supported embedder |
| `options` | `EngineOptions` | defaults | the options catalog: `ingest` (an `IngestOptions`) and `packs` (each domain pack's options, keyed by pack name) |
| `pack` | `str \| None` | `None` | path to the domain `.ttl` pack, whose types are created on top of the engine's; `None` = the neutral engine schema only (`Chunk`, `Entity`, `Span`, `Document` vertices; `Relationship`, `Mentions`, `EmbeddedIn`, `AttachedTo` edges). The reference contract pipeline ensures its own pack schema on first use. |

`open_workspace(config, *, corpus, reset=False, create=True)` resolves and caches a workspace and ensures the schema.
`corpus` is the backend database name (tenancy is the product's concern); `reset=True` drops and recreates it and
bypasses the cache. A corpus that does not exist is created, and the creation is logged -- that is how a new corpus
(a new tenant) is provisioned. Pass `create=False` wherever the corpus must already exist (a query service, an
override name, an eval reading an existing graph): a missing database then raises `LookupError` naming the
databases that exist, instead of opening an empty graph (PS-27). Opening a cached corpus with a different config returns a new handle that replaces the cached one, so a
configuration change takes effect without a restart ([`workspaces.md`](workspaces.md)).

### `StoreConfig`

| field | type | default | meaning |
|---|---|---|---|
| `host` | `str` | — | store host |
| `port` | `str` | — | store port (ArcadeDB HTTP: `"2480"`) |
| `user` | `str` | — | user |
| `password` | `str` | — | password |
| `backend` | `str` | `"arcadedb"` | store implementation (only `arcadedb` today) |
| `protocol` | `str` | `"http"` | `http` locally; `https` for a remote/Modal store |
| `conflict_attempts` | `int \| None` | `None` | attempts per write when ArcadeDB reports a write conflict (`None`: `ARCADEDB_CONFLICT_ATTEMPTS`, else 20) |
| `conflict_backoff_cap_s` | `float \| None` | `None` | the longest wait between those attempts, in seconds (`None`: `ARCADEDB_CONFLICT_BACKOFF_CAP_S`, else 2) |

Concurrent writers that touch the same page get a write conflict; the store retries the write (the failed
transaction is rolled back whole) with a doubling wait from 10 ms up to the cap. Two writers creating the same new
node by `kg_write` get a duplicate key instead, which is retried the same way. A write that is still conflicting
after the last attempt raises, about 25 s after the first one with the defaults. Raise the budget when more than
eight documents write into one graph at once.

`StoreConfig.from_env()` builds one from `ARCADEDB_HOST` (default `localhost`), `ARCADEDB_PORT` (required: no
default, so an unset variable cannot reach another instance on the machine),
`ARCADEDB_USER` (`root`), `ARCADEDB_PASSWORD` (required) and `ARCADEDB_PROTOCOL` (`http`), for a standalone
entrypoint (a script, an MCP server) that opens a workspace without its own config.

### `EngineOptions` / `IngestOptions` / pack options

`EngineOptions.ingest` (an `IngestOptions`) holds the engine's generic ingest knobs; `EngineOptions.packs` holds each
domain pack's own options object, keyed by the pack's name (ING-8d). The engine passes `packs` through untouched; a
pack reads its entry and falls back to its defaults when it is absent.

| `IngestOptions` field | type | env fallback | meaning |
|---|---|---|---|
| `tuning` | `IngestionTuning` | — | the structural thresholds of the generic ingestion hooks (unit size cap, record-table rule, identifier rule, extraction and document concurrency). `build_ingestion` uses its own `tuning=` argument, else this, else the defaults. Tune it from `evaluate_ingestion` runs on your own samples. |

The reference contracts pack reads `EngineOptions.packs["contracts"]`, a `ContractIngestOptions`
(`rag_wright.packs.contracts.options`); any other type under `"contracts"` raises a `TypeError`. Every field defaults
to `None` = the pack's env/default:

| `ContractIngestOptions` field | type | env fallback | meaning |
|---|---|---|---|
| `classify_concurrency` | `int` | `CLASSIFY_CONCURRENCY` | function-classify parallelism |
| `clause_concurrency` | `int` | `CLAUSE_CONCURRENCY` (default 8) | clause-extraction parallelism |
| `affiliations` | `bool` | `RAG_INGEST_AFFILIATIONS` (default on; `0` turns it off) | run affiliation extraction |
| `function_classifier` | `str` | `RAG_FUNCTION_CLASSIFIER` | `"setfit"` (default, the trained SetFit ensemble) \| `"llm"` |

```python
from rag_wright.api import EngineConfig, EngineOptions
from rag_wright.packs.contracts.options import ContractIngestOptions

cfg = EngineConfig(store=..., options=EngineOptions(packs={"contracts": ContractIngestOptions(clause_concurrency=8)}))
```

## Models and the model-profile seam

Models are chosen by **role** (`ModelRole`) and resolved to a concrete model by a **profile** keyed by model id —
never a hardcoded provider flag. Override a role per workspace via `EngineConfig.models`, or globally via env.

**Per workspace.** A role resolves to the active workspace's `EngineConfig.models` entry first, then
`RAG_MODEL_<ROLE>`, then `RAG_MODEL_ALL`, then the default. Every engine call that takes a workspace (ingestion
through `aingest`, the `invoke_*` / `ainvoke_*` calls and the MCP tools built on them, `agenerate_answer`,
`ajudge_spans`) runs under that workspace's models, and concurrent calls for different workspaces each see their
own. Wrap a call that takes no workspace in `with use_workspace_models(ws):`, for example `parse_document_bytes`
(its OCR escalation uses `VISION_OCR`) or a `default_chunk_discoverer` run. Not per workspace, set once for the
process: the serving backend and its endpoints (`RAG_SERVING`, `VLLM_BASE_URL`, `OPENROUTER_*`), the decision
model's profile (`RAG_DECISION_MODEL`; a call can name one in the `jev_decision` input `model`), the call timeouts,
the trained classifier weights (`RAG_MODELS_DIR`), and the reference pack's graph-extraction model
(`RAG_GRAPH_EXTRACT_MODEL`) and standalone MCP servers, which resolve their models from the environment when they
start. [`workspaces.md`](workspaces.md) has the full picture: what applies per workspace, per call and per process,
and how to manage workspaces.

- **Serving backend** — `RAG_SERVING` selects `openrouter` (default) or `vllm` (self-hosted). For vLLM set
  `VLLM_BASE_URL` and `VLLM_API_KEY`; for OpenRouter set `OPENROUTER_API_KEY` (optionally `OPENROUTER_PROVIDER`, a
  comma-separated provider list, with `OPENROUTER_ALLOW_FALLBACKS` to allow routing beyond it; the contracts pack's
  docling-graph extraction reads its own `OPENROUTER_PROVIDER_ORDER` / `OPENROUTER_SORT`).
- **Roles** (`ModelRole`): `STRUCTURED_REASONING` (extraction/grading/synthesis), `STRUCTURED_REASONING_SECONDARY`
  (the same call class, a selectable fallback), `GENERAL` (reasoning/generation/vision, the local-deployment
  default), `SUMMARIZATION` (chunking/summarization),
  `FUNCTION_CLASSIFY`, `VISION_OCR` (the scanned-page OCR escalation; must be a vision model). Every role
  defaults to the one product LLM (Qwen3.8-27B, profile `qwen3.8-27b-modal-or`, which accepts images), so a
  deployment serves a single model; OCR resolves its endpoint and flags through the same profile as every other
  call. Override one role with `RAG_MODEL_<ROLE>` (e.g. `RAG_MODEL_VISION_OCR`, `RAG_MODEL_GENERAL`), or every
  role at once with `RAG_MODEL_ALL`; the role-specific variable wins.
- **Blank PDF pages** are never sent to `VISION_OCR` (0.13.0, PS-46): a page with no ink has nothing to read, and a
  vision model asked to transcribe one invents a page. A parse cached by an earlier engine with `VISION_OCR`
  configured may still hold such text: `find_blank_pages_with_text(cache_dir, sources)` lists every page that is
  blank in the source PDF but has text in its cached parse (files embedded in a parsed package are found in the
  cache without being passed). Delete each finding's `cache_files`, then re-ingest the document.
- **Structured output** is client-side tag-parse (ADR-0045); any provider flags live in the profile.
- **A self-hosted Qwen server**: see [A self-hosted model server](#a-self-hosted-model-server-qwen-on-modal) below.
- **Decision models** (e.g. Jev) are reached through a `DecisionModelProfile` (default `jev-1.14`, ADR-0147;
  `RAG_DECISION_MODEL` only overrides which profile). The reference contract pipeline uses the decision model
  whenever its key (`OPENROUTER_API_KEY`) is set **and** the `jev_decision` capability is registered
  (`load_reference_pack()` registers it): for the uncertain provision boundaries, the extraction judge, and the
  numeric/open property values, so there is no per-provision LLM call. Without either, those steps fall back
  (deterministic boundaries; the LLM judge and residual call). `RAG_SEMANTIC_JUDGE=llm` / `RAG_RESIDUAL_EXTRACTOR=llm`
  switch the judge / the residual values back to the LLM.

### An agent's chat model

A product's agents (Deep Agents or LangGraph) get the model they reason with from the engine, by model id, so the
product names no model, vendor or vendor flag in code:

```python
from deepagents import create_deep_agent
from rag_wright.api import agent_chat_model, measure_usage

model = agent_chat_model("qwen3.8-27b-modal-or", max_retries=0)  # None: the GENERAL role's model
agent = create_deep_agent(model=model, tools=[...])
with measure_usage() as usage:
    await agent.ainvoke({"messages": [{"role": "user", "content": "..."}]})
```

The profile decides the backend, endpoint, key and served id, and its `agent_extra_body` carries the agent turn's
reasoning flag in the backend's own spelling (OpenRouter's `reasoning`, vLLM's `chat_template_kwargs`). Its
`forced_tool_choice` says whether the model is measured to honour a forced tool choice, which lets the agent harness
force the one tool its router chose (False unless measured; `profile_for(model_id)` reads a profile). Every call
the model makes, including a subagent's, a streamed one and a tool-bound one, is recorded into the active
`measure_usage()` scopes with the provider's real per-call cost, and traced as one Langfuse generation when tracing
is on. Other keyword arguments are the chat model's own settings (`timeout`, `max_retries`, `max_tokens`,
`callbacks`); an agent harness that retries in its middleware passes `max_retries=0`. A caller that emits its own
Langfuse generations passes `trace=False`: the call is still metered, and traced once, by the caller. Such a caller
uses the same switch and client as the engine through `tracing_on()`, `trace_level()`, `start_generation(...)` /
`finish_generation(...)` and `flush_tracing()` on `rag_wright.api`.

## The agent harness (`rag_wright.harness`)

The engine's third public tier (ADR-0139) is the agent harness substrate a product builds its agent on: a
chat-manager tier, an orchestrator and dispatched workers on Deep Agents, with the error levels and deadlines,
retries, interrupts and resume, memory, metering and run grading. The product declares an `AgentDefinition` (its
`ToolSurface`, planning split, workers, a context type satisfying `RunScope`, retry set, model id and `AgentPrompts`)
and runs it with `start_run` / `resume_run` / `stream_run`; it passes its own checkpointer and memory store. The
design reference, with every field a product declares, is [`harness.md`](harness.md); the generated
signatures are `docs/api/harness.md`, and the `building-an-agent-harness` skill is the practice behind it.

Its configuration is the engine's: the model by engine profile id (the definition's `model_id_for`), tracing by
`RAG_TRACE_LEVEL` and the Langfuse keys (each agent turn is one generation, labelled `agent-llm`, grouped under the
run id), and one switch of its own:

| Variable | Default | Effect |
|---|---|---|
| `RAG_QUESTION_ENCODER` | on | `off` stops the harness from embedding tool questions to recognise a repeated ask (it then runs every call); the encoder is `query_embedder()`, built once per process |

## A self-hosted model server (Qwen on Modal)

By default every role uses Qwen3.8-27B through OpenRouter. A product can instead run its own Qwen server on Modal,
deployed from the engine, and use it like any other model. The server's setup is the locked one from the
`qwen-vllm-modal` skill (ADR-0110: FP8 weights and KV cache on one A100-80GB, 16K context); you choose only its name
and its concurrency target.

**One-time setup.**

```sh
uv add 'rag-wright[modal]'      # Modal is an optional extra
uv run modal token new          # log in to Modal once per machine
```

and put the server's API key in your `.env` (any secret string; the server is deployed with it and every call
sends it): `VLLM_API_KEY=<a long random string>`. There is no default key: Modal's web endpoint is public, so this key
is the only thing between the internet and a billing A100. Deploying (through the engine or the skill's raw
`modal deploy` command) and calling the server both refuse to run without it.

**Deploy, then use it like any model.**

```python
from rag_wright.api import (EngineConfig, ModelServerSpec, StoreConfig, adeploy_model_server, open_workspace,
                            stop_model_server)

spec = ModelServerSpec(name="acme-qwen", max_num_seqs=32)   # name = the Modal app (and URL); 32 = concurrency target
server = await adeploy_model_server(spec)                    # deploys, waits for /health, prints progress

ws = open_workspace(EngineConfig(store=StoreConfig.from_env(), models={"general": server.model_id,
                                                                        "structured_reasoning": server.model_id}),
                    corpus="acme")
# every engine call for this workspace that uses those roles now runs on the server
```

`server.model_id` (here `qwen3.8-27b-modal@acme-qwen`) is an ordinary model id: put it in `EngineConfig.models`
for the roles it should serve, or pass it as a `model=` argument. Its profile carries the server's own endpoint and
the Qwen thinking settings, so no `VLLM_BASE_URL` is needed, and two servers (one per tenant, say) are just two
model ids in two workspaces' configs.

**Another model.** The server is model-neutral: a spec names the weights, the GPU and the model profile the server
is called with, registered first. The registered id is then `<profile>@<name>`:

```python
from rag_wright.api import ModelProfile, ModelServerSpec, adeploy_model_server, register_model_profile

register_model_profile(ModelProfile(model_id="acme-small-vllm", backend="vllm",
                                    structured_method="json_schema"))   # served name and endpoint come from the spec
spec = ModelServerSpec(name="acme-small", max_num_seqs=8, profile="acme-small-vllm", model="acme/small-fp8",
                       served_name="acme/small", gpu="L4:1", kv_cache_dtype="auto", max_len=8192, gpu_util=0.90,
                       tool_parser="", reasoning_parser="", host_memory_mb=32768)
server = await adeploy_model_server(spec)   # server.model_id == "acme-small-vllm@acme-small"
```

Sizing a model to a GPU, the profile and the parsers are in the `deploying-on-modal-for-engine-products` skill's
[model-server recipe](../src/rag_wright/.agents/skills/deploying-on-modal-for-engine-products/resources/model-server.md).

**In a service.** Deploy from one place (a startup job or an operator script). Every other process reconnects
without redeploying, which only looks up the server and registers its model id:

```python
from rag_wright.api import amodel_server, await_model_server

server = await amodel_server(ModelServerSpec(name="acme-qwen", max_num_seqs=32))   # same spec as the deploy
await await_model_server(server, timeout_s=600)   # at once if it is up; through a cold start if it scaled down
```

`amodel_server` raises `ModelServerNotDeployed` (a `RuntimeError`) when no server has that name. Choose
`await_model_server`'s `timeout_s` for your startup: the default (1500 s) covers the worst cold start, but it also
holds a service's startup that long when the server is down. Pick what your orchestrator tolerates, and on
`TimeoutError` either fail the readiness check (the orchestrator retries) or start without the server and fall back
to a provider-served model id for those roles.

**Looking without waking it.** `await amodel_server_status(spec)` reports `deployed`, `running` (a container is up,
so the GPU is billing) and `weights_cached` from Modal's records, without sending the server a request: any request
to a scaled-down server starts a cold start, and any request to a running one restarts its idle window (a status poll
each minute once kept an idle L4 up and billing indefinitely). `healthy` is `False` when nothing runs and, for a
running server, `None` unless you pass `check_health=True`, which asks `/health` once; to wait until it is ready, use
`await_model_server`. `weights_cached` is what decides a deploy's cost: the weights
live in the Modal Volume `rw-hf-cache` (the vLLM compile cache in `rw-vllm-serve-compile-cache`), and stay there when
the app is stopped, so an empty `modal app list` does not mean a cold cache. With the weights cached, a deploy is a
short image build and a cold start; without them, it also downloads about 31 GB. `astop_model_server` is
`stop_model_server` for async code.

**Concurrency: the engine's fan-out multiplies with yours.** `max_num_seqs` is the most requests the server batches
at once; requests above it queue, and under load queued reasoning calls time out and retry. Count everything that
can call the server at the same moment:

- `build_ingestion`'s `aingest` runs up to `min(document_concurrency, documents) x extract_concurrency` extractor
  calls at once (`IngestionTuning`, defaults 2 x 8 = 16), per `aingest` call. Two `aingest` runs in parallel are 32.
- The reference contracts pack runs `CLAUSE_CONCURRENCY` (default 8) extractions per document (Jev calls by default;
  Qwen calls only when Qwen is its extraction model), capped process-wide by `RAG_EXTRACT_WORKERS` (default 32).
- Plus your own concurrent queries and answers.

The server's profile carries its ceiling (`max_concurrency`, set from `max_num_seqs`), and `aingest` warns before it
starts (a `RuntimeWarning` and an `[ingest] warning:` progress line) when its own peak can exceed the ceiling of a
model the workspace resolves. It cannot see your other parallel runs: keep their sum below `max_num_seqs`.

**What to know before you rely on it.**

- **Cold start.** After 10 idle minutes Modal scales the container to zero (no GPU billing) but keeps the app
  deployed; the next request waits through a cold start, so call `await_model_server` before sending traffic. The
  server is restored from a Modal GPU memory snapshot (ADR-0132): a restore is ready about 13 s after its container
  starts (67 s end to end in the live run, including getting a container). Modal decides per container whether to
  restore or to boot in full and build a new snapshot (4 to 9 minutes): it builds several after a deploy (four in a
  row in the live run, one of them after a GPU preemption), and now and then another later. Redeploying a server
  keeps its snapshots; stopping it discards them. So a scaled-down server usually answers in seconds but can make
  a request wait minutes; where that is not acceptable, keep the server busy or warm rather than relying on the
  snapshot.
- **Cost.** An A100 bills while a container runs. `stop_model_server("acme-qwen")` removes the app entirely, and its
  snapshots with it; deploy again to bring it back (and pay the snapshot-building boots again).
- **Timeouts.** Reasoning-on structured calls under full load can take about a minute; raise
  `RAG_STRUCTURED_TIMEOUT_S` (default 60) for bulk work, or calls time out and retry. The total time for one call,
  across its retries, follows that setting (three tries plus backoff, never under 180 s); set
  `RAG_MODEL_DEADLINE_S` to choose it yourself. A call that runs past it raises `ModelCallTimeout`: count it as a
  failed call, not as an answer.
- **Reasoning loops.** A thinking model now and then reasons in circles. Its profile caps a structured call's
  output (`ModelProfile.structured_max_tokens`, 8,192 on the thinking Qwen profiles), so a loop ends as a failed
  parse that the seam retries; a prompt too long to leave room for the cap is sent again without it. A caller's
  own `max_tokens` takes precedence. Keep temperature 0: Qwen's recommended sampling did not remove loops (ADR-0133).
- **Process-wide.** A registered server model id is known to the whole process, like every model profile; after a
  restart, call `amodel_server` again.

**A runnable example.** `examples/model_server.py` does all of this through `rag_wright.api`: `deploy` reports the
status, brings a server up, asks one question on it through a workspace, checks the call was metered on the
server's model id, then stops it and confirms it is gone; `reconnect` is the service-process path (look up, wait
with a startup timeout, ask, leave it running).

The `qwen-vllm-modal` skill has the operational detail (the image fixes, serving gotchas, the manual `modal deploy`
command) and ADR-0130 the design.

## Environment variables (reference)

Prefer config; use env for secrets and for non-API callers. The common ones the engine reads:

| variable | purpose |
|---|---|
| `ARCADEDB_HOST` / `ARCADEDB_PORT` / `ARCADEDB_USER` / `ARCADEDB_PASSWORD` / `ARCADEDB_DATABASE` / `ARCADEDB_PROTOCOL` | store connection: `StoreConfig.from_env()` reads them (and the scripts do); `open_workspace` itself reads only the `StoreConfig` it is given |
| `ARCADEDB_CONFLICT_ATTEMPTS` / `ARCADEDB_CONFLICT_BACKOFF_CAP_S` | the write-conflict retry budget when `StoreConfig.conflict_attempts` / `conflict_backoff_cap_s` are unset |
| `OPENROUTER_API_KEY` / `OPENROUTER_BASE_URL` / `OPENROUTER_PROVIDER` / `OPENROUTER_ALLOW_FALLBACKS` | OpenRouter access + provider routing (`OPENROUTER_SORT` / `OPENROUTER_PROVIDER_ORDER`: the contracts pack's docling-graph extraction only) |
| `RAG_SERVING` / `VLLM_BASE_URL` / `VLLM_API_KEY` / `STACK_URL` | serving backend (openrouter \| vllm) + self-hosted endpoint |
| `RAG_MODEL_<ROLE>` (e.g. `RAG_MODEL_GENERAL`, `RAG_MODEL_VISION_OCR`) / `RAG_MODEL_ALL` / `RAG_GRAPH_EXTRACT_MODEL` / `RAG_DECISION_MODEL` | model overrides (one role / all roles / graph extraction / decision-model profile) |
| `RAG_SEMANTIC_JUDGE` / `RAG_RESIDUAL_EXTRACTOR` | set to `llm` to move the reference pipeline's extraction judge / residual property values off the decision model |
| `CLASSIFY_CONCURRENCY` / `CLAUSE_CONCURRENCY` / `RAG_INGEST_AFFILIATIONS` / `RAG_FUNCTION_CLASSIFIER` | contracts-pack ingest knobs (mirror `ContractIngestOptions`) |
| `RAG_INGEST_LIST_MODEL` / `RAG_INGEST_CLAUSE_SAMPLES` / `RAG_INGEST_CLAUSE_EXTRACTOR` | read only by the contracts pack's legacy tag-parse clause extractor, which the default pipeline does not use (it is classifier-first); its second list model runs only when `RAG_INGEST_LIST_MODEL` names one (no default model) |
| `RAG_STRUCTURED_TIMEOUT_S` / `RAG_JEV_TIMEOUT_S` / `RAG_JUDGE_TIMEOUT_S` / `RAG_RELEVANCE_TIMEOUT_S` | call timeouts (raise for reasoning-ON bulk work) |
| `RAG_MODEL_DEADLINE_S` | total wall-clock limit for one model call across its retries (default: follows `RAG_STRUCTURED_TIMEOUT_S`, never under 180 s) |
| `RAG_SPACY_MODEL` | the spaCy model name for the optional NER extra |
| `RAG_MODELS_DIR` | the models root every trained classifier loads its weights from (default: the engine checkout's `data/models` when it exists, else `./data/models`); fill it with `scripts/fetch_reference_models.py` for the reference pack |
| `EMBED_DEVICE` / `DOCLING_DEVICE` / `RAG_SETFIT_DEVICE` | where the local models run. Unset: CUDA when present; on Apple Silicon the BGE embedder and reranker (`EMBED_DEVICE`) run on Metal under one process lock and Docling and the classifiers on CPU, because Metal is not safe for concurrent use (PS-55, `docs/workspaces.md`). An explicit value, `mps` included, always wins |
| `RAG_SETFIT_CLAUSE_DIR` / `RAG_SETFIT_THRESHOLD` / `RAG_SETFIT_TOPK` | classifier fleet knobs (`RAG_SETFIT_CLAUSE_DIR` overrides `<models root>/setfit_clause`) |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_HOST` / `RAG_TRACE_LEVEL` | observability (Langfuse tracing; see [`OBSERVABILITY.md`](OBSERVABILITY.md)) |
| `RAG_EVAL_BACKEND` | `local` (default) or `langfuse`: where `arun_eval` runs when its `langfuse` argument is not given. `langfuse` needs the Langfuse keys and a gold set with `local_only=False`; a `local_only` gold set is refused before anything is sent |

Secrets belong only in a gitignored `.env`. See [`installation.md`](installation.md) for the minimal set and
[`concepts.md`](concepts.md) for the seams in context.
