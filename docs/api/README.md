# API reference — `rag_wright.api`

> **Generated** from the live `rag_wright.api.__all__` by `scripts/build_api_docs.py` — do not edit by hand. Regenerate with `bash scripts/build_api_docs.sh`; the test suite fails if it drifts (`tests/arch/test_api_docs_current.py`). The whole public surface is imported from `rag_wright.api`.

## Types

### `EngineConfig(store: 'StoreConfig', models: 'dict[str, str]' = <factory>, embeddings: 'dict[str, str]' = <factory>, options: 'EngineOptions' = <factory>, pack: 'Optional[str]' = None) -> None`

The product's view of the engine: the store connection, chosen models (`models`: `ModelRole` value -> model alias), the embedding profile, the `options` catalog (generic `ingest` knobs + each pack's options under `packs`), and `pack`: the path to the domain pack `.ttl` whose KG types `open_workspace` creates (None = only the neutral engine types: Chunk, Entity, Relationship, Mentions, Span, Document, EmbeddedIn, AttachedTo). Defaults just work; override only to trade quality/cost/latency. Implementation details (ArcadeDB, BGE) never cross this boundary.

### `StoreConfig(host: 'str', port: 'str', user: 'str', password: 'str', backend: 'str' = 'arcadedb', protocol: 'str' = 'http', conflict_attempts: 'Optional[int]' = None, conflict_backoff_cap_s: 'Optional[float]' = None) -> None`

How to reach the KG/retrieval store. `backend` selects the implementation (only `arcadedb` today; a new backend -- e.g. Neo4j -- is added here, invisibly to the product).

### `EngineOptions(ingest: 'IngestOptions' = <factory>, packs: 'Mapping[str, Any]' = <factory>) -> None`

The engine's options catalog: the generic ingest knobs, plus `packs` -- each domain pack's own options object keyed by the pack's name, e.g. `packs={"incidents": IncidentOptions(...)}` for a pack named `incidents`. The engine passes `packs` through untouched; a pack reads its entry and falls back to its defaults when absent.

### `IngestOptions(tuning: 'Optional[IngestionTuning]' = None) -> None`

The engine's generic ingest knobs, settable through config instead of environment variables (EP-API-4a). Only engine mechanism lives here; a domain pack's own knobs travel in `EngineOptions.packs`.

### `WorkspaceHandle(store: 'Any', config: 'EngineConfig', corpus: 'str') -> 'None'`

An opaque handle to a resolved engine workspace. Public surface: `model_id(role)` and the read-only `config` (a pack reads its options from `config.options.packs`) and `embedder`. The resolved store is engine-internal (`_store`); pack code reaches it with `pack_store(ws, cls)`.

#### `WorkspaceHandle.model_id(self, role: 'ModelRole') -> 'str'`

Resolve a model role to its id: the `EngineConfig.models` override wins, else the profile default.

### `ModelServerSpec(max_num_seqs: 'int', name: 'str' = 'rw-qwen3-modal', model: 'str' = 'Qwen/Qwen3.8-27B-FP8', kv_cache_dtype: 'str' = 'fp8', served_name: 'str' = 'Qwen/Qwen3.8-27B', gpu: 'str' = 'A100-80GB:1', tensor_parallel: 'int' = 1, max_len: 'int' = 16384, gpu_util: 'float' = 0.95, tool_parser: 'str' = 'hermes', reasoning_parser: 'str' = 'qwen3', image_builder_version: 'str' = '2025.06', api_key_env: 'str' = 'VLLM_API_KEY', profile: 'str' = 'qwen3.8-27b-modal', host_memory_mb: 'int' = 65536) -> None`

One self-hosted vLLM server on Modal. The defaults are the locked Qwen setup of the `qwen-vllm-modal` skill (ADR-0110, Config B): FP8 weights + FP8 KV cache, one A100-80GB, tensor parallel 1, 16K context, 0.95 GPU memory, served as `Qwen/Qwen3.8-27B` with the hermes tool parser and the qwen3 reasoning parser, image builder 2025.06. `max_num_seqs` has no default: ADR-0110 sets it to the real concurrency target (keep client concurrency below it). `name` is the Modal app name, and so the server's URL. `api_key_env` names the environment variable that holds the server's API key. `profile` is the registered model profile the server is called with (its structured-output method and per-call settings, copied into the server's own profile): another model needs its own, registered with `register_model_profile`, and its parsers set (`""` turns one off). `host_memory_mb` is the container's host RAM: the sleeping weights live there and in the snapshot (~29 GiB for the 27B), so size it to the model.

#### `ModelServerSpec.deploy_env(self) -> 'dict[str, str]'`

The deploy command's settings, as the skill's documented command passes them.

### `ModelServer(name: 'str', root: 'str', base_url: 'str', model_id: 'str', served_model_id: 'str', api_key_env: 'str') -> None`

A deployed server: `model_id` is the model id to use (in `EngineConfig.models` or a `model=` argument); `base_url` is its OpenAI-compatible endpoint; `root` is its URL (for `/health`).

### `ModelServerNotDeployed(name: 'str')`

No deployed model server has this name (never deployed, or stopped).

### `ModelServerStatus(name: 'str', deployed: 'bool', running: 'bool', healthy: 'Optional[bool]', weights_cached: 'bool') -> None`

What `amodel_server_status` found. `deployed`: the Modal app exists. `running`: a container is up (the GPU is billing); False when scaled to zero after idling. `healthy`: False when nothing runs; for a running container, `None` unless `check_health=True`, then whether it answers `/health` (False while it starts). `weights_cached`: the spec's model weights are in the weights Volume, so a deploy or cold start skips the download (an empty `modal app list` says nothing about this).

### `DecisionModelProfile(*, model_id: str, served_model_id: Optional[str] = None, endpoint: str = 'https://openrouter.ai/api/alpha/decisions', api_key_env: str = 'OPENROUTER_API_KEY', timeout_s: float = 60.0, op_threshold: float = 0.5, multilabel_threshold: float = 0.6, fallback: Optional[str] = None, price: Optional[rag_wright.models.profiles.ModelPrice] = None) -> None`

How to reach a typed-DECISION model (TypeSafe Jev, or an on-prem Laya decisions server). This is a DIFFERENT API surface from `ModelProfile`: a decision model POSTs a `state` + typed `questions` to a Decisions endpoint and returns calibrated typed answers (`noul`/`choice`/`score`), not chat completions -- so it needs its own profile shape (endpoint + served id + key env + default thresholds), not the structured-output fields.

Keyed by model id so swapping `jev-1.13` -> `jev-latest`, or Jev -> an on-prem Laya decisions endpoint, is a config change, not a code edit (the Laya fallback, ADR-0119). The capability (`capabilities/jev_decision.py`) reads this; the model id is never hardcoded in capability/node code (the model-neutrality rule).

### `ModelProfile(*, model_id: str, structured_method: Literal['function_calling', 'json_mode', 'json_schema'] = 'function_calling', client_side_structured: bool = False, structured_extra_body: Optional[dict[str, Any]] = None, text_extra_body: Optional[dict[str, Any]] = None, agent_extra_body: Optional[dict[str, Any]] = None, forced_tool_choice: bool = False, agent_call_timeout_s: Annotated[Optional[float], Gt(gt=0)] = None, code_modes: frozenset[str] = frozenset({'react'}), structured_max_tokens: Optional[int] = None, extra_body: Optional[dict[str, Any]] = None, backend: Optional[Literal['openrouter', 'vllm', 'ollama']] = None, served_model_id: Optional[str] = None, base_url: Optional[str] = None, base_url_env: Optional[str] = None, api_key_env: Optional[str] = None, max_concurrency: Optional[int] = None, price: Optional[rag_wright.models.profiles.ModelPrice] = None, context_tokens: Optional[int] = None, input_kinds: Optional[frozenset[str]] = None) -> None`

How a given model id must be driven for a forced structured-output call.

#### `ModelProfile.expected_cost(self, input_tokens: 'int', output_tokens: 'int', *, cached_input_tokens: 'int' = 0) -> 'Optional[float]'`

What a call of this size is expected to cost in US dollars, or `None` when the price is unknown. `cached_input_tokens` are part of `input_tokens`.

### `ModelPrice(*, input: float, output: float, cached_input: Optional[float] = None, as_of: str) -> None`

What a model is expected to cost, in US dollars per million tokens: the price its maker charges.

For planning, never for what was spent: a call's real cost is the one its provider reports (`cost_usd`). One model can be sold at very different prices (DeepSeek V4.1 Flash: $0.01 to $0.90 for input over some 60 providers on 2026-12-24), so this bounds a call only where the profile's routing carries it as a ceiling (OpenRouter's `provider.max_price`).

#### `ModelPrice.cost(self, input_tokens: 'int', output_tokens: 'int', *, cached_input_tokens: 'int' = 0) -> 'float'`

A call of this size, in US dollars. `cached_input_tokens` are part of `input_tokens`.

### `FileTrajectories(folder: 'str | Path') -> 'None'`

A `TrajectoryStore` in a folder, for one server or several that share a disk.

A run is `<folder>/<scope>/@runs/<run id>/events.atif-e.jsonl`, an ATIF v2.0 events file, with its images and long texts under `blobs/` beside it. Only the owner may read them.

#### `FileTrajectories.folder(self, scope: 'tuple[str, ...]', run_id: 'str | None' = None) -> 'Path'`

The folder of a run, or of a scope.

#### `FileTrajectories.read(self, scope: 'tuple[str, ...]', run_id: 'str') -> 'Iterator[dict[str, Any]]'`

_(no docstring)_

#### `FileTrajectories.append(self, scope: 'tuple[str, ...]', run_id: 'str', record: 'dict[str, Any]') -> 'None'`

_(no docstring)_

#### `FileTrajectories.keep(self, scope: 'tuple[str, ...]', run_id: 'str', digest: 'str', data: 'bytes') -> 'str'`

_(no docstring)_

#### `FileTrajectories.kept(self, scope: 'tuple[str, ...]', run_id: 'str', digest: 'str') -> 'bytes'`

_(no docstring)_

#### `FileTrajectories.flush(self, scope: 'tuple[str, ...]', run_id: 'str') -> 'None'`

Nothing to do: a record is in its file when `append` returns.

#### `FileTrajectories.judged(self, scope: 'tuple[str, ...]', *, passed: 'bool', limit: 'int') -> 'list[tuple[tuple[str, ...], str]]'`

Reads the runs' files, newest first, until it has enough: for a great many, `PostgresTrajectories`.

#### `FileTrajectories.delete(self, scope: 'tuple[str, ...]', run_id: 'str | None' = None) -> 'None'`

_(no docstring)_

### `PostgresTrajectories(url: 'str', *, schema: 'str' = 'rag_wright_trajectories', blobs: 'TrajectoryStore | None' = None, batch_s: 'float' = 0.25, give_up_s: 'float' = 30.0) -> 'None'`

A `TrajectoryStore` in PostgreSQL (the `rag-wright[postgres]` extra), shared by every server that names it.

`url` is a libpq connection string for an ordinary role that may read and write the tables of `schema`. `blobs` is another store for the images and long texts, such as `FileTrajectories` or a product's own over object storage; with none they are in the database.

#### `PostgresTrajectories.setup(self, *, role: 'str | None' = None) -> 'None'`

Create the schema and its tables, if they are not there, and give `role`, the one the product connects as, what it needs of them. Run it when deploying, on a store whose `url` names a role that may create a schema.

#### `PostgresTrajectories.read(self, scope: 'tuple[str, ...]', run_id: 'str') -> 'list[dict[str, Any]]'`

_(no docstring)_

#### `PostgresTrajectories.append(self, scope: 'tuple[str, ...]', run_id: 'str', record: 'dict[str, Any]') -> 'None'`

_(no docstring)_

#### `PostgresTrajectories.keep(self, scope: 'tuple[str, ...]', run_id: 'str', digest: 'str', data: 'bytes') -> 'str'`

_(no docstring)_

#### `PostgresTrajectories.kept(self, scope: 'tuple[str, ...]', run_id: 'str', digest: 'str') -> 'bytes'`

_(no docstring)_

#### `PostgresTrajectories.flush(self, scope: 'tuple[str, ...]', run_id: 'str') -> 'None'`

_(no docstring)_

#### `PostgresTrajectories.delete(self, scope: 'tuple[str, ...]', run_id: 'str | None' = None) -> 'None'`

_(no docstring)_

#### `PostgresTrajectories.runs(self, scope: 'tuple[str, ...]', *, status: 'str | None' = None, model: 'str | None' = None, text: 'str | None' = None, passed: 'bool | None' = None, since: 'datetime | None' = None, until: 'datetime | None' = None, limit: 'int' = 100) -> 'list[RunSummary]'`

The runs of `scope` and of the narrower scopes in it, newest first, that are all of what is asked: how they ended, a model they used, whether they were judged to have `passed`, when they started (from `since`, before `until`), and words said or used in one step of them (`text`, as a web search is written: `washed linen`, `"exact words"`, `-not`).

#### `PostgresTrajectories.judged(self, scope: 'tuple[str, ...]', *, passed: 'bool', limit: 'int') -> 'list[_Run]'`

_(no docstring)_

### `RunSummary(scope: 'tuple[str, ...]', run_id: 'str', agent: 'str | None', status: 'str | None', error: 'str | None', started: 'datetime', updated: 'datetime', models: 'list[str]', model_calls: 'int', tool_calls: 'int', errors: 'int', input_tokens: 'int', output_tokens: 'int', cost_usd: 'float', cross_tenant_use: 'bool', passed: 'bool | None') -> None`

What one run came to. Counts and cost are of the whole run, its workers and nested agents included.

### `SandboxProfile(name: 'str', provider: 'str' = 'modal', dockerfile: 'str | None' = None, python_packages: 'tuple[str, ...]' = (), cpu: 'float' = 1.0, memory_mb: 'int' = 1024, gpu: 'str | None' = None, network: "Literal['blocked'] | tuple[str, ...]" = 'blocked', timeout_s: 'int' = 600, idle_timeout_s: 'int' = 120, program_timeout_s: 'int' = 120, keep_across_pause: 'bool' = False, outputs: 'HostCopy | BucketMount | None' = None) -> None`

Everything about where code runs. Registered by name; a worker names only the profile.

### `HostCopy(store: 'str', prefix: 'str' = '') -> None`

Outputs copied out by the harness to a registered `OutputStore`, under `prefix/<run>/<worker>/`.

### `BucketMount(bucket: 'str', secret: 'str', endpoint_url: 'str | None' = None, key_prefix: 'str' = '', read_only: 'bool' = False) -> None`

A bucket mounted at `/outputs`, through the provider (S3, or GCS's S3-compatible endpoint with HMAC keys).

`secret` names a provider secret the product made (from its own `.env`), holding a key scoped to `key_prefix`.

### `ProviderCapabilities(gpu: 'bool', snapshot: 'bool', bucket_mount: 'bool') -> None`

What a provider can give a profile.

### `SandboxRun(exit_code: 'int', stdout: 'str', stderr: 'str', timed_out: 'bool' = False) -> None`

One command's result.

### `SnapshotGone`

The provider no longer has the snapshot a sandbox was to start from: it keeps one for a time, or it was removed.

### `SubQueries(model: 'Any', *, concurrency: 'int' = 8) -> 'None'`

`llm_query` and `llm_query_batch` over one model.

`model` is a chat model, or a function returning one, called the first time a sub-call is made.

#### `SubQueries.query(self, prompt: 'str', *, meter: 'Meter | None' = None) -> 'str'`

The model's answer to `prompt`, as text.

#### `SubQueries.batch(self, prompts: 'list[str]', *, meter: 'Meter | None' = None, progress: 'Callable[[int, int], Any] | None' = None) -> 'list[str]'`

The answer to each of `prompts`, in order, `concurrency` at a time.

#### `SubQueries.tools(self, *, meter: 'Meter | None' = None, progress: 'Callable[[int, int], Any] | None' = None) -> 'list[BaseTool]'`

`llm_query` and `llm_query_batch` as tools a program calls (`tools.llmQuery({prompt})` in QuickJS).

### `SubQueryRefused`

A sub-call its meter would not let be made (a budget spent). The program is told why.

### `ModelRole(*values)`

Which model does which job. The mapping to ids lives in config, not in capability code.

Members: `STRUCTURED_REASONING` (`'structured_reasoning'`), `STRUCTURED_REASONING_SECONDARY` (`'structured_reasoning_secondary'`), `GENERAL` (`'general'`), `SUMMARIZATION` (`'summarization'`), `FUNCTION_CLASSIFY` (`'function_classify'`), `VISION_OCR` (`'vision_ocr'`)

### `Discovered(slug: 'str', kind: 'str', description: 'str', representative_queries: 'tuple[str, ...]', score: 'float') -> None`

One ranked capability match from `discover` — enough for an agent to pick and invoke it by `slug`.

### `SpanHit(*, span_id: str, text: str, document_id: str, doc_start: Optional[int] = None, doc_end: Optional[int] = None, pages: list[int] = [], bbox: Optional[tuple[float, float, float, float]] = None, primary_tag: str = '', rank: int, found_by: tuple[str, ...]) -> None`

One cited span from `span_search`, best first. `found_by` says which legs found it: `"hybrid"` (the fused dense + sparse search) and/or `"dense"` (the dense floor). `bbox` is `(l, t, r, b)` or None.

### `KgNode(type: 'str', key_field: 'str', props: 'dict[str, object]') -> None`

A typed KG node to upsert (ADR-0117): `type` is the vertex type, `key_field` the identity field to upsert on, `props` the fields (including `key_field`) as DOMAIN-NATIVE values. The store encodes each prop by its pack-declared storage type -- the caller never serializes to the store's wire format.

### `KgEdge(type: 'str', from_type: 'str', from_key_field: 'str', from_key: 'object', to_type: 'str', to_key_field: 'str', to_key: 'object', props: 'dict[str, object]') -> None`

A typed KG edge to create between two nodes identified by (type, key_field, key). `props` are native values (edge properties are type-driven: edges declare no storage schema).

### `Range(gt: 'Optional[object]' = None, ge: 'Optional[object]' = None, lt: 'Optional[object]' = None, le: 'Optional[object]' = None) -> None`

A `where` value meaning a comparison, evaluated in the store (ER-1): `gt` (>), `ge` (>=), `lt` (<), `le` (<=), at most one lower and one upper bound, at least one bound. Bounds are scalars (numbers compare as numbers, strings lexically). Any number of fields may carry one, beside equality, membership and `NOT_NULL`, on every KG call that takes `where`: `where={"weight": Range(ge=180, le=220), "tensile": Range(gt=400)}`.

#### `Range.terms(self) -> 'list[tuple[str, object]]'`

`[(operator, bound), ...]`, lower bound first.

### `Contains(text: 'str', case_sensitive: 'bool' = False) -> None`

A `where` value meaning "this string field contains `text`", evaluated in the store. The match is literal (`%`, `_` and `?` are ordinary characters), case-insensitive unless `case_sensitive=True`, and a field with no value never matches. It composes with equality, membership, `NOT_NULL` and `Range` on every KG call that takes `where`: `where={"composition": Contains("UHMWPE"), "gsm": Range(ge=250, le=320)}`.

### `BlankPageText(*, source: str, pages: dict[int, str], cache_files: list[str]) -> None`

One cached parse with text on blank pages. `source` is the PDF's path (or the name given with its bytes), `pages` maps each blank page to the text the cached parse holds there, and `cache_files` are the cached parse(s) and their OCR sidecar: delete them, then re-ingest the document so it is parsed again.

### `EvidenceItem(*, chunk_id: str, text: str, confidence: Optional[str] = None, properties: Optional[list[dict]] = None) -> None`

One piece of grounding evidence: a chunk's text, its `chunk_id` (the citation), and — for a graph-derived fact — its confidence tag (surfaced to the generator, FR-S.4).

Engine issue 0011 / ADR-0064: an evidence item's typed properties ride OUT-OF-BAND here, NOT concatenated into `text`. `_evidence_block` renders only `text`, so the generator never sees the `dimension=value` schema tokens and cannot paraphrase them into prose ("the typed property <dimension>=..."). The structured facts stay available on this field for a caller that wants them (the product's UI chips); they are never fed to the model. This is the ADR-0054 treatment (a function label) applied to properties, but out-of-band rather than dropped, because the properties do real work elsewhere.

### `GeneratedAnswer(*, answer: str, citations: list[str], abstained: bool = False, answer_kind: Optional[rag_wright.capabilities.answer_generator.AnswerKind] = None) -> None`

The generated answer (FR-C.9): grounded text, the cited chunk_ids, whether it abstained, and its sufficiency `answer_kind` (PREC-1a). `abstained` is kept (backward-compat) and `answer_kind` is kept in sync: constructing with `abstained` alone derives the kind (ABSTAINED/ANSWERED); passing `answer_kind` (e.g. PARTIAL) wins and sets `abstained` accordingly. So no existing `abstained=`-only caller changes.

### `AnswerKind(*values)`

The sufficiency of a generated answer (PREC-1a): a first-class signal so an honest hedge is distinct from a confident over-answer, both in the contract the caller receives and in evaluation.

Members: `ANSWERED` (`'answered'`), `PARTIAL` (`'partial'`), `ABSTAINED` (`'abstained'`)

### `RelevanceVerdict(*, verdict: str, rationale: str = '', confidence: float = 0.0) -> None`

The raw structured output of one relevance judgement (the `span_relevance_judgment` SKILL's typed output). `verdict` is a loose string mapped to the closed `Relevance` vocab by the applying capability (unreadable -> uncertain, the conservative default).

### `Relevance(*values)`

The closed relevance vocab. `uncertain` is both a real judgement (ambiguous text) AND the conservative default when the judge could not be read (recall-safe: never a fabricated not_found).

Members: `RELEVANT` (`'relevant'`), `NOT_RELEVANT` (`'not_relevant'`), `UNCERTAIN` (`'uncertain'`)

### `Condition(*, category: str, value_condition: Optional[str] = None, question: Optional[str] = None) -> None`

The structured test a retrieved span is judged against (issue 0023). `category` is primary (the kind of passage searched for, in the domain's own terms); `value_condition` is a narrower test within it (often absent or shared across a multi-condition search); `question` is CONTEXT ONLY -- in a multi-condition search it belongs to all conditions at once, so it must not by itself make a span relevant.

### `Paywall(credits_per_usd: 'float', top_up_url: 'str', ledger: 'CreditLedger | None' = None, ledger_for: 'Callable[[Any], CreditLedger] | None' = None, account_for: 'Callable[[Any], str]' = _tenant) -> None`

How a server or a door charges priced calls (ADR-0162). The product's settings, with no engine defaults:

- `ledger` (one for every tenant) or `ledger_for(scope)` (each tenant's own, in its own database); - `credits_per_usd`: what one US dollar of metered cost is charged in credits; - `top_up_url`: where a caller who has run out buys more (its portal), said in every refusal; - `account_for(scope)`: the paying account, by default the tenant (`scope.scope[0]`).

A cost the providers did not report (`calls_without_cost`, a self-hosted model) is not charged in dollars: price such capabilities by their tokens (`input_per_1k`, `output_per_1k`) or `per_call`.

#### `Paywall.account_for(scope: 'Any') -> 'str'`

The paying account by default: the tenant, the first part of the run's scope (a `RunScope` or its tuple).

#### `Paywall.ledger_of(self, scope: 'Any') -> 'CreditLedger'`

_(no docstring)_

#### `Paywall.charge(self, pricing: 'Any', used: 'Any', *, starts: 'bool', ok: 'bool') -> 'int'`

What a call is charged: `per_call` when it starts a run and succeeds, plus, when metered, what it `used` (a `UsageRecord`) in credits -- its cost at `credits_per_usd` and its tokens at the price's rates, rounded up -- between `minimum` (on a start) and `maximum`.

### `PaymentRequired(refused: 'InsufficientCredits', top_up_url: 'str') -> 'None'`

A priced call refused because the paying account cannot cover what it may cost.

#### `PaymentRequired.as_data(self) -> 'dict[str, Any]'`

_(no docstring)_

### `InMemoryLedger() -> 'None'`

A `CreditLedger` in this process's memory: for tests and a single process.

#### `InMemoryLedger.balance(self, account: 'str') -> 'Balance'`

_(no docstring)_

#### `InMemoryLedger.grant(self, account: 'str', credits: 'int', *, key: 'str', detail: 'dict | None' = None) -> 'Balance'`

_(no docstring)_

#### `InMemoryLedger.hold(self, account: 'str', credits: 'int', *, key: 'str', run_id: 'str | None' = None) -> 'None'`

_(no docstring)_

#### `InMemoryLedger.settle(self, key: 'str', credits: 'int', *, run_id: 'str | None' = None, detail: 'dict | None' = None) -> 'int'`

_(no docstring)_

#### `InMemoryLedger.release(self, key: 'str') -> 'None'`

_(no docstring)_

#### `InMemoryLedger.history(self, account: 'str', *, limit: 'int' = 100) -> 'list[Entry]'`

_(no docstring)_

### `SqliteLedger(path: 'str | Path') -> 'None'`

A durable `CreditLedger` in one SQLite file. Each write is one `BEGIN IMMEDIATE` transaction, which takes the file's write lock before it reads, so ledgers in several processes sharing the file never overdraw.

#### `SqliteLedger.balance(self, account: 'str') -> 'Balance'`

_(no docstring)_

#### `SqliteLedger.grant(self, account: 'str', credits: 'int', *, key: 'str', detail: 'dict | None' = None) -> 'Balance'`

_(no docstring)_

#### `SqliteLedger.hold(self, account: 'str', credits: 'int', *, key: 'str', run_id: 'str | None' = None) -> 'None'`

_(no docstring)_

#### `SqliteLedger.settle(self, key: 'str', credits: 'int', *, run_id: 'str | None' = None, detail: 'dict | None' = None) -> 'int'`

_(no docstring)_

#### `SqliteLedger.release(self, key: 'str') -> 'None'`

_(no docstring)_

#### `SqliteLedger.history(self, account: 'str', *, limit: 'int' = 100) -> 'list[Entry]'`

_(no docstring)_

### `InsufficientCredits(account: 'str', available: 'int', needed: 'int') -> 'None'`

A hold the account's available credits cannot cover.

### `Balance(credits: 'int', held: 'int') -> None`

An account's credits: all it has, what open holds reserve, and what is left to hold.

### `Entry(account: 'str', kind: "Literal['grant', 'charge']", credits: 'int', key: 'str', at: 'datetime', run_id: 'str | None' = None, detail: 'dict[str, Any]' = <factory>) -> None`

One movement on an account: a grant, or a settled charge.

### `StripePurchases(api_key: 'str', webhook_secret: 'str', ledger: 'CreditLedger | None' = None, ledger_for: 'Callable[[str], CreditLedger] | None' = None, account_for: 'Callable[[Any], str | None]' = _reference, client: 'Any' = None) -> None`

The product's Stripe settings. `api_key` (a restricted `rk_test_`/`rk_live_` key: Checkout Sessions read) and `webhook_secret` (`whsec_`) come from the product's environment, never code. `ledger` (one for every tenant) or `ledger_for(account)` (each tenant's own); `account_for(session)` (the session as a dict) names the paying account, by default the session's `client_reference_id`.

#### `StripePurchases.account_for(session: 'Any') -> 'str | None'`

_(no docstring)_

#### `StripePurchases.fulfil(self, payload: 'bytes', signature: 'str | None') -> 'Purchase | None'`

Grant a paid Checkout Session's credits. Raises `stripe.SignatureVerificationError` on a payload Stripe did not sign (or that is not JSON), `PurchaseError` on one the settings cannot fulfil; returns None for an event that grants nothing.

### `Purchase(account: 'str', credits: 'int', session_id: 'str', balance: 'Balance') -> None`

Purchase(account: 'str', credits: 'int', session_id: 'str', balance: 'Balance')

### `PurchaseError`

A paid session the product's settings cannot turn into credits: no account, or a Price without `credits`.

### `UsageRecord(call_id: 'str', at: 'datetime', scope: 'tuple[str, ...]', caller: 'str | None', capability: 'str', run_id: 'str | None', nested: 'bool', outcome: 'str', wall_ms: 'float', model_calls: 'int', input_tokens: 'int', output_tokens: 'int', cost_usd: 'float', calls_without_cost: 'int', sandbox_seconds: 'float', by_model: 'dict[str, dict[str, Any]]' = <factory>, cached_input_tokens: 'int' = 0) -> None`

What one call, or one segment of an agent run, spent.

#### `UsageRecord.as_meta(self) -> 'dict[str, Any]'`

The record as JSON-ready data.

### `SpendCap(usd: 'float', per: "Literal['day', 'week', 'month']", model: 'str | None' = None, of: "Literal['deployment', 'tenant']" = 'deployment') -> None`

At most `usd` per `per`.

#### `SpendCap.covers(self, model: 'str') -> 'bool'`

_(no docstring)_

#### `SpendCap.since(self, today: 'date') -> 'date'`

The first day of the period `today` is in.

### `SpendLimits(caps: 'tuple[SpendCap, ...]', store: 'SpendStore', max_output_tokens: 'int' = 32000, lease_s: 'float' = 900.0, now: 'Callable[[], datetime]' = <factory>) -> None`

The caps of a deployment and where its spending is kept: one for all that should share them.

#### `SpendLimits.status(self, scope: 'Any') -> 'list[CapStatus]'`

Where each cap stands for this scope's tenant. Reads the store, so call it off the event loop.

### `InMemorySpend() -> 'None'`

One process's `SpendStore`, for tests: a restart forgets it.

#### `InMemorySpend.counted(self, cap: 'SpendCap', *, tenant: 'str', now: 'datetime') -> 'tuple[int, int]'`

_(no docstring)_

#### `InMemorySpend.hold(self, key: 'str', nano: 'int', *, tenant: 'str', model: 'str', caps: 'tuple[SpendCap, ...]', now: 'datetime', lease_s: 'float') -> 'tuple[SpendCap, int] | None'`

_(no docstring)_

#### `InMemorySpend.settle(self, key: 'str', nano: 'int') -> 'None'`

_(no docstring)_

### `SqliteSpend(path: 'str | Path') -> 'None'`

A durable `SpendStore` in one SQLite file, shared by the processes of one machine. Each write is one `BEGIN IMMEDIATE` transaction, which takes the file's write lock before it reads. Servers on several machines need a store in a database they share: implement `SpendStore` there.

#### `SqliteSpend.counted(self, cap: 'SpendCap', *, tenant: 'str', now: 'datetime') -> 'tuple[int, int]'`

_(no docstring)_

#### `SqliteSpend.hold(self, key: 'str', nano: 'int', *, tenant: 'str', model: 'str', caps: 'tuple[SpendCap, ...]', now: 'datetime', lease_s: 'float') -> 'tuple[SpendCap, int] | None'`

_(no docstring)_

#### `SqliteSpend.settle(self, key: 'str', nano: 'int') -> 'None'`

_(no docstring)_

### `SpendCapReached(cap: 'SpendCap', *, needed_usd: 'float', left_usd: 'float') -> 'None'`

A call that could pass a cap, so it was not sent. Its text names the cap and not what is left: a run passes it on to its reader, and what the deployment has left tells one tenant of the others. The figures are its fields.

### `CapStatus(cap: 'SpendCap', spent_usd: 'float', held_usd: 'float') -> None`

One cap and where it stands, in US dollars.

### `HtmlView(*, visibility: Annotated[list[Literal['model', 'app']], MinLen(min_length=1)] = <factory>, html: str | pathlib.Path, page: Optional[str] = None, csp: rag_wright.api.views.ViewCSP = <factory>, permissions: list[typing.Literal['camera', 'microphone', 'geolocation', 'clipboard_write']] = <factory>, prefers_border: Optional[bool] = None) -> None`

The product's own page for a tool: its HTML (or a path to it), its CSP and the permissions it asks for.

### `PrefabView(*, visibility: Annotated[list[Literal['model', 'app']], MinLen(min_length=1)] = <factory>, render: collections.abc.Callable[[typing.Any], typing.Any], text: Optional[collections.abc.Callable[[Any], str]] = None) -> None`

A tool's output rendered with Prefab: `render(output)` returns a Prefab component (or a `PrefabApp`); `text(output)` is the answer a host without views shows, and the model reads (default: the output as JSON).

### `ViewCSP(*, connect_domains: list[str] = <factory>, resource_domains: list[str] = <factory>, frame_domains: list[str] = <factory>, base_uri_domains: list[str] = <factory>) -> None`

The origins a view may reach; with none, the host blocks every network connection (the spec's default).

### `UsageTotals(calls: 'int' = 0, input_tokens: 'int' = 0, output_tokens: 'int' = 0, cost_usd: 'float' = 0.0, calls_without_cost: 'int' = 0, latency_ms_total: 'float' = 0.0, sandbox_seconds: 'float' = 0.0, by_model: 'dict[str, ModelUsage]' = <factory>, cached_input_tokens: 'int' = 0, _lock: 'threading.Lock' = <factory>) -> None`

The usage accumulated within one `measure_usage()` block: top-level totals (calls, tokens, `cost_usd` for the calls whose cost is known, `calls_without_cost`, latency) + a per-model breakdown in `by_model`. Decision-model (Jev) calls and vision-OCR pages are counted too (OCR pages as calls without a cost).

### `ModelUsage(calls: 'int' = 0, input_tokens: 'int' = 0, output_tokens: 'int' = 0, cost_usd: 'float' = 0.0, calls_without_cost: 'int' = 0, latency_ms_total: 'float' = 0.0, served_models: 'list[str]' = <factory>, cached_input_tokens: 'int' = 0) -> None`

Per-model totals within a scope (`cost_usd` sums KNOWN per-call costs only).

### `Redaction() -> 'None'`

Takes the secrets out of a text, or out of every text in a JSON value: this process's own settings as they are now, the product's own kinds, and the kinds known here.

#### `Redaction.of(self, value: 'Any') -> 'Any'`

_(no docstring)_

### `CapabilityManifest(slug: 'str', kind: 'EntryKind', display_name: 'str', description: 'str', representative_queries: 'tuple[str, ...]', tags: 'tuple[str, ...]' = (), requires: 'tuple[str, ...]' = (), skill_runtime: 'Optional[SkillRuntime]' = None, golden_eval_ref: 'Optional[str]' = None, response_bounds: 'Optional[ResponseBounds]' = None, capability_interface: 'Optional[CapabilityInterface]' = None, impl_ref: 'Optional[str]' = None, agent: 'Optional[AgentBoundary]' = None, pricing: 'Optional[Pricing]' = None, input_contract: 'Optional[str]' = None, skill_ref: 'Optional[str]' = None) -> None`

The committed ARD authoring data for one capability (what registration cannot derive).

### `AgentResult(status: "Literal['done', 'suspended', 'degraded']", run_id: 'str', output: 'Any' = None, question: 'str | None' = None, needs: 'tuple[str, ...]' = (), outcome: 'str | None' = None, spent: 'dict | None' = None) -> None`

An agent capability's result (ADR-0161). `done`: `output` is the output contract. `suspended`: it waits on a person -- show `question`, then call `ainvoke_agent` again with this `run_id` and the `answer`. `degraded`: it produced no output that fits its contract, and `output` is the manifest's degrade value (or `None`); when that is because it asked a question it may not pause for (`outcome="paused"`), `question` says what it needed.

### `AgentTurn(run_id: 'str', output: 'dict | None' = None, question: 'str | None' = None, needs: 'tuple[str, ...]' = (), outcome: 'str | None' = None, spent: 'dict | None' = None) -> None`

What an agent capability's port returns for one call (`ask` or `answer`): the run, the output it produced as plain data (or `None`), and what it waits on a person for (or `None`). The harness's `AgentCapability` makes one; the engine API reads it, so it never imports the harness.

### `AgentLimits(depth: 'int' = 0, deadline: 'float | None' = None, model_calls: 'int | None' = None, scope: 'Any' = None, parent_run: 'str | None' = None, chain: 'tuple[str, ...]' = (), meter: 'Any' = None) -> None`

What a nested agent capability inherits from the run that invokes it (ADR-0161): its depth, the parent's deadline (`time.time()` seconds), what the parent may still spend (`model_calls`), and the parent's scope and run, so the child runs under the parent's tenancy on a thread keyed under the parent's run. Going over is an outcome, never an exception.

### `LayoutItem(*, kind: Literal['title', 'heading', 'paragraph', 'list_item', 'table', 'caption', 'footnote', 'page_header', 'page_footer', 'code', 'formula', 'form', 'other'], text: str, start: int, end: int, level: Optional[int] = None, pages: list[int] = []) -> None`

One layout element of the parsed document that overlaps a chunk, in CHUNK-relative offsets.

### `Span(*, span_id: str, parent_chunk_id: str, span_index: int, start: int, end: int, text: str, pages: list[int] = [], bbox: tuple[float, float, float, float] | None = None, kind: Optional[Literal['title', 'heading', 'paragraph', 'list_item', 'table', 'table_row', 'caption', 'footnote', 'page_header', 'page_footer', 'code', 'formula', 'form', 'other']] = None) -> None`

One span: the smallest citeable unit, indexed for retrieval. It points back to its parent chunk; `span_id` is `<parent_chunk_id>#<span_index>` (identifier rule) and `start`/`end` are offsets into the chunk text.

### `TaggedSpan(*, span: rag_wright.contracts.ingestion.Span, tags: list[str] = [], scores: dict[str, float] = {}, primary: Optional[str] = None) -> None`

A span with the optional span tagger's soft tags (primary first) and their scores. `primary` states the primary tag explicitly when it is not simply the first tag (e.g. a placeholder for an untagged span).

### `Unit(*, index: int, anchor: rag_wright.contracts.ingestion.Span, spans: list[rag_wright.contracts.ingestion.Span], text: str, tags: list[str] = [], table_row: Optional[rag_wright.contracts.ingestion.TableRow] = None) -> None`

The extraction unit: consecutive spans grouped by the unit grouper. `text` is what the extractor reads; `anchor` is the citation anchor for records read from it (a member span).

### `UnitExtraction(*, nodes: list[rag_wright.store.seam.KgNode] = [], edges: list[rag_wright.store.seam.KgEdge] = []) -> None`

What an extractor returns for one unit: typed KG nodes/edges in the pack's schema (types the pack `.ttl` declares). Provenance (FR-S.4, enforced by `check_extraction`): a fact node or edge carries `span_id` (a span of this unit) and `confidence` (a `ConfidenceTag` value) as props; nodes without a `span_id` are shared vocabulary (value or taxonomy nodes); a non-empty extraction must cite at least once.

### `IngestionContractError`

A hook's output broke the ingestion contract (tiling, unit integrity, or record provenance).

### `IngestionTuning(*, max_unit_chars: int = 6000, min_fragment_alnum: int = 2, record_table: rag_wright.contracts.ingestion.RecordTableRule = RecordTableRule(min_header_cols=3, distinct_ratio=0.8, serial_ratio=0.8, min_cols=8), identifier: rag_wright.contracts.ingestion.IdentifierRule = IdentifierRule(max_rows=3, max_files=3), extract_concurrency: int = 8, document_concurrency: int = 2, page_judge: Optional[Callable[[int, str, str], bool]] = None, parse_processes: Annotated[int, Ge(ge=0)] = 0) -> None`

Every structural threshold of the default ingestion hooks, in one place (defaults = the evaluated values). Mechanism tuning, not domain knowledge (ADR-0066): set it from `evaluate_ingestion` runs on your own samples.

### `RecordTableRule(*, min_header_cols: int = 3, distinct_ratio: float = 0.8, serial_ratio: float = 0.8, min_cols: int = 8) -> None`

When `auto` treats a table as a DATABASE (one unit per row): a header of `min_header_cols`+ named columns, `distinct_ratio`+ of them distinct (a merged cell's adjacent repeats count once), and either a serial first column in `serial_ratio`+ of the rows or `min_cols`+ columns.

### `IdentifierRule(*, max_rows: int = 3, max_files: int = 3) -> None`

What counts as a record IDENTIFIER when linking an embedded file to a row: a token (4+ chars, contains a digit) on at most `max_rows` table rows and in at most `max_files` embedded files.

### `IngestSource(*, path: Optional[str] = None, data: Optional[bytes] = None, name: Optional[str] = None, doc_id: Optional[str] = None, table_mode: Literal['auto', 'record', 'block'] = 'auto', include_hidden_sheets: bool = True, metadata: Optional[dict[str, Any]] = None) -> None`

One document to ingest: either a file `path`, or in-memory `data` (bytes, e.g. an upload) with its file `name` (the extension picks the format); its `doc_id` (default: derived from the file name), how its tables are grouped (`auto` decides per table; `record` / `block` force one mode), whether hidden spreadsheet sheets are ingested, and the product's own `metadata`: written onto the document's `Document` node in the same write as the engine's fields, and onto each embedded file's. Keys are identifiers that do not shadow an engine field (`doc_id`, `parent_doc_id`, `filename`, `media_type`, `sha256`); values are strings, numbers, booleans, None or lists of those. Read or filter it with `kg_read(ws, "Document", where={...})`; change it later with `kg_update`.

#### `IngestSource.read_bytes(self) -> 'bytes'`

The document's bytes: `data`, or the file at `path`.

### `IngestionPipeline(extractor: 'Extractor', *, segmenter: 'Optional[Segmenter]', span_tagger: 'Optional[SpanTagger]', unit_grouper: 'Optional[UnitGrouper]', boundary_decider: 'Optional[BoundaryDecider]', writer: 'Optional[RecordWriter]', tuning: 'Optional[IngestionTuning]', embedder: 'Any', chunk_model: 'Optional[str]', progress: 'Callable[[str], Any]', document_hook: 'Optional[DocumentHook]' = None, unit_representative: 'Optional[UnitRepresentative]' = None, chunk_discoverer: 'Any' = None, units_hook: 'Optional[UnitsHook]' = None) -> 'None'`

Built by `build_ingestion`; run with `await pipeline.aingest(ws, sources, cache_dir=...)`. Drives the shared `IngestionStages` per document (parse -> chunk -> segment -> tag -> index -> group -> extract -> write -> `document_hook` -> `Document` node), then ingests embedded files and PDF attachments the same way, as child documents linked to their parent.

#### `IngestionPipeline.stages(self, ws: 'Any', *, cache_dir: 'Union[str, Path]') -> 'IngestionStages'`

Advanced: the individual stage functions bound to a workspace (its store, ingest embedder and tuning), for a domain that drives the stages itself (the reference contract pipeline does). Most domains only need `aingest`.

#### `IngestionPipeline.aingest(self, ws: 'Any', sources: 'Sequence[Union[str, Path, IngestSource]]', *, cache_dir: 'Union[str, Path]', checkpointer: 'Any' = None, run_id: 'Optional[str]' = None) -> 'IngestionReport'`

Ingest every source (and its embedded children) into the workspace `ws` (from `open_workspace`). `sources` are file paths or `IngestSource`s (a path, or in-memory bytes with a file name); `cache_dir` holds the content-hash-gated parse and chunk caches (a re-ingest of an unchanged file re-uses them). Documents run concurrently up to `tuning.document_concurrency`; a document that fails is dead-lettered in its `DocumentReport`, never raised. Returns the `IngestionReport`. Every model role resolves through the workspace's `EngineConfig.models`.

Resuming: pass a LangGraph `checkpointer` (yours, e.g. a Postgres saver) and a `run_id` naming the run. If the process stops mid-run, call `aingest` again with the same sources, `cache_dir`, checkpointer and `run_id`: it carries on from the last finished stage of each document, re-running none that finished. A `run_id` whose run finished raises `ValueError` (start a new run with a new id), as do different sources.

#### `IngestionPipeline.graph(self, ws: 'Any', *, cache_dir: 'Union[str, Path]', checkpointer: 'Any' = None) -> 'Any'`

The whole run as one compiled LangGraph `StateGraph`, bound to the workspace `ws`:

start --(one Send per source)--> document --> finish

`document` runs one source through `document_graph` (embedded files included); at most `tuning.document_concurrency` documents are in flight. The input is `{"sources": [...]}` (file paths or `IngestSource`s); the output's `report` is the `IngestionReport` as plain data (`IngestionReport.from_dict` rebuilds it), its documents in source order. This is what `aingest` runs (without `aingest`'s workspace model scoping: wrap the call in `use_workspace_models(ws)` when the workspace overrides model roles). Progress goes to the pipeline's `progress` callback. With a `checkpointer`, every stage of every document is checkpointed on the thread named by the call's `configurable.thread_id` (see `aingest` for resuming). The state holds only built-in values (dicts, lists, strings, numbers, bytes, dates), so it round-trips through any saver, including LangGraph's strict msgpack mode; a tuple inside a record's free-form `props` comes back from a checkpoint as a list.

#### `IngestionPipeline.document_graph(self, ws: 'Any', stages: 'IngestionStages') -> 'Any'`

The per-document ingestion graph, a compiled LangGraph `StateGraph` over `stages` (bound to `ws`):

parse -> chunk -> segment -> index -> extract -> write -> document_hook -> document_node -> children

A stage that raises routes to `dead_letter`, which ends the document with its `DocumentReport.dead_letter` set (never raised, so one bad document never stops the run). `children` ingests each embedded file through this same graph, then links it to its parent. The input is `{doc_id, source, parent_id, child, depth}`; the output's `reports` is the document's `DocumentReport` followed by its children's.

### `IngestionReport(documents: 'list[DocumentReport]' = <factory>) -> None`

The result of `IngestionPipeline.aingest`: one `DocumentReport` per document (embedded children included). `failed` counts the dead-lettered documents and `succeeded` the rest (properties).

### `DocumentReport(doc_id: 'str', parent_doc_id: 'Optional[str]' = None, chunks: 'int' = 0, spans: 'int' = 0, units: 'int' = 0, records: 'int' = 0, extraction_failures: 'list[dict]' = <factory>, span_failures: 'list[dict]' = <factory>, skipped_hidden_sheets: 'list[str]' = <factory>, embedded_skipped: 'list[str]' = <factory>, children: 'list[str]' = <factory>, links: 'dict[str, int]' = <factory>, unmapped_links: 'int' = 0, unreached_table_rows: 'list[dict]' = <factory>, ocr_unreadable_pages: 'list[int]' = <factory>, dead_letter: 'Optional[str]' = None) -> None`

What ingesting one document did. Counts: `chunks`, `spans` (indexed), `units` (extracted), `records` (nodes written). `extraction_failures` (`{unit, anchor, reason}`) / `span_failures` (`{span_id, reason}`): the units / spans whose extraction or indexing failed; the rest of the document still lands. `skipped_hidden_sheets`: hidden spreadsheet sheets left out (`IngestSource.include_hidden_sheets=False`). `children`: the ids of embedded files and PDF attachments ingested as child documents (`parent_doc_id` is set on theirs); `embedded_skipped`: embedded files that could not be ingested. `links`: `AttachedTo` record links written, by confidence; `unmapped_links`: links whose record row could not be found. `unreached_table_rows`: one entry per record table -- a table at least one of whose rows reached a unit carrying its `TableRow` -- whose data rows did not ALL reach one, `{table_ref, sheet, reached, total, missing}` (`missing`: the 1-based data-row indices, at most the first 1,000); the document still lands, so read this, or the `[ingest] warning:` line, to know rows were lost. `ocr_unreadable_pages`: the pages the tiered OCR could not read even after the vision model (a degraded scan); the rest of the document lands and those pages need a rescan. `dead_letter`: why the whole document failed (None when it landed).

### `IngestionEvaluation(documents: 'list[DocumentEvaluation]' = <factory>, failures: 'list[str]' = <factory>, unlabelled_tables: 'list[str]' = <factory>, labels: 'Optional[LabelEvaluation]' = None, warnings: 'list[str]' = <factory>) -> None`

The result of `evaluate_ingestion`: per-document measures, the `failures` (each check that did not hold, by document), `unlabelled_tables` (tables no `table_labels` pattern matched) and `warnings` (what a person should check; never a failure). `passed` (property) is True when there are no failures.

#### `IngestionEvaluation.to_dict(self) -> 'dict[str, Any]'`

The result as JSON-ready data, `passed` included; a backend can return it as is.

### `DocumentEvaluation(doc: 'str', tiles: 'bool' = True, spans: 'int' = 0, units: 'int' = 0, table_rows: 'int' = 0, table_row_integrity: 'Optional[float]' = None, layout_respect: 'Optional[float]' = None, bare_heading_spans: 'int' = 0, headings_start_units: 'Optional[float]' = None, tables: 'int' = 0, tables_whole: 'Optional[float]' = None, furniture_in_units: 'int' = 0, coverage: 'Optional[float]' = None, cap_ok: 'bool' = True, table_modes: 'list[dict]' = <factory>, embedded_children: 'int' = 0, label_results: 'list[dict]' = <factory>, unsure_continuations: 'list[str]' = <factory>, error: 'Optional[str]' = None) -> None`

One sample document's structural measures. Segmentation: `tiles` (spans tile every chunk), `table_row_integrity` (share of table rows that are their own span), `layout_respect` (share of spans inside one layout item), `bare_heading_spans`. Grouping: `headings_start_units` (share of headings that start a unit), `tables_whole` (share of tables kept whole or split by the record/header rule), `furniture_in_units` (page furniture that leaked into units), `coverage` (share of content spans in some unit), `cap_ok` (every unit within `max_unit_chars`). `table_modes`: the mode chosen per table. `unsure_continuations`: sheet tables that may continue past a blank row. `error`: why the document could not be evaluated.

### `LabelEvaluation(gold: 'int' = 0, correct: 'int' = 0, accuracy: 'Optional[float]' = None, per_label: 'dict[str, dict]' = <factory>, confusions: 'list[dict]' = <factory>, unmatched: 'list[str]' = <factory>, ambiguous: 'list[str]' = <factory>, conflicting: 'list[str]' = <factory>) -> None`

Unit labelling against the gold (`evaluate_ingestion(unit_labels=...)`), scored per UNIT: snippets that land in the same unit with the same label count once. `gold`: units scored; `correct`: those whose label matches; `accuracy`: correct / gold. `per_label`: `{label: {gold, predicted, correct, recall, precision}}` over the gold units (precision is among the gold units predicted with that label; `None` when none were). `confusions`: `{gold, predicted, count}` for every wrong pair, most frequent first. `unmatched` / `ambiguous`: `"<doc>: <snippet>"` for a snippet found in no unit / in several. `conflicting`: `"<doc>: unit <i>: <labels>"` for a unit whose snippets carry different labels (not scored: one label cannot match them all). An empty label means the unit should carry none.

### `GoldItem(*, id: Annotated[str, MinLen(min_length=1)], input: Any, expected: Any, group: Optional[str] = None, provenance: Literal['hand', 'silver', 'generated'] = 'hand', metadata: dict[str, typing.Any] = <factory>) -> None`

One gold case. `id` is stable across versions (a backend keys runs on it).

### `GoldSet(*, name: Annotated[str, MinLen(min_length=1)], version: Annotated[str, MinLen(min_length=1)], items: Annotated[list[rag_wright.contracts.evals.GoldItem], MinLen(min_length=1)], local_only: bool = True, description: str = '') -> None`

A named, versioned set of gold items. `local_only` (default True) keeps it off any hosted backend.

#### `GoldSet.groups(self) -> 'dict[Optional[str], list[str]]'`

Item ids by grouping key, in item order (split on these, never on items).

### `GoldMapping(*, input: Union[str, list[str]], expected: Union[str, list[str]], id: Optional[str] = None, group: Optional[str] = None, provenance: Optional[str] = None, metadata: list[str] = <factory>) -> None`

Which columns (or JSONL keys) hold what. `input` / `expected`: one column gives its value, several give a `{column: value}` record. `id`: the column with a stable item id (None = where the row is). `group`: the leakage-safe grouping key's column. `provenance`: a column of `hand` / `silver` / `generated` (blank = the default). `metadata`: columns copied onto each item.

#### `GoldMapping.columns(self) -> 'list[str]'`

_(no docstring)_

### `GoldImportError`

The file cannot be read into a correct gold set; the message says where and why.

### `EvalReport(*, gold_set: str, gold_version: str, task: str, engine_version: str, models: list[str] = <factory>, repeats: Annotated[int, Ge(ge=1)] = 1, items: list[rag_wright.contracts.evals.ItemResult], scores: list[rag_wright.contracts.evals.ScorerResult], created_at: datetime.datetime = <factory>, run_url: Optional[str] = None, run_urls: list[str] = <factory>, dataset_version: Optional[str] = None) -> None`

The JSON-ready result of an eval run: what was measured, per item, per scorer.

### `ItemResult(*, item_id: str, outputs: list[typing.Any], errors: list[typing.Optional[str]]) -> None`

One gold item's outputs and errors, one slot per repeat (`None` error = the call answered).

### `ScorerResult(*, scorer: str, passed: bool, gate: dict[str, typing.Optional[float]] = <factory>, thresholds: dict[str, float] = <factory>, diagnostics: dict[str, typing.Any] = <factory>) -> None`

One scorer's verdict: `gate` holds the gated measures, `thresholds` what they must reach, `diagnostics` what is reported and never gated.

### `EvalComparison(*, gold_set: str, gold_version: str, repeats: tuple[int, int], cases: list[rag_wright.contracts.evals.CaseChange]) -> None`

What a change did to each case of a gold set (`compare_evals`).

### `CaseChange(*, item_id: str, change: Literal['fixed', 'broke', 'unstable', 'still_right', 'still_wrong', 'no_answer'], right_before: int, right_after: int, error_before: Optional[str] = None, error_after: Optional[str] = None) -> None`

One case before and after a change. `fixed` and `broke`: every repeat was one way and is now the other. `unstable`: the repeats disagree, before or after. `no_answer`: a call failed, before or after.

### `TableRow(*, table_ref: str, sheet: Optional[str] = None, page: Optional[int] = None, row_index: int, columns: list[str], values: list[str]) -> None`

One data row of a parsed table, read from the parse's cell GRID (exact cell text, whitespace collapsed) -- whole even when the chunker split the table. `columns` is the table's first row as parsed; `row_index` is the 0-based grid row (data rows start at 1). Domain-neutral: what a column MEANS is the domain's decision.

#### `TableRow.cell(self, column: 'str') -> 'Optional[str]'`

The value under the first column named `column` (exact match), or None.

### `DerivationRequest(*, namespace: str, units: list[rag_wright.contracts.ingestion.Unit] = <factory>, documents: list[str] = <factory>, seed: list[str] = <factory>, ddl: Optional[str] = None, dialect: Optional[str] = None, okf: Optional[str] = None, model: Optional[str] = None, place: bool = True) -> None`

The `ontology_registry_derivation` capability's input (OD-10b). `units` are the corpus's extraction units and `documents` the document each one is from (default: each its own); `seed` the pack `.ttl` files to augment (read, never written; none: derive from nothing); `ddl` a schema script imported without a model (`dialect` as sqlglot names it); `okf` the path of an OKF bundle whose concepts are read as further units (OD-19a); `model` Propose's model (default: the workspace's structured-reasoning model); `place` whether a decision model chooses each new class's or value's seed parent.

### `OntologyProposal(*, namespace: str, seed: Optional[str] = None, new_terms: list[rag_wright.contracts.ontology_derivation.ProposedTerm] = <factory>, covered: list[rag_wright.contracts.ontology_derivation.CoveredTerm] = <factory>, conflicts: list[rag_wright.contracts.ontology_derivation.Conflict] = <factory>, uncertain: list[rag_wright.contracts.ontology_derivation.ProposedTerm] = <factory>, rejected: list[rag_wright.contracts.ontology_derivation.ProposedTerm] = <factory>, schema_proposals: list[rag_wright.contracts.ontology_derivation.SchemaProposal] = <factory>, decisions: list[rag_wright.contracts.ontology_derivation.ReviewDecision] = <factory>, source_issues: list[rag_wright.contracts.ontology_derivation.SourceIssue] = <factory>) -> None`

One derivation run's output. `namespace` is where new terms are minted; it is never the seed's.

### `ProposedTerm(*, id: str, kind: Literal['class', 'object_property', 'datatype_property', 'value'], label: str, alt_labels: list[str] = <factory>, definition: Optional[str] = None, parent: Optional[str] = None, parent_candidates: list[str] = <factory>, domain: list[str] = <factory>, range: list[str] = <factory>, in_scheme: Optional[str] = None, evidence: list[rag_wright.contracts.ontology_derivation.Evidence] = <factory>, confidence: Annotated[float, Ge(ge=0.0), Le(le=1.0)] = 0.0) -> None`

A term the corpus supports. `value` is a member of a value set (a SKOS concept); `in_scheme` names its set, `parent` its broader concept or superclass.

### `SchemaProposal(*, term: str, vertex_name: str, properties: list[rag_wright.contracts.ontology_derivation.SchemaProperty] = <factory>, unique_index: Optional[str] = None, edges: list[str] = <factory>, reason: str) -> None`

The store entries one new term needs, with the reason a reviewer reads.

### `ReviewItem(*, id: str, item: Literal['new_term', 'uncertain', 'rejected', 'conflict', 'store_property', 'source_issue'], label: str, reason: str, proposed: dict[str, str | list[str] | None] = <factory>, evidence: list[rag_wright.contracts.ontology_derivation.Evidence] = <factory>) -> None`

One thing a person decides (OD-10a). `id` is the term's id, a conflict's `conflict:<n>`, a store property's `<vertex>.<property>`, or a source issue's `source_issue:<n>` (OD-19d); `proposed` is what the run proposes, by name (parent, domain, range, kind, type).

### `ReviewDecision(*, id: str, action: Literal['accept', 'reject', 'synonym'], parent: Optional[str] = None, kind: Optional[Literal['class', 'object_property', 'datatype_property', 'value']] = None, seed_term: Optional[str] = None, name: Optional[str] = None, type: Optional[str] = None, direction: str = '', reviewer: str = '') -> None`

A reviewer's decision on one item: accept (optionally with a new parent, kind, or store name and type), reject, or synonym (of `seed_term`). `direction` is free text for the update agent (OD-14); every decision is kept on the proposal as labelled data.

### `TermFlag(*, key: str = '', kind: Literal['class', 'object_property', 'datatype_property', 'value'], label: str, alt_labels: list[str] = <factory>, definition: Optional[str] = None, source: Literal['derived', 'unresolved', 'agent'] = 'derived', status: Literal['pending', 'accepted', 'rejected'] = 'pending', uncertain: bool = False, documents: list[str] = <factory>, evidence: list[rag_wright.contracts.ontology_derivation.Evidence] = <factory>, parent_candidates: list[str] = <factory>, decision: Optional[rag_wright.contracts.ontology_derivation.ReviewDecision] = None, wording_counts: dict[str, int] = <factory>) -> None`

OD-13 (ADR-0163 decision 6): one entry of a workspace's review queue, a term the pack does not cover yet. `key` (family and lemma key, set when flagged) is what a later flag of the same term merges on; `documents` is its support; `uncertain` marks a term Link found may be a seed term already. `source` says who flagged it: the ingestion flagger (`derived`), a mention that resolved to no ontology entity (`unresolved`) or an agent. A `rejected` entry is never flagged again.

### `TermDelta(*, version: int, flag_key: str, decision: rag_wright.contracts.ontology_derivation.ReviewDecision, term: Optional[str] = None, additions: str = '', spans: list[str] = <factory>, applied_at: str = '', relies_on: list[str] = <factory>, incompatible: list[str] = <factory>) -> None`

OD-14 (ADR-0163 decision 6): one applied decision on a queue entry, as a numbered delta. `additions` is the `.ttl` it adds to the pack (empty for a rejection); `term` is the term the cited spans are now tagged with (the new term, or the seed term for a synonym); `spans` the spans tagged.

### `FlagRequest(*, flags: Annotated[list[rag_wright.contracts.ontology_derivation.TermFlag], MinLen(min_length=1)]) -> None`

OD-15: the `ontology_flag` input, terms to put in the review queue (a mention a resolver could not place, `source="unresolved"`, or a term an agent noticed, `source="agent"`), each with its quotes.

### `FlagsRequest(*, status: Optional[Literal['pending', 'accepted', 'rejected']] = 'pending', limit: Annotated[Optional[int], Ge(ge=1)] = None) -> None`

OD-15: the `ontology_flags` input, list the workspace's review queue: the entries with `status` (None: all), most supported first, at most `limit`.

### `TermUpdateRequest(*, decision: rag_wright.contracts.ontology_derivation.ReviewDecision, seed: list[str], namespace: str) -> None`

OD-15: the `ontology_term_update` input, a reviewer's decision on one pending entry (its `id` is the entry's key), applied against the pack (`seed` `.ttl` paths, read, never written), minting new terms under `namespace`.

### `CoverageRequest(*, question: Annotated[str, MinLen(min_length=1)], seed: list[str]) -> None`

OD-16: the `ontology_question_coverage` input, a user's question checked against the pack (`seed` `.ttl` paths plus the workspace's accepted deltas); the terms it names that the pack lacks go to the review queue.

### `QuestionCoverage(*, question: str, coverage: Optional[float] = None, covered: list[rag_wright.contracts.ontology_derivation.CoveredTerm] = <factory>, uncovered: list[str] = <factory>, flags: list[rag_wright.contracts.ontology_derivation.TermFlag] = <factory>) -> None`

OD-16: how much of a question the pack covers. `coverage` is the share of the terms the question names that the pack has (None: it names none); `uncovered` are the others' labels, `flags` the queue entries they wrote (none for a term already decided).

## Hook protocols

Callables you pass to the engine; any function with this signature conforms.

### `TrajectoryStore: (**kwargs)`

Where runs' ATIF records are kept, each run's under its `scope` and run id. Called from worker threads and from the run's own, one call at a time for a run. An error ends the recording and not the run. `check_trajectory_store` checks the rules.

### `SandboxSession: (**kwargs)`

Base class for protocol classes.

Protocol classes are defined as::

class Proto(Protocol): def meth(self) -> int: ...

Such classes are primarily used with static type checkers that recognize structural subtyping (static duck-typing).

For example::

class C: def meth(self) -> int: return 0

def func(x: Proto) -> int: return x.meth()

func(C()) # Passes static type check

See PEP 544 for details. Protocol classes decorated with @typing.runtime_checkable act as simple-minded runtime protocols that check only the presence of given attributes, ignoring their type signatures. Protocol classes can be generic, they are defined as::

class GenProto[T](Protocol): def meth(self) -> T: ...

### `SandboxBackend: (**kwargs)`

A provider: starts a sandbox for a profile, tagged, optionally from a snapshot (`SnapshotGone` when it no longer has that one).

### `OutputStore: (**kwargs)`

The product's store for what programs produce: `put` returns where the bytes now are.

### `CreditLedger: (**kwargs)`

Where an account's credits are kept. See the module docstring for the rules every implementation keeps.

### `UsageSink: (**kwargs)`

Where usage records go: the product's ledger, a queue, a log.

### `SpendStore: (**kwargs)`

Where spending is kept, for every process that shares the caps. Called from worker threads, so it may block.

What is settled is kept per day, tenant and model, whatever the caps are, so a cap added later counts what was already spent. Amounts are billionths of a dollar. `check_spend_store` checks these rules.

### `Segmenter: (chunk_id: 'str', text: 'str', layout: 'Sequence[LayoutItem]') -> 'list[Span]'`

chunk -> spans that tile its text. Sync (CPU). `layout` is the parse's layout overlapping the chunk (empty for a text-only source).

### `SpanTagger: (chunk_text: 'str', spans: 'Sequence[Span]') -> 'Awaitable[list[TaggedSpan]]'`

Optional: soft tags per span of one chunk, aligned to `spans`.

### `UnitGrouper: (spans: 'Sequence[TaggedSpan]', *, decider: 'Optional[BoundaryDecider]' = None) -> 'Awaitable[list[Unit]]'`

A document's spans (in order, across chunks) -> extraction units. May drop spans (e.g. page furniture); a dropped span stays in the span index. `decider` (a `BoundaryDecider`: candidate line texts -> "starts a new unit?" per text), when set, settles the boundaries the grouper's rules are unsure of.

### `UnitRepresentative: (members: 'Sequence[TaggedSpan]') -> 'TaggedSpan'`

PS-R3: which member span represents a unit -- a DOMAIN decision. The engine applies it after grouping (to any grouper's units): the chosen span becomes the unit's `anchor` (the citation its records carry and the span their provenance points to) and its primary tag leads the unit's `tags` (the label the extractor reads). Must return one of `members` (the unit's spans, in order, with their tags and `scores`) -- or a copy of one with its `primary` set, when the unit's label is decided across members (e.g. a vote over their `scores`). Without it the grouper's own choice stands (the engine's default grouper: the first member, often a heading -- a weak label).

### `Extractor: (unit: 'Unit', *, source_doc_id: 'str') -> 'Awaitable[UnitExtraction]'`

One unit -> the domain's typed records (required; the domain-specific step).

### `RecordWriter: (source_doc_id: 'str', extractions: 'Sequence[UnitExtraction]') -> 'Awaitable[Optional[int]]'`

Optional: persist a document's extractions. The engine default writes them with `kg_write`. Return the number of records now in the graph (written, or found already written); `None` lets the engine count the record nodes it handed over (RuleWright, 2026-10-31: only the writer knows what landed).

### `BoundaryDiscoverer: (**kwargs)`

The semantic boundary-discovery seam: decide chunk boundaries as a partition of item-index spans.

## Type aliases

### `LayoutKind = typing.Literal['title', 'heading', 'paragraph', 'list_item', 'table', 'caption', 'footnote', 'page_header', 'page_footer', 'code', 'formula', 'form', 'other']`

### `SpanKind = typing.Literal['title', 'heading', 'paragraph', 'list_item', 'table', 'table_row', 'caption', 'footnote', 'page_header', 'page_footer', 'code', 'formula', 'form', 'other']`

### `BoundaryDecider = typing.Callable[[list[str]], typing.Awaitable[list[bool]]]`

### `TableMode = typing.Literal['auto', 'record', 'block']`

### `DocumentHook = typing.Callable[[typing.Any, typing.Any, list], typing.Awaitable[typing.Any]]`

### `UnitsHook = typing.Callable[[typing.Any, typing.Any, list], typing.Awaitable[typing.Any]]`

## Constants

### `OUTPUTS`

str(object='') -> str str(bytes_or_buffer[, encoding[, errors]]) -> str

Create a new string object from the given object. If encoding or errors is specified, then the object must expose a data buffer that will be decoded using the given encoding and error handler. Otherwise, returns the result of object.__str__() (if defined) or repr(object). encoding defaults to sys.getdefaultencoding(). errors defaults to 'strict'.

### `WORK`

str(object='') -> str str(bytes_or_buffer[, encoding[, errors]]) -> str

Create a new string object from the given object. If encoding or errors is specified, then the object must expose a data buffer that will be decoded using the given encoding and error handler. Otherwise, returns the result of object.__str__() (if defined) or repr(object). encoding defaults to sys.getdefaultencoding(). errors defaults to 'strict'.

### `NOT_NULL`

`NOT_NULL`: the sentinel for a `kg_edges` filter value meaning `<field> IS NOT NULL` (instead of an equality/membership match), e.g. `edge_where={"dimension": NOT_NULL}`.

### `USAGE_META`

str(object='') -> str str(bytes_or_buffer[, encoding[, errors]]) -> str

Create a new string object from the given object. If encoding or errors is specified, then the object must expose a data buffer that will be decoded using the given encoding and error handler. Otherwise, returns the result of object.__str__() (if defined) or repr(object). encoding defaults to sys.getdefaultencoding(). errors defaults to 'strict'.

### `MAX_AGENT_DEPTH`

int([x]) -> integer int(x, base=10) -> integer

Convert a number or string to an integer, or return 0 if no arguments are given. If x is a number, return x.__int__(). For floating-point numbers, this truncates towards zero.

If x is not a number or if base is given, then x must be a string, bytes, or bytearray instance representing an integer literal in the given base. The literal can be preceded by '+' or '-' and be surrounded by whitespace. The base defaults to 10. Valid bases are 0 and 2-36. Base 0 means to interpret the base from the string as an integer literal. >>> int('0b100', base=0) 4

## Functions

### `open_workspace(config: 'EngineConfig', *, corpus: 'str', reset: 'bool' = False, create: 'bool' = True) -> 'WorkspaceHandle'`

Resolve (and cache) the workspace for `corpus` (the backend database name) from `config`. Ensures the schema: the neutral engine types, plus `config.pack`'s declared types when set. Raises `RuntimeError` on a database whose `Span` type still has the old span field names (migrate it with `migrate_span_fields`). Returns an opaque `WorkspaceHandle`. `reset=True` drops + recreates the database (test/clean-slate) and bypasses the cache. A missing database is created (logged): that is how a new corpus is provisioned. `create=False` raises `LookupError` instead -- use it wherever the corpus must already exist, so a wrong name fails loudly rather than opening an empty graph.

One handle per store and corpus is cached for the process. An equal `config` returns it; a different one (new models, options, credentials or pack) returns a new handle that replaces it from then on, so a configuration change takes effect without a restart. The new handle reuses the store when the store settings and the pack are unchanged, and the query embedder when the embedding profile is unchanged; a call still holding the old handle finishes on the old config.

### `drop_workspace(config: 'EngineConfig', *, corpus: 'str') -> 'bool'`

Drop the database `corpus`: everything in it, the retrieval index and the knowledge graph, is deleted and cannot be recovered. Returns True if it existed, False if there was nothing to drop. A cached handle for it is closed and forgotten, so a later `open_workspace` starts fresh. A missing or blank `corpus` raises `ValueError`: the name is always explicit, never a default database.

### `migrate_span_fields(config: 'EngineConfig', *, corpus: 'str', batch: 'int' = 5000, progress: 'Optional[Callable[[int, int], None]]' = None) -> 'int'`

Migrate the database `corpus` from the pre-0.2.0 `Span` field names (`contract_id`, `function`, `functions`) to the generic ones (`document_id`, `primary_tag`, `tags`), the database `open_workspace` refuses until this has run. Values are copied in batches of `batch` and the old properties dropped; `progress(done, total)` is called after each batch. Idempotent: returns the number of records moved, 0 when already migrated. The database must exist (`LookupError` otherwise; it is never created), and a missing or blank `corpus` raises `ValueError`. Afterwards the schema is checked, so a database this returns for opens with `open_workspace`.

### `warm_vector_indexes(ws: 'WorkspaceHandle') -> 'dict[str, float]'`

Load the workspace's dense vector indexes now, so the first search a user makes does not pay for it. A store process loads an index's vector graph on the first nearest-neighbour query, and builds it from scratch when it cannot load it (on ArcadeDB 26.11, the first open after an upgrade and after a large share of the index has changed); a deployment calls this at start-up, before it serves. Returns {index name: seconds taken}, each also logged; an index holding no vector is skipped.

### `rebuild_vector_indexes(ws: 'WorkspaceHandle') -> 'dict[str, float]'`

Rebuild the workspace's dense vector indexes from their records. Run it once on each database after moving it from ArcadeDB 26.7 to 26.11: the first 26.11 open rebuilds the index by itself, and that rebuild can leave nearly every vector searchable only by a full scan (correct results, but every search reads every vector). Writes wait and searches scan while it runs (about 18 s for 140,000 vectors), so a deployment runs it at start-up, before it serves. Returns {index name: seconds taken}, each also logged.

### `temporary_workspace(config: 'EngineConfig', *, prefix: 'str' = 'tmp') -> 'Iterator[WorkspaceHandle]'`

A workspace on a fresh database, `<prefix>_<12 hex>`, dropped when the block exits, whether it succeeds or raises. For a probe or a measurement whose database must not outlive it: `with temporary_workspace(config, prefix="probe") as ws: ...`.

### `pack_store(ws: 'WorkspaceHandle', cls: 'Callable[..., _T]', *args: 'Any', **kwargs: 'Any') -> '_T'`

Build a pack's store extension (or any object that wraps the workspace store) over the workspace's store: `cls(<store>, *args, **kwargs)`, e.g. `pack_store(ws, MyPackStore)`. The store it receives implements the engine's `Store` protocol (`kg_read` / `kg_write` / `kg_edges` / `kg_count` / `kg_delete` / `kg_update` and the rest); the workspace keeps the store itself private, so this is the one way a product hands it to a pack.

### `use_workspace_models(ws: 'Any') -> 'Iterator[None]'`

Resolve every model role through `ws`'s `EngineConfig.models` inside the block, ahead of the `RAG_MODEL_*` environment. The engine's own entry points that take a workspace (`aingest`, the invokers) do this for you; use it around engine calls that take no workspace, such as `parse_document_bytes` (OCR) or a `default_chunk_discoverer` run, when the workspace overrides those roles. Per call, never shared: concurrent blocks for different workspaces each see their own models.

### `adeploy_model_server(spec: 'ModelServerSpec', *, wait: 'bool' = True, timeout_s: 'float' = 1500, poll_s: 'float' = 15, progress: 'Callable[[str], object]' = print) -> 'ModelServer'`

Deploy (or redeploy) the server described by `spec` on Modal, register its model profile, and (with `wait`) wait for it to be ready. Returns the `ModelServer`; use `server.model_id` as the model. Raises `RuntimeError` when the API-key variable is unset, and `ValueError` when `spec.profile` is not registered (nothing is deployed). The server runs (and bills) until `stop_model_server`, or until Modal scales it down after 10 idle minutes. Stopping discards the server's snapshots, so the next deploy pays snapshot-building boots again (ADR-0132).

### `amodel_server(spec: 'ModelServerSpec') -> 'ModelServer'`

Reconnect to a server deployed earlier (by this process or another) without redeploying: look up its URL and register its model profile. `spec` must match the deployed server (its name and served model). Raises `ModelServerNotDeployed` when no server has that name.

### `await_model_server(server: 'ModelServer', *, timeout_s: 'float' = 1500, poll_s: 'float' = 15, progress: 'Callable[[str], object]' = print) -> 'ModelServer'`

Wait until the server answers `/health`; progress as `i/N`. A cold start restored from the server's snapshot is ready ~13 s after its container starts; a boot that builds a snapshot (the first few, and now and then another) takes 4-9 minutes (ADR-0132). Raises `TimeoutError` after `timeout_s`.

### `stop_model_server(name: 'str') -> 'None'`

Stop the Modal app `name` (stops billing); its URL stops answering.

### `amodel_server_status(spec: 'ModelServerSpec', *, check_health: 'bool' = False) -> 'ModelServerStatus'`

Look, without deploying, waking or keeping anything awake: is the server deployed, is a container running (billing), and are its model weights cached, all from Modal's records. `check_health=True` also asks a running container's `/health` (never a scaled-down one, which a request would cold-start); that is a request, and every request restarts the server's idle window, so a loop polling with it keeps the GPU up and billing (an idle L4 polled each minute stayed up past 1,100 s against its 600 s window). To wait for a server to be ready, use `await_model_server`.

### `astop_model_server(name: 'str') -> 'None'`

`stop_model_server` for async code.

### `publish(slug: 'str', *, root: 'Optional[Path]' = None) -> 'Path'`

Author `slug` and write its manifest to `<root>/<slug>.json` (default: the shared root).

### `publish_all(*, root: 'Optional[Path]' = None) -> 'list[Path]'`

Author and write every specified manifest into the root. Returns the written paths.

### `register_decision_profile(profile: 'DecisionModelProfile') -> 'DecisionModelProfile'`

Add (or replace) the decision-model profile for `profile.model_id`, process-wide, so that id (named by `RAG_DECISION_MODEL` or the `jev_decision` input `model`) reaches its own endpoint and key from now on: an on-premises Laya server, or any server speaking the Decisions API, is configuration.

### `register_model_profile(profile: 'ModelProfile') -> 'ModelProfile'`

Add (or replace) the profile for `profile.model_id`, process-wide, so that model id resolves to it from now on (a deployed server registers its own profile).

### `profile_for(model_id: 'str') -> 'ModelProfile'`

The registered profile for a model id, or a safe default profile for an unregistered one.

### `agent_chat_model(model: 'Optional[str]' = None, *, temperature: 'float' = 0.0, trace: 'bool' = True, **overrides: 'Any') -> 'BaseChatModel'`

The chat model for an agent: `model` is an engine model id (a registered profile's key, or any served id); `None` takes the GENERAL role's model. `overrides` are the chat model's own settings (`timeout`, `max_retries`, `max_tokens`, `callbacks`, ...). Retries are the caller's to place: an agent harness usually keeps them in its middleware and passes `max_retries=0`. `trace=False` keeps the metering and emits no Langfuse generation, for a caller that emits its own (so a call is never traced twice).

### `check_trajectory_store(store: 'TrajectoryStore') -> 'None'`

The rules every `TrajectoryStore` keeps. Raises `AssertionError` naming the rule a store breaks; a product runs it on its own store in its tests. It writes under scopes of its own, and deletes them.

### `export_trajectory(store: 'TrajectoryStore', scope: 'tuple[str, ...]', run_id: 'str', folder: 'str | Path') -> 'Path'`

Write one run as an ATIF v2.0 events file in `folder`, with its images and long texts beside it, for the `atif` package or any tool that reads the format; the file's path. Raises `LookupError` when the store has no such run, and `FileExistsError` rather than write over a file.

### `register_sandbox_profile(profile: 'SandboxProfile') -> 'None'`

Register `profile`, refusing one its provider cannot run: an unknown provider, a GPU, a snapshot or a bucket mount it does not offer, or a `HostCopy` to a store nobody registered.

### `register_sandbox_backend(provider: 'str', backend: 'Any') -> 'None'`

Make `backend` the one that runs profiles naming `provider`.

### `register_output_store(name: 'str', store: 'Any') -> 'None'`

Register the product's `OutputStore` under the name `HostCopy(store=...)` gives.

### `sandbox_profile(name: 'str') -> 'SandboxProfile'`

_(no docstring)_

### `sandbox_backend(provider: 'str') -> 'Any'`

_(no docstring)_

### `output_store(name: 'str') -> 'Any'`

The `OutputStore` registered as `name`.

### `query_embedder(*, post: 'Callable[..., dict]' = post_json) -> 'Any'`

The query-side embedder: the remote A100 `/embed` adapter when `STACK_URL` is set, else the local in-process `BGEM3Embedder` (dev/default). One env (`STACK_URL`) moves the query's embed onto the A100.

### `ainvoke_subgraph(name: 'str', inputs: 'dict', *, resources: 'WorkspaceHandle') -> 'Any'`

Invoke a subgraph-kind capability by name over the workspace, inside a trace span. The implementation is resolved lazily from the manifest `impl_ref` (no central adapter dict). Retry/dead-letter comes from the LangGraph scaffold the subgraph is built on; usage is captured by the caller's `measure_usage()` (EP-API-5).

### `invoke_model(name: 'str', inputs: 'dict', *, resources: 'WorkspaceHandle') -> 'Any'`

Invoke a model-kind capability by name (SYNCHRONOUSLY). Validated against the ARD catalog, then resolved via `impl_ref` and dispatched -- the SAME path the ingestion pipeline routes through (one production path, no second hand-built fleet). `resources` is accepted for API uniformity but model capabilities are store-independent. Usage is the caller's `measure_usage()` scope (EP-API-5). A model impl may be async (I/O-bound, e.g. an LLM-backed cap) -- those cannot be invoked here; call `ainvoke_model` instead (we refuse rather than silently return an un-awaited coroutine).

### `ainvoke_model(name: 'str', inputs: 'dict', *, resources: 'WorkspaceHandle', sem: 'asyncio.Semaphore | None' = None) -> 'Any'`

Invoke a model-kind capability by name, ASYNCHRONOUSLY -- the async surface for model caps (the subgraph legs already have `ainvoke_subgraph`). A model impl is one of two shapes, and this routes each honestly: * SYNC (CPU-bound local inference -- a classifier/XGBoost fleet): run OFF the event loop in a worker thread (`asyncio.to_thread`), so a big batch never blocks the loop; * ASYNC (I/O-bound -- an LLM-backed cap calling OpenRouter or a local vLLM client): AWAITED directly, so the I/O concurrency is real (not a thread wrapping a blocking call). `sem` (an `asyncio.Semaphore`) bounds total in-flight work when a caller fans out a batch -- the same backpressure the ingestion pipeline applies. Usage is the caller's `measure_usage()` scope (EP-API-5).

### `ainvoke_function(name: 'str', inputs: 'dict', *, resources: 'Any') -> 'Any'`

Invoke a function-kind capability by name (ADR-0166): its `impl_ref` is a `(resources, inputs) -> result` callable, awaited when async and run in a worker thread when not, inside a trace span.

### `capability_index() -> 'dict[str, dict]'`

Public discovery index: `{slug: {kind, description}}` for every catalogued capability (the 'cards').

### `discover(query: 'str', *, resources: 'WorkspaceHandle', kind: 'Optional[str]' = None, k: 'int' = 8) -> 'list[Discovered]'`

Rank the live ARD catalog by semantic match to `query`; return the top `k` (optionally filtered to one `kind`: `subgraph` / `model` / `function` / `agent_skill` / `mcp_tool`). Embedding-based, via the workspace's query embedder (BGE-M3, the same space retrieval uses). Returns `[]` when the (filtered) catalog is empty; raises `RuntimeError` if the workspace has no query embedder available (discovery needs one).

### `kg_read(ws: 'WorkspaceHandle', node_type: 'str', *, where: 'Optional[dict]' = None, fields: 'Optional[list]' = None, distinct: 'Optional[str]' = None, order_by: 'Optional[str]' = None, limit: 'Optional[int]' = None, key_range: 'Optional[tuple]' = None) -> 'list[dict]'`

Read typed nodes of `node_type` from the workspace (see `Store.kg_read`). Each `where` value is a scalar (equality), a list (membership; an empty list is scope-to-nothing -> `[]`), `NOT_NULL` (presence), a `Range` (comparisons, on any number of fields: `{"weight": Range(ge=180, le=220), "tensile": Range(gt=400)}`) or a `Contains` (a literal substring, case-insensitive unless `case_sensitive=True`; an empty field never matches: `{"composition": Contains("UHMWPE")}`); all filters are AND-ed and evaluated in the store. `key_range=(field, lo, hi)` is the half-open shorthand (`lo <= field < hi`). Then projection, distinct, order and limit. Every name is checked, never interpolated unchecked (the module docstring): a request-chosen field is safe, but an unknown one matches nothing.

### `kg_write(ws: 'WorkspaceHandle', nodes: 'list', edges: 'Any' = (), *, ensure_edges: 'bool' = False) -> 'None'`

Upsert typed `nodes` + create typed `edges` in one transaction (see `Store.kg_write`). `nodes`/`edges` are `KgNode`/`KgEdge` (from `rag_wright.api`); the store encodes each field per its pack-declared type. A node type the workspace's schema does not declare fails the write. `ensure_edges=True` writes at most one edge per (type, from node, to node), the last props winning: what a domain `writer=` passes to match the default writer.

### `kg_edges(ws: 'WorkspaceHandle', from_type: 'Optional[str]' = None, *, where: 'Optional[dict]' = None, key_range: 'Optional[tuple]' = None, direction: 'str' = 'out', edge_type: 'Optional[str]' = None, edge_where: 'Optional[dict]' = None, target_where: 'Optional[dict]' = None, select: 'dict') -> 'list[dict]'`

Generic edge TRAVERSAL over the workspace (see `Store.kg_edges`): node-start out/in MATCH (by `where` equality/membership or an id-prefix `key_range`) or a direct edge scan; `select` projects `c.`/`e.`/`v.` expressions. The engine's relational/graph primitive on the API, so a domain's graph query never touches `ws._store`. (`NOT_NULL` from `rag_wright.api` is the presence filter.)

### `kg_count(ws: 'WorkspaceHandle', type_name: 'str', *, where: 'Optional[dict]' = None, key_range: 'Optional[tuple]' = None) -> 'int'`

The number of vertices or edges of `type_name` matching `where` / `key_range` (see `Store.kg_count`); `where` as in `kg_read`, `Range` and `Contains` values included.

### `kg_delete(ws: 'WorkspaceHandle', type_name: 'str', *, where: 'Optional[dict]' = None, key_range: 'Optional[tuple]' = None) -> 'int'`

Delete the matching vertices (with their edges) or edges of `type_name`; all of them when `where` and `key_range` are both None. Returns the number deleted (see `Store.kg_delete`).

### `kg_update(ws: 'WorkspaceHandle', type_name: 'str', *, set: 'dict', where: 'Optional[dict]' = None, key_range: 'Optional[tuple]' = None) -> 'int'`

Set fields on the matching vertices or edges of `type_name`, changing only rows where a set field differs; returns the number changed (see `Store.kg_update`).

### `entities_by_name(ws: 'WorkspaceHandle', name: 'str', *, rules: "Optional['EntityRules']" = None) -> 'list[dict]'`

Resolve an entity NAME to every entity node it matches: `[{entity_id, name, entity_type}]` (the engine owns the surface-form normalization, so variants collapse to one id). One name can match several nodes (a resolved node + an unlinked ref sharing a clustering key) -- all are returned. `entity_id` is exactly the `start_entity_id` a graph traversal takes. The engine's generic entity-lookup primitive on the API. Pass the `EntityRules` your ingest clustered with (`rules=`), so the name is keyed the same way (its company forms).

### `span_positions(ws: 'WorkspaceHandle', document: 'str') -> 'list[dict]'`

Every span of `document` with its position provenance, ordered by document position. Each row: `span_id`, `parent_chunk_id`, `span_index`, `text`, `primary_tag` (the span tagger's primary tag, "" if untagged), `document_id`, `doc_start` / `doc_end` (document-absolute offsets), `pages`, and `bbox` DECODED to a `(l, t, r, b)` tuple or None. The engine MECHANISM behind a product's citation/highlight types -- the product wraps these rows into its own presentation type (e.g. `SpanLocation`).

### `span_search(ws: 'WorkspaceHandle', query: 'str', *, k: 'int' = 10, documents: 'Optional[list]' = None, tag: 'Optional[str]' = None, dense_floor: 'int' = 3) -> 'list'`

Hybrid search over the workspace's span index (every ingested span, embedded dense and sparse): the two legs fused by Reciprocal Rank Fusion in the store, with the top `dense_floor` pure-dense spans guaranteed a place, so a strong semantic match a common-token query would push out of the fused pool is kept (0 turns it off). Returns up to `k` `SpanHit`s, best first, each citation-ready: `span_id`, `text`, `document_id`, `doc_start` / `doc_end`, `pages`, `bbox`, `primary_tag`, `rank`, and `found_by` (`"hybrid"` and/or `"dense"`). `documents` scopes it to those source documents in the store (`None` = all, `[]` = nothing); `tag` keeps one primary tag. No reranking: compose `BGEReranker` over the hits if you want one. Raises `RuntimeError` when the workspace has no embedder. Safe to call from several threads or requests at once: it shares the workspace's one embedder, which is thread-safe.

### `aspan_search(ws: 'WorkspaceHandle', query: 'str', *, k: 'int' = 10, documents: 'Optional[list]' = None, tag: 'Optional[str]' = None, dense_floor: 'int' = 3) -> 'list'`

`span_search` off the event loop (the query embedding and the store calls block), for an async caller.

### `document_of(entity_id: 'str') -> 'str'`

The source-document id embedded in a chunk/span/unit id (`<source_doc_id>:<idx>:<hash>` -> the first, delimiter-safe segment). Empty in -> empty out.

### `decode_bbox(raw: 'Optional[str]') -> 'Optional[tuple]'`

Decode the engine's best-effort bounding box (stored as a JSON `[l,t,r,b]` string) to a `(l, t, r, b)` tuple, or None. The single canonical decoder (retires the product seam's copy).

### `source_document(document_id: 'str', *, text: 'str') -> 'Any'`

A text-only `SourceDocument` (`source_doc_id`, `text`) to pass as the `document` input of an ingestion capability that takes one (a pack's own ingestion subgraph). `build_ingestion` reads files itself and does not take a `SourceDocument`. The id should be a canonical, delimiter-safe source-doc id.

### `parse_document(document_id: 'str', path: 'Any', *, cache_dir: 'Any', metadata: 'dict | None' = None, include_hidden_sheets: 'bool' = True, tuning: 'Any' = None) -> 'Any'`

Docling-parse the file at `path` ONCE (content-hash gated + cached under `cache_dir`) into a structure-bearing `SourceDocument` -- `.parsed` carries the `DoclingDocument` so the chunker's structural pass fires on real headings, and `.text` holds the flattened text. Pass the result as the `document` input of an ingestion capability that takes one (a pack's own ingestion subgraph), or to `table_rows`; `build_ingestion` parses its source paths itself through the same cached parse. The docling parse blocks; use `aparse_document` on an event loop. A spreadsheet's hidden sheets are ingested unless `include_hidden_sheets=False` (then listed in `.skipped_hidden_sheets`). Files embedded in an Office package are extracted as `.embedded` children linked to their records (`tuning.identifier` sets the identifier rule).

### `aparse_document(document_id: 'str', path: 'Any', *, cache_dir: 'Any', metadata: 'dict | None' = None, include_hidden_sheets: 'bool' = True, tuning: 'Any' = None) -> 'Any'`

The async, deadline-bounded twin of `parse_document` (ADR-0057): runs the docling parse off the event loop so a hand-built async ingest can parse a document into a structure-bearing `SourceDocument` without blocking.

### `parse_document_bytes(document_id: 'str', name: 'str', data: 'bytes', *, cache_dir: 'Any', metadata: 'dict | None' = None, include_hidden_sheets: 'bool' = True, tuning: 'Any' = None) -> 'Any'`

`parse_document` from in-memory BYTES (an upload read from object storage), no temp file. `name` is the file name; its extension picks the format (`.pdf`, `.docx`, `.xlsx`, `.md`, ...). The parse is content-hash gated and cached under `cache_dir` exactly like the path form, and returns the same `SourceDocument`. The docling parse blocks; use `aparse_document_bytes` on an event loop.

### `pdf_page_count(source: 'Any') -> 'int'`

The number of pages in a PDF (a path or the PDF's bytes), read under the engine's PDF lock and closed before it is released (ADR-0138): pdfium is not thread-safe, so a product must not call pypdfium2 itself beside the engine's parses. Raises `ValueError` when the PDF cannot be read.

### `aparse_document_bytes(document_id: 'str', name: 'str', data: 'bytes', *, cache_dir: 'Any', metadata: 'dict | None' = None, include_hidden_sheets: 'bool' = True, tuning: 'Any' = None) -> 'Any'`

The async, deadline-bounded twin of `parse_document_bytes` (ADR-0057): runs the docling parse off the event loop.

### `find_blank_pages_with_text(cache_dir: 'Any', sources: 'Iterable[Source]' = (), *, progress: 'Optional[Callable[[int, int], None]]' = None) -> 'list[BlankPageText]'`

Audit the parse cache under `cache_dir` (the one given to `parse_document`, or to `aingest`, which keeps its parses in `parsed/`; searched recursively) for text on blank pages. `sources` are the documents' PDFs, as paths or `(name, bytes)`; files embedded in a parsed package are stored in the cache and audited without being passed. A source that is not a PDF, or has no cached parse, is skipped. `progress(done, total)` is called after each PDF. Raises `FileNotFoundError` when `cache_dir` does not exist.

### `agenerate_answer(query: 'str', evidence: 'list[EvidenceItem]', *, ws: 'Any', guidance: 'Optional[str]' = None) -> 'GeneratedAnswer'`

A grounded, cited answer to `query` over `evidence`, or an abstention. Empty evidence abstains without a model call; a citation not in the evidence is dropped, and an answer left with no valid citation becomes an abstention (no claim without a citation). `answer_kind` says whether the evidence fully supported the answer (`answered`), only partly (`partial`) or not at all (`abstained`). `guidance` adds your domain's wording to the domain-neutral method.

### `ajudge_spans(spans: 'list[tuple[str, list[tuple[str, str]]]]', condition: 'Condition', *, ws: 'Any', max_concurrency: 'int' = 8, guidance: 'Optional[str]' = None) -> 'list[RelevanceVerdict]'`

Judge whether each span addresses `condition`, concurrently, one verdict per span in order. Each span is `(text, matched)`, where `matched` lists `(property, value)` pairs already detected on the span (context for the judge, not proof; pass `[]` when there are none). Every verdict is in the closed `Relevance` vocabulary: an unreadable judgment, or one that timed out, is `uncertain` (never a fabricated `not_relevant`). `guidance` adds your domain's wording (what its categories look like) to the domain-neutral method.

### `measure_usage() -> 'Iterator[UsageTotals]'`

Accumulate the model usage of every engine call made inside the block; read the returned `UsageTotals` after it. Nesting is additive, so a task-level scope totals everything while an inner per-call scope attributes its slice. Capturing is opt-in: with no active scope, the engine records usage nowhere (zero overhead).

### `record_usage(model: 'str', *, input_tokens: 'int' = 0, output_tokens: 'int' = 0, cost: 'Optional[float]' = None, latency_ms: 'Optional[float]' = None, served_model: 'Optional[str]' = None, cached_input_tokens: 'int' = 0) -> 'None'`

Record one model call into every active scope (a no-op when none is active, so it is safe to call on every model call regardless of tracing). `cost=None` means the backend surfaced no cost (counted as `calls_without_cost`, never as $0). `model` is the engine model-id string, keyed consistently across paths; `served_model` is the model the provider reports having run, when it reports one; `cached_input_tokens`, the part of `input_tokens` it read from its cache.

### `record_sandbox_seconds(seconds: 'float') -> 'None'`

Record seconds a program ran in a sandbox into every active scope (a no-op when none is active).

### `cached_input_tokens(usage_metadata: 'Any') -> 'int'`

The input tokens a provider read from its cache, off a LangChain message's `usage_metadata`; 0 when it reports none. LangChain files the count under the service tier that served the call (`priority_cache_read`, `flex_cache_read`), or as plain `cache_read` with no tier.

### `payment_required(refused: 'PaymentRequired') -> 'Any'`

A refused call as a tool error the client shows: the top-up link in its text and in its data.

### `credits_of(paywall: 'Paywall', scope: 'Any') -> 'dict[str, Any]'`

The caller's credits, for a server's `credits` tool.

### `reserve(paywall: 'Paywall | None', pricing: 'Any', *, scope: 'Any', run_id: 'str | None', starts: 'bool' = True) -> 'str | None'`

Hold the most a priced call can cost, before it runs: its hold's key, or `None` when nothing is charged (no paywall, no price, or work nested in a charged call). Raises `PaymentRequired` when the paying account cannot cover it. `metered(..., reserved=key)` then charges that hold: a caller that hands the work to the background reserves first, so a call that cannot be paid for is refused at once.

### `check_ledger(make: 'Callable[[], CreditLedger]') -> 'None'`

The rules every `CreditLedger` keeps, checked on fresh ledgers from `make`. Raises `AssertionError` naming the rule a ledger breaks; a product runs it on its own ledger in its tests.

### `stripe_webhook(purchases: 'StripePurchases') -> 'Callable[[Any], Awaitable[Any]]'`

A Starlette endpoint for Stripe's webhook: 400 for an unsigned payload (Stripe does not retry it as valid), 500 for a purchase the settings cannot fulfil (logged; Stripe retries it once fixed), else 200.

### `metered(sink: 'UsageSink | None', *, scope: 'Any', caller: 'str | None', capability: 'str', run_id: 'str | None', paywall: 'Paywall | None' = None, pricing: 'Any' = None, starts: 'bool' = True, reserved: 'str | None' = None) -> 'AsyncIterator[Meter]'`

Meter the work inside the block, and record it to `sink` (when given) and to the call's `collected()`.

`scope` is the run's `RunScope` (or its `scope` tuple). With a `paywall` and a `pricing`, the work is charged (CR-5): held for the most it can cost before it starts -- `PaymentRequired` when the paying account cannot cover it, and nothing runs -- then settled for what it cost. `starts` says whether it starts a run (and pays `per_call`) or resumes one; `reserved` is a hold `reserve` already made for this work. Work nested inside other metered work is never charged: the outer call pays.

### `collected() -> 'Iterator[list[UsageRecord]]'`

The records made inside the block (for a served call's `_meta`).

### `meter_calls(sink: 'UsageSink | None', *, scope_for: 'Callable[[Any], Any] | None' = None, paywall: 'Paywall | None' = None, pricing_for: 'Callable[[str, dict], Any] | None' = None) -> 'Any'`

A FastMCP middleware that meters every tool call (see `metered`), and charges the priced ones.

### `with_usage(result: 'Any', records: 'list[UsageRecord]') -> 'Any'`

A FastMCP `ToolResult` (or plain data) with `records` in its `_meta`.

### `check_spend_store(make: 'Callable[[], SpendStore]') -> 'None'`

The rules every `SpendStore` keeps, checked on fresh stores from `make`. Raises `AssertionError` naming the rule a store breaks; a product runs it on its own store in its tests.

### `spend_scope(limits: 'SpendLimits | None', scope: 'Any') -> 'Iterator[None]'`

Keep every model call made inside to `limits`, for the tenant of `scope` (a run's, or its tuple). `None`: no limits of its own. Inside another scope a call keeps to both, and the same limits entered twice hold once.

### `no_room_for(model: 'str', messages: 'list') -> 'str'`

Why `model`'s next call on `messages` would pass a cap in force, or an empty string. It holds nothing, so the call may still be refused. Reads the store, so call it off the event loop.

### `add_views(server: 'Any', views: 'Mapping[str, HtmlView | PrefabView]') -> 'Any'`

Give the tools named in `views` their views on `server` (a FastMCP server): registers each view's `ui://` resource, links the tool to it, and renders a Prefab view's output. Returns `server`.

Raises `ImportError` naming `rag-wright[apps]` when a Prefab view is asked for without it, and `ValueError` when the server's name cannot be part of a `ui://` URI.

### `caller_of(token: 'Any') -> 'str | None'`

Who an access token belongs to: its subject, else its client id; `None` for no token.

### `traced_run(*, document_id: 'Optional[str]' = None, job_id: 'Optional[str]' = None, name: 'Optional[str]' = None, metadata: 'Optional[dict[str, Any]]' = None, one_trace: 'bool' = False) -> 'Iterator[None]'`

Group every generation emitted inside the block under one session -- the caller's correlation id (job/document). A no-op unless tracing is on. Flushes on exit so a short-lived run's spans are sent.

`one_trace` also puts a span over the block, so its generations are one trace, in order and nested, rather than a trace each (an agent run). Inside another such run it starts a trace apart, keeping a session of its own.

### `traced_step(name: 'str', *, metadata: 'Optional[dict[str, Any]]' = None) -> 'Iterator[None]'`

Time a NON-generation sub-step (e.g. retrieval: ArcadeDB + embedding + rerank) as its OWN Langfuse span, so its duration is separable from the generation in the same trace -- the retrieval/generation split engine issue 0048 asked for. No-op unless tracing is on. (Distinct from `subgraphs.observability.business_span`, which is an OTel-ambient span that no-ops under a Langfuse-only setup -- this one emits to Langfuse.)

### `traced_item(name: 'str', *, metadata: 'Optional[dict[str, Any]]' = None) -> 'Iterator[Any]'`

A span that is the CURRENT context, so every generation emitted inside it (any client, any coroutine of this task) nests under it -- one eval item's model calls under that item. Yields the span, to add what is learned while it is open (`None` when tracing is off). Unlike `traced_step`, whose span is not current and so groups nothing.

### `tracing_on() -> 'bool'`

_(no docstring)_

### `trace_level() -> 'str'`

_(no docstring)_

### `start_generation(*, model: 'str', input: 'Any' = None, label: 'Optional[str]' = None, role: 'Optional[str]' = None, stage: 'Optional[str]' = None, metadata: 'Optional[dict[str, Any]]' = None) -> 'Any'`

Open a Langfuse generation AT THE CALL START and return the observation (or None when tracing is off). Its `start_time` is the moment this is called, so pairing it with `finish_generation` after the call makes the span's OWN duration the real wall-clock latency. This matters because langfuse v4 has no way to back-date a start: a post-hoc emit (open + immediately end) reports a ~0s duration and the real figure survives only in metadata -- the defect engine issue 0048 hit (Langfuse's latency column read 0 for `astream_text`/`span-relevance`). `input` is captured only at `verbose`; label/role/stage go into metadata. Document/job grouping comes from the ambient `traced_run`.

### `finish_generation(gen: 'Any', *, output: 'Any' = None, usage: 'Optional[dict[str, int]]' = None, cost: 'Optional[float]' = None, latency_ms: 'Optional[float]' = None, completion_start_time: 'Any' = None, metadata: 'Optional[dict[str, Any]]' = None) -> 'None'`

Attach a completed call's results to a generation opened by `start_generation` and END it (end_time = now), so the observation's duration is the true latency. No-op when `gen` is None (tracing off). `output` captured only at `verbose`; `usage` = {"input": n, "output": n} and, when some of the input was read from a cache, `"cached_input"`: Langfuse adds a generation's usage types together, so it is sent as `input_cached_tokens` and left out of `input` there; `cost` is the provider's ACTUAL total USD (OpenRouter pass-through, not an engine price table) -> `cost_details` (None when the backend omits it, e.g. self-hosted vLLM, so Langfuse prices from its own table). `completion_start_time` (time to first token) lets Langfuse split queue+prefill from decode -- the attribution engine issue 0048 asked for. `latency_ms` is also kept in metadata (redundant with the now-correct span duration, but exact).

### `flush_tracing() -> 'None'`

Hand the engine client's buffered spans to the exporter now (a caller emitting its own generations wants a stalled run visible while it stalls). A no-op when tracing is off; never raises.

### `register_secret_patterns(patterns: 'Iterable[str]') -> 'None'`

The product's own kinds of secret, as regular expressions, in place of those registered before. They are taken out of every run record and every trace, beside the kinds the engine knows.

### `register_capability(manifest: 'CapabilityManifest') -> 'None'`

Register (or replace) one capability in the runtime ARD catalog. A product calls this for each of its domain capabilities (with an `impl_ref`); the invoker then resolves it by name with zero engine edits. The catalog starts EMPTY: the engine's own capabilities (e.g. `jev_decision`, `generation`) are registered the same way when a product uses them (their manifests are `capabilities.manifests.engine_capabilities()`).

### `agent_contracts(slug: 'str') -> 'tuple[type, type]'`

An agent capability's input and output contracts, imported from its manifest's `module:attr` pointers.

### `ainvoke_agent(name: 'str', inputs: 'dict', *, resources: 'Any', run_id: 'str | None' = None, answer: 'Any' = None, limits: 'AgentLimits | None' = None, on_event: 'Callable[[Any], Any] | None' = None) -> 'AgentResult'`

Invoke an agent capability by name (ADR-0161): `inputs` checked against its input contract, its `impl_ref` factory `(resources) -> port` called, and its output checked against its output contract.

With `answer`, resumes the suspended run `run_id` (the agent must declare `may_pause`); `inputs` is then unused. An output that is missing or does not fit is the graceful-degrade rule's: `degraded`, with the manifest's degrade value, never an exception. A pause from an agent that declares it may not pause is degraded too.

`limits` is what a nesting caller passes down (a harness worker's `agent_tool` does): past `MAX_AGENT_DEPTH` the call is degraded (`too_deep`) without running; the port is given the limits to run within. `on_event` is told each of the run's events as it happens (the port must take it: the harness's `AgentCapability` does).

### `aread_agent(name: 'str', run_id: 'str', *, resources: 'Any', limits: 'AgentLimits | None' = None) -> 'AgentResult'`

Where an agent capability's run `run_id` got to, read back as `ainvoke_agent` would have returned it: for a caller that started it and comes back later (the MCP `status` tool). The port must have a `read`. `limits.scope` reads it under that scope, as it was run (a run of another scope is not found).

### `answer_as(contract: 'type', text: 'str', *, model_id: 'str') -> 'dict | None'`

`text`, an agent's answer in words, put into `contract`'s fields by one structured call through the model-profile seam (client-side tag parsing, ADR-0045; flat contracts), as plain data; `None` when it cannot be.

### `load_pack(module_name: 'str') -> 'None'`

Load a capability PACK by module name -- the module's `register()` adds its canonical slugs and registers its manifests (+ any engine capabilities it builds on). A product's own pack plugs in the same way.

### `engine_capabilities() -> 'tuple[CapabilityManifest, ...]'`

The manifests of the engine's GENERIC capabilities (generation, the RLM skills, vision-to-text, the decision model, span relevance judgment, ontology derivation and its review loop). Opt-in, like every capability: the engine ships an empty catalog.

### `register_canonical_slugs(slugs) -> 'None'`

Add a pack's canonical capability slugs to the registration whitelist (idempotent).

### `canonical_capability_slugs() -> 'frozenset[str]'`

The current canonical capability slugs: the engine's plus those of every loaded pack.

### `check_tiling(chunk_id: 'str', text: 'str', spans: 'Sequence[Span]') -> 'None'`

A segmenter's spans must tile `text` in order, byte-faithfully, under the `span_id` scheme.

### `check_units(spans: 'Sequence[Span]', units: 'Sequence[Unit]') -> 'None'`

A grouper's units must use known spans, each at most once, in document order, indexed 0..k-1.

### `check_extraction(unit: 'Unit', extraction: 'UnitExtraction') -> 'None'`

Provenance (FR-S.4), wherever the facts live -- on nodes or on edges (ADR-0124): every node or edge that carries a `span_id` must cite a span of its unit, every `confidence` must be a `ConfidenceTag`, and a non-empty extraction must cite at least once. Nodes without a `span_id` are shared vocabulary (value or taxonomy nodes) and are allowed beside a cited fact.

### `build_ingestion(extractor: 'Extractor', *, segmenter: 'Optional[Segmenter]' = None, span_tagger: 'Optional[SpanTagger]' = None, unit_grouper: 'Optional[UnitGrouper]' = None, boundary_decider: 'Optional[BoundaryDecider]' = None, writer: 'Optional[RecordWriter]' = None, tuning: 'Optional[IngestionTuning]' = None, embedder: 'Any' = None, chunk_model: 'Optional[str]' = None, progress: 'Callable[[str], Any]' = functools.partial(print, flush=True), document_hook: 'Optional[DocumentHook]' = None, unit_representative: 'Optional[UnitRepresentative]' = None, chunk_discoverer: 'Any' = None, units_hook: 'Optional[UnitsHook]' = None) -> 'IngestionPipeline'`

The engine's generic ingestion pipeline: pass your `extractor` (a `Unit` -> `UnitExtraction`) and override any other hook you need; `tuning` sets the thresholds of the default hooks. `embedder` (an `encode_batch` object) defaults to the workspace's ingest embedder; `chunk_model` is used only to refine an over-cap section. `document_hook(ws, source_document, chunks)` is awaited once per document after its records are written (e.g. a domain's entity graph); its return value is ignored. `units_hook(ws, source_document, units)` is awaited at the same point with the document's extraction units (e.g. `ontology_flagger`, which flags the terms the pack does not cover into the workspace's review queue). `boundary_decider` (a `BoundaryDecider`: candidate line texts -> "starts a new unit?" per text) is handed to the unit grouper to settle the boundaries its rules are unsure of; None = the grouper's own rules only. `unit_representative` (a `UnitRepresentative`: a unit's member spans -> the one that represents it) sets each unit's `anchor` and leading tag after grouping -- e.g. the operative sentence rather than a heading; None = the grouper's own choice. `chunk_discoverer` (a `BoundaryDiscoverer`) sets the chunk-boundary rule; None = the engine default (structural boundaries, `chunk_model` refining only over-cap sections), and `default_chunk_discoverer(guidance=...)` is that default with your domain's wording. Returns an `IngestionPipeline`; run it with `await pipeline.aingest(ws, sources, cache_dir=...)`.

### `default_chunk_discoverer(chunk_model: 'Optional[str]' = None, *, guidance: 'Optional[str]' = None) -> 'Any'`

PS-R5b: the engine's default chunk-boundary rule (structural boundaries first; `chunk_model` refines only an over-cap section, through a domain-neutral prompt) with your domain's `guidance` added to that prompt (e.g. what a coherent unit is in your documents). Pass it as `build_ingestion(chunk_discoverer=...)`.

### `aevaluate_ingestion(sources: 'Sequence[Union[str, Path, IngestSource]]', *, cache_dir: 'Union[str, Path]', tuning: 'Optional[IngestionTuning]' = None, segmenter: 'Optional[Segmenter]' = None, unit_grouper: 'Optional[UnitGrouper]' = None, table_labels: 'Optional[list[dict[str, Any]]]' = None, span_tagger: 'Optional[SpanTagger]' = None, unit_representative: 'Optional[UnitRepresentative]' = None, unit_labels: 'Optional[dict[str, list[dict[str, str]]]]' = None, progress: 'Optional[Callable[[str], Any]]' = None) -> 'IngestionEvaluation'`

`evaluate_ingestion` for a running event loop (a web backend, a worker): the same checks and result, with documents run `tuning.document_concurrency` at a time (parse and segment off the loop) and, when `progress` is given, `[evaluate] start N=<n>`, `[evaluate] <i>/<n> <document> ok|error: <reason>` and `[evaluate] done passed=<bool> failures=<k>` lines. Results keep the order of `sources`; `IngestionEvaluation.to_dict()` is the JSON-ready result.

### `evaluate_ingestion(sources: 'Sequence[Union[str, Path, IngestSource]]', *, cache_dir: 'Union[str, Path]', tuning: 'Optional[IngestionTuning]' = None, segmenter: 'Optional[Segmenter]' = None, unit_grouper: 'Optional[UnitGrouper]' = None, table_labels: 'Optional[list[dict[str, Any]]]' = None, span_tagger: 'Optional[SpanTagger]' = None, unit_representative: 'Optional[UnitRepresentative]' = None, unit_labels: 'Optional[dict[str, list[dict[str, str]]]]' = None) -> 'IngestionEvaluation'`

Measure the ingestion hooks' structural fidelity on YOUR sample documents, before trusting them. Runs parse, chunk, segment and group only (no store, no model calls) with the default hooks or the `segmenter` / `unit_grouper` you pass, under `tuning`. Checks: spans tile the text, table rows stay whole, spans respect layout items, no bare-heading spans, headings start units, tables stay whole (or split per row for a record table), no page furniture in units, full coverage, units within the cap. `table_labels` (`[{"pattern": <regex on the header row>, "label": "record" | "block"}]`, first match wins) also checks each table's mode. Returns an `IngestionEvaluation`; tune `IngestionTuning` until `passed`.

Labelling (PS-R4): pass your `span_tagger` (and any `unit_representative`) with `unit_labels`, the gold `{<document file name>: [{"text": <a snippet that occurs in exactly one unit>, "label": <expected label, "" for none>}]}`, and `labels` (a `LabelEvaluation`) reports each gold unit's label against it: accuracy, per-label results, confusion pairs. The tagger is yours, so it may call models; nothing else does.

Inside a running event loop (a web backend), await `aevaluate_ingestion` instead.

### `load_gold_set(source: 'Union[str, Path, IngestSource]', mapping: 'GoldMapping', *, name: 'str', version: 'str', provenance: 'Provenance' = 'hand', local_only: 'bool' = True, sheet: 'Optional[str]' = None, description: 'str' = '') -> 'GoldSet'`

Read a gold set from an expert's CSV, XLSX or JSONL file (a path, or an `IngestSource` holding an upload's bytes) through `mapping`. `provenance` is every item's unless the mapping names a provenance column; `sheet` reads one XLSX sheet (hidden ones too). Raises `GoldImportError` on anything that would make the gold wrong.

### `aload_gold_set(source: 'Union[str, Path, IngestSource]', mapping: 'GoldMapping', *, name: 'str', version: 'str', provenance: 'Provenance' = 'hand', local_only: 'bool' = True, sheet: 'Optional[str]' = None, description: 'str' = '') -> 'GoldSet'`

`load_gold_set` off the event loop, for a web backend.

### `score_classification(gold: 'Gold', predictions: 'Mapping[str, Any]', *, floor: 'float', k: 'int' = 1, top1_floor: 'Optional[float]' = None, exclude: 'Collection[str]' = (), name: 'str' = 'classification') -> 'ScorerResult'`

Scorer 1. `expected`: a label, or several (multi-label). A prediction: a label, a ranked list or `{label: score}`. Gate: every class's recall@k reaches `floor` (classes in `exclude`, e.g. a no-label class, are reported but not gated) and, with `top1_floor`, top-1 accuracy reaches it. Diagnostics: per-class recall@k, their mean, top-1 accuracy, tags per item (the precision cost of k), confusion pairs (gold vs top prediction), errors.

### `score_candidate_choice(gold: 'Gold', predictions: 'Mapping[str, Any]', *, recall: 'float', precision: 'float', coverage: 'float', match: 'Callable[[Any, Any], bool]' = lenient_match, name: 'str' = 'candidate_choice') -> 'ScorerResult'`

Scorer 8. `expected`: `{"values": [[key, value], ...], "ignore": [value, ...]}` (`ignore`: values the gold cannot settle, dropped from the output before scoring), or just the list of `[key, value]`. A prediction: `{"candidates": [value, ...], "values": [[key, value], ...]}`. Gate: coverage (expected values found among the candidates), value-level recall (an expected value chosen under its key) and precision (a chosen value that is expected under that key). Diagnostics: the counts, values per item, coverage misses, errors.

### `lenient_match(a: 'Any', b: 'Any') -> 'bool'`

Normalised (spaces collapsed, case and edge punctuation ignored), either one containing the other.

### `score_retrieval(gold: 'Gold', predictions: 'Mapping[str, Any]', *, k: 'int', recall: 'float', relevant_grade: 'int' = 1, ndcg_k: 'int' = 10, also_recall_at: 'Sequence[int]' = (), name: 'str' = 'retrieval') -> 'ScorerResult'`

Scorer 2. `expected`: the relevant ids, or `{id: grade}`. A prediction: ids, best first. Gate: mean recall@k, relevant = grade >= `relevant_grade`. Diagnostics: graded nDCG@`ndcg_k` (never gated), recall at each of `also_recall_at`, per-item recall@k. An item with nothing relevant is left out of the means and listed in `no_relevant` (recall is undefined, not perfect).

### `score_relational(gold: 'Gold', predictions: 'Mapping[str, Any]', *, recall: 'float', k: 'Optional[int]' = None, by: 'Optional[str]' = None, name: 'str' = 'relational') -> 'ScorerResult'`

Scorer 6. `expected`: the answer set (ids). A prediction: the ids reached (`k` keeps only the first k of a ranked answer; None = all). Gate: mean recall over the answer sets. Diagnostics: the mean per value of the item metadata key `by` (e.g. hops), precision (reached ids that are answers; over-reach, never gated), the answers not reached. An item with an empty answer set is left out and listed in `no_answers`.

### `score_extraction(gold: 'Gold', predictions: 'Mapping[str, Any]', *, recall: 'float', precision: 'float', average: 'str' = 'micro', normalize: 'Optional[Callable[[Any], str]]' = None, match: 'Optional[Callable[[str, str], bool]]' = None, name: 'str' = 'extraction') -> 'ScorerResult'`

Scorer 3. `expected` and a prediction: the items (e.g. names, requirements). Items are normalised (`normalize`, default: spaces collapsed, case and edge punctuation ignored) and matched (`match`, default: either one containing the other); an item listed twice after normalising counts once. Gate: recall (expected items extracted) and precision (extracted items that are expected), APART; `average` "micro" pools the counts, "macro" averages per item (an item that extracted nothing has precision 0). Diagnostics: F1, misses, extras, recall by input length (up to four equal groups, shortest first). An item with no expected items is left out and listed in `no_gold`.

### `score_judgment(gold: 'Gold', predictions: 'Mapping[str, Any]', *, actionable: 'Any', precision: 'float', recall: 'float', by: 'Optional[str]' = None, score_label: 'Any' = None, name: 'str' = 'judgment') -> 'ScorerResult'`

Scorer 4. `expected`: the verdict. A prediction: the verdict, or `{"verdict": ..., "score": p}` with `p` the probability that the verdict is `score_label`. Gate: precision (alert fatigue) and recall (missed) of the `actionable` verdict, APART -- for a judge that refutes other outputs, recall is its error-catch rate. Diagnostics: accuracy, false-alarm rate (actionable called on a non-actionable item -- a judge's false refutes), per-class recall, the same rates per value of the metadata key `by` (e.g. provenance), and with `score_label` calibration: per score bin, how often the expected verdict is `score_label`. A missing verdict is an error: wrong, and never the actionable verdict.

### `score_generation(gold: 'Gold', predictions: 'Mapping[str, Any]', *, citation_recall: 'float', abstention: 'float', grounded: 'float', judgments: 'Optional[Mapping[str, bool]]' = None, name: 'str' = 'generation') -> 'ScorerResult'`

Scorer 5. `expected`: the gold answer texts (or `{"answers": [...]}`); none = the right response is to abstain. A prediction: the generated answer (`answer`, `citations` = evidence ids, `abstained` or `answer_kind`) with the `evidence` it was given (`{id: text}`). Gates: citation recall over the answerable items (gold answers whose normalised text is inside the cited evidence; an abstention recalls nothing), correct abstention (abstained iff nothing to answer), groundedness over the answers (citations that point at the given evidence; an answer with no citation is ungrounded). `judgments` (`{id: supported}`, from an LLM judge the caller ran) are reported, never gated. A missing prediction is an error: wrong, never an abstention.

### `score_ingestion(evaluation: "'IngestionEvaluation'", *, label_accuracy: 'Optional[float]' = None, name: 'str' = 'ingestion') -> 'ScorerResult'`

Scorer 7: an `evaluate_ingestion` result as a scorer result. Gate: every structural check held and, with `label_accuracy`, the unit-labelling accuracy reaches it. Diagnostics: the failures, the warnings, a line per document, the unlabelled tables and the labelling results (per label, confusions).

### `arun_eval(gold: 'GoldSet', task: 'Task', scorers: 'Sequence[Scorer]', *, repeats: 'int' = 1, concurrency: 'int' = 8, progress: 'Optional[Callable[[str], Any]]' = None, task_name: 'Optional[str]' = None, models: 'Sequence[str]' = (), langfuse: 'Optional[bool]' = None, langfuse_client: 'Any' = None, run_name: 'Optional[str]' = None) -> 'EvalReport'`

Run `task` on every item of `gold`, `repeats` times, `concurrency` jobs at a time, and score each repeat with `scorers` (`(gold, {item id: output}) -> ScorerResult`, e.g. `functools.partial(score_judgment, ...)`). `progress` receives `[eval] start N=<jobs> (...)`, `[eval] <i>/<N> <item id> r<k> ok|error: <reason>` and `[eval] done passed=<bool> errors=<n> flips=<n>`. `task_name` and `models` are recorded in the report. `langfuse` (None = `RAG_EVAL_BACKEND`, default local) runs it on the Langfuse backend, with `langfuse_client` (default: a client from the environment) and `run_name` (default: the task name and the time). Returns the `EvalReport`.

### `run_eval(gold: 'GoldSet', task: 'Task', scorers: 'Sequence[Scorer]', **kwargs: 'Any') -> 'EvalReport'`

`arun_eval` from synchronous code. Inside a running event loop (a web backend), await `arun_eval`.

### `rescore_eval(report: 'EvalReport', gold: 'GoldSet', scorers: 'Sequence[Scorer]') -> 'EvalReport'`

Score a saved report's outputs again (new scorers, thresholds or a corrected gold) without calling the task.

### `score_answers(gold: 'GoldSet', predictions: 'Mapping[str, Any]', *, right: 'Right', share: 'float' = 1.0) -> 'ScorerResult'`

A scorer of any answers `right` can judge. Gate: the share of cases that are right, at least `share`. A case with no answer is not right. Diagnostics: the ids of the wrong ones, and of those with no answer.

### `checked_by(checks: 'Mapping[str, Right]', otherwise: 'Optional[Right]' = None) -> 'Right'`

The check each item names in `metadata["check"]`, as the function that judges it; `otherwise` judges the items that name none, against what they expect.

### `compare_evals(gold: 'GoldSet', before: 'EvalReport', after: 'EvalReport', right: 'Right') -> 'EvalComparison'`

What changed for each case of `gold` between two reports. The reports may hold more cases, so two runs of the whole set can be compared on each part of `hold_back`; neither calls the task again. Raises `ValueError` for reports of two different sets or versions, or with a case of `gold` missing.

### `hold_back(gold: 'GoldSet', share: 'float' = 0.3) -> 'tuple[GoldSet, GoldSet]'`

`gold` in two: the cases to work with, and about `share` of them to keep unseen until the change is finished. Items of one `group` stay together. A case is always on the same side, however many are added later.

Raises `ValueError` when a side would be empty, as one can be with a handful of groups.

### `table_rows(source_document: 'Any') -> 'list[TableRow]'`

Every data row of every table in a parsed document (`parse_document` output), in document order.

### `review_items(proposal: 'OntologyProposal', *, sure: 'float' = 0.5) -> 'list[ReviewItem]'`

Everything in `proposal` a person decides (OD-10a).

### `apply_decisions(proposal: 'OntologyProposal', decisions: 'list[ReviewDecision]') -> 'OntologyProposal'`

`proposal` with `decisions` applied (a copy; the input is untouched) and recorded (OD-10a).

### `emit_additions(proposal: 'OntologyProposal') -> 'str'`

The additions `.ttl` (OD-8): new terms, covered wordings and the schema proposals as `eng:` declarations.

### `ontology_flagger(seed: 'Sequence[str]', *, embed: 'Optional[Embed]' = None, judge: 'Optional[Judge]' = None, decide: 'Any' = None, structured: 'Any' = None, model: 'Optional[str]' = None)`

A `build_ingestion(units_hook=...)` that flags, per document, the terms its units name and the pack (`seed`, `.ttl` paths) does not cover. Defaults: the workspace's embedder, `jev_judge()`, `jev_decide()` for placement and the workspace's structured-reasoning model for Propose. About one Propose call per unit and a few decision-model calls per term.

### `flag_terms(ws: 'Any', flags: 'Sequence[TermFlag]', *, embed: 'Optional[Embed]' = None, judge: 'Optional[Judge]' = None, lang: 'str' = 'en') -> 'list[TermFlag]'`

Merge `flags` into the workspace's queue and return the entries they wrote. A flag joins the entry with its key, else (with `embed` and `judge`) the entry the matcher calls the same term; a flag whose entry is decided (rejected or accepted) is dropped, so a rejected term is never flagged again.

### `term_flags(ws: 'Any', *, status: 'Optional[str]' = 'pending') -> 'list[TermFlag]'`

The workspace's queue: the entries with `status` (None: every entry), most supported first.

### `set_flag_status(ws: 'Any', key: 'str', status: 'str') -> 'TermFlag'`

Record a reviewer's decision on one entry (`pending`, `accepted` or `rejected`).

### `update_term(ws: 'Any', decision: 'ReviewDecision', *, seed: 'Sequence[str]', namespace: 'str', embed: 'Optional[Embed]' = None, decide: 'Optional[Decide]' = None, lang: 'str' = 'en') -> 'TermDelta'`

Apply `decision` to the pending queue entry whose key is `decision.id` (see the module docstring). Placement costs one decision-model call, and only for an accepted class or value given no parent.

### `term_deltas(ws: 'Any', *, seed: 'Sequence[str]' = ()) -> 'list[TermDelta]'`

The workspace's applied decisions, oldest first, each with the pack terms it relies on; given the pack (`seed` `.ttl` paths), each marked with those the pack no longer has (see the module docstring).

### `term_additions(ws: 'Any', *, seed: 'Sequence[str]' = ()) -> 'str'`

Every delta's additions as one `.ttl` (merge it into the pack, as `emit_additions`' output is); given the pack (`seed`), without the deltas incompatible with it, each logged as a warning.

### `question_coverage(ws: 'Any', question: 'str', *, seed: 'Sequence[str]', embed: 'Optional[Embed]' = None, judge: 'Optional[Judge]' = None, decide: 'Any' = None, structured: 'Any' = None, model: 'Optional[str]' = None) -> 'QuestionCoverage'`

How much of `question` the pack covers; its uncovered terms flagged (see the module docstring). Defaults as the ingestion flagger's: the workspace's embedder and structured-reasoning model, `jev_judge()`, `jev_decide()`. One Propose call and a few decision-model calls per term.

### `postgres_ddl(conninfo: 'str', *, schema: 'str' = 'public') -> 'str'`

The DDL a live PostgreSQL database declares in `schema` (OD-9b), read from its catalog: its enum types, then each table with its columns (typed), keys and checks, and comment; a database and its `pg_dump --schema-only` import as the same terms. Pass it (with `infer_postgres`'s statements, once reviewed) as a derivation request's `ddl`, `dialect="postgres"`: the connection stays with the caller. Needs the `postgres` extra (psycopg 3).

### `infer_postgres(conninfo: 'str', *, schema: 'str' = 'public', sample: 'int' = 1000, timeout_ms: 'int' = 30000, decide: 'Optional[Decide]' = None, concurrency: 'int' = 8) -> 'list[str]'`

What only the data shows (OD-9b), as `ALTER TABLE` statements for review, each with its evidence as a comment.

An undeclared reference: a column whose sampled distinct values a table's key holds (at least `MIN_CONTAINMENT`), confirmed by a join returning a row. Where its name settles which key (`_pick`), no model; where several keys hold its values and its name names none of them (a role, `support_rep_id`, `reports_to`), the decision model (`decide`, default Jev) chooses among those tables or none, kept at `PICK_AT` or above. An undeclared closed list: a text column with at most `VALUE_SET_MAX` distinct values over at least ten times as many sampled rows. Reads at most `sample` rows of a column, in a read-only session with a statement timeout; writes nothing. A failed decision leaves its column unresolved (logged).

### `build_capability_mcp(slug: 'str', *, resources: 'WorkspaceHandle | None' = None, resources_for: 'Callable[[Any], Any] | None' = None, scope_for: 'Callable[[Any], Any] | None' = None, auth: 'Any' = None, name: 'str | None' = None, usage: 'UsageSink | None' = None, paywall: 'Paywall | None' = None, tasks: 'bool' = True) -> 'FastMCP'`

Build a FastMCP server exposing the catalogued capability `slug` as one MCP tool, driven by its ARD manifest.

The tool is named for the capability (its canonical slug -- stable + discoverable), titled with the manifest display name, and described by the manifest description. It takes one `inputs` dict (the capability's input contract) and dispatches through the engine invoker, returning the result as JSON.

**Tenancy, as the harness's servers have it (ADR-0159).** One tenant: pass `resources`, the bound workspace. Many: pass `scope_for(access_token)` (a `RunScope`) and `resources_for(scope)`, and `auth` (a FastMCP auth provider): each call's scope comes from its token, never from an argument, and with `auth` a call without one is refused. An agent capability runs, is answered and is read back under the caller's scope.

Every call is metered (ADR-0162): its `UsageRecord` goes to `usage` when given, and back in the result's `_meta` under `USAGE_META`. With a `paywall`, a priced capability (its manifest's `pricing`) is charged from the caller's credits, a call the caller cannot cover is refused with the paywall's top-up link, and a `credits` tool reads the caller's balance. A run started with `wait: false` is held for before it goes to the background (so one the caller cannot cover is refused at once) and charged when it ends. `tasks=False` serves no tool as an MCP task.

Raises `KeyError` for an unknown slug; `ValueError` for a non-invokable kind, for both `resources` and `resources_for`, or for `auth` without `scope_for`.

### `build_catalog_mcp(slugs: 'Iterable[str]', *, resources: 'WorkspaceHandle | None' = None, resources_for: 'Callable[[Any], Any] | None' = None, scope_for: 'Callable[[Any], Any] | None' = None, auth: 'Any' = None, name: 'str' = 'rag-wright-capabilities', usage: 'UsageSink | None' = None, paywall: 'Paywall | None' = None, tasks: 'bool' = True, views: 'Mapping[str, HtmlView | PrefabView] | None' = None) -> 'FastMCP'`

`build_capability_mcp` for several capabilities on one server: each its own tool (an agent its three). `views` (`{tool name: HtmlView | PrefabView}`, ADR-0164) shows a tool's result in a view on hosts that support MCP Apps.

### `scope_resolver(scope_for: 'Callable[[Any], Any] | None', auth: 'Any') -> 'Callable[[], Any]'`

The call's scope, from its access token, for every tool of a server (`None` with no `scope_for`).
