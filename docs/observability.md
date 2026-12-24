# Engine LLM observability — Langfuse emission contract (issue 0017)

Date: 2026-09-05 (updated 2026-10-07: default model, the decision model and OCR, correlation scope; 2026-12-06: the
reference pack left the engine, ADR-0150, taking its litellm path and its per-document correlation with it). The engine owns its model calls, so it owns their instrumentation. This is the **emission
contract** the product queries against — the engine WRITES generations to Langfuse; it is **not** a read API
(the product queries Langfuse's own REST/v3 API directly).

---

## Activation (two independent gates, BOTH required)

1. `RAG_TRACE_LEVEL` ∈ {`off` (default), `generations`, `verbose`}.
2. `LANGFUSE_PUBLIC_KEY` + `LANGFUSE_SECRET_KEY` (+ `LANGFUSE_HOST`) configured.

Activation gates on real **configuration**, never on importability (langfuse and its transitive
`opentelemetry-sdk` being installed says nothing about intent). Levels:
- `off` — nothing emitted.
- `generations` — model id, token usage, cost (where available), latency, and metadata. **No prompt/response text.**
- `verbose` — the above **plus** the input prompt and output text.

Tracing never breaks a model call: every langfuse touch degrades to a no-op on error.

**No secret is sent, at either level.** Before anything goes to Langfuse the engine takes out what it knows to be a secret:
the values of this process's own settings (an environment variable named as a key, a token, a secret or a password), the
common kinds of key, and the values of fields named as one, by the same rules as a run's record. That covers prompts,
replies, metadata, the text of an error that ends a step, and what an eval on the Langfuse backend sends. Name your own
kinds once, at start-up; they count for records and traces alike:

```python
from rag_wright.api import register_secret_patterns

register_secret_patterns([r"ACCT-\d{8}"])
```

- A secret in plain words is not found, nor one inside an image. A trace at `verbose` still holds your customers' text.
- A value that cannot be checked is not sent; the trace says so in its place.
- It covers what goes through the engine. What your product gives its own Langfuse client is yours to clean:
  `Redaction().of(value)` from `rag_wright.api` applies the same rules.
- It costs about 30 ms for a 200 KB prompt, at `verbose` only.

---

## What is emitted

**One Langfuse `generation` per completed model call.** Emitted at the two points every call funnels through:

| path | covers | `metadata.stage` |
|---|---|---|
| `models.seam.astream_text` (LangChain streaming) | answer generation, query understanding, query constraint extraction, and a pack's own free-text calls | `astream_text` |
| `models.seam.build_structured` (forced structured output, `.ainvoke`/`.invoke`) | the relevance judge (`span-relevance`) and every other forced-schema caller (issue 0025) | `build_structured` |

### Fields (the contract)

| field | meaning |
|---|---|
| `name` | the call-site **label** (ADR-0058), e.g. `span-relevance`, `query-constraints` |
| `model` | the engine model id the call was made with; by default every role uses the Qwen3.8-27B profile `qwen3.8-27b-modal-or` (`models/profiles.py`), unless a `RAG_MODEL_*` override names another |
| `usage_details` | `{"input": <prompt tokens>, "output": <completion tokens>}` |
| `cost_details` | `{"total": <USD>}` — the provider's **actual** reported cost, passed through on **both paths**: `astream_text` via the cost-capturing streaming client (issue 0021), `build_structured` via the raw response's `token_usage.cost` (issue 0025). `cost` is None (→ Langfuse prices from its table) only when the backend does not surface it (e.g. self-hosted vLLM) |
| `metadata` | `label`, `role`, `stage` (`astream_text`\|`build_structured`), `latency_ms`, `document_id` (inside `traced_run`), + any caller metadata |
| `input` / `output` | prompt / completion text — **only at `verbose`** |

---

## Correlation (cost per document / per job)

The engine sets no correlation on its own: per-document correlation was wired only in the contract reference
pack's corpus driver, which left the engine with it (ADR-0150). A document ingested with
`build_ingestion(...).aingest(...)` emits its generations, and each API invoke (`ainvoke_subgraph`, `invoke_model`)
is timed as an `invoke:<name>` span, but they carry no `document_id` / `job_id`. For per-document or per-job cost,
wrap the call in `traced_run(document_id=..., job_id=...)` from `rag_wright.api` (langfuse `propagate_attributes`),
which stamps every generation emitted inside the block; `traced_step(name)` times a step of your own as a span.

- **`session_id`** = `job_id` if given, else `document_id`.
- **`metadata.document_id`** = the `document_id` given to `traced_run`.

**An agent run is one trace.** `AgentDoor`, `start_run` and the other doors open one `agent-run` span in a session that is
the run id, with every model call nested under it in order. A worker with a `pattern` adds a span for each attempt,
`worker/member`, over that member's calls, with why it was chosen, how it ended and what it cost. A resume, or a later
turn, is another trace of the same session. An agent used as a tool keeps a trace and a session of its own: Langfuse
gives a trace one session, so sharing its caller's would count its spend as the caller's. `traced_run(one_trace=True)`
and `traced_item(name)` do the same for work of your own.

So the queries the product runs:
- **Cost per document** (no job id): group generations by `session_id` (= document_id).
- **Cost per document** (with job id): filter generations by `metadata.document_id`.
- **Cost per job**: group by `session_id` (= job_id).

Cost-per-document is one Langfuse query; no bespoke script, no engine read API.

---

## Pricing (product-owned)

Token counts and call volume are real as soon as generations emit. When the provider reports the actual cost
(OpenRouter does, on both paths) it is passed through in `cost_details` and needs no price table. Where it does
not (for example a self-hosted vLLM endpoint), add a price row to the deployment's Langfuse for each model you serve
(self-hosted Langfuse ships none for these models), using your provider's current rates.

**Cached input** (tokens a provider read from its prompt cache, at a lower price) is counted where the provider reports
it: `cached_input_tokens` on `measure_usage()`, on each `by_model` row and on a `UsageRecord`, always as part of
`input_tokens`. In Langfuse it is `input_cached_tokens`, and `input` leaves it out, because Langfuse adds a generation's
usage types together. If you price models in Langfuse yourself, give `input_cached_tokens` a price too.

**A profile's price is for planning, not for what was spent.** `ModelProfile.price` is the maker's price, and
`expected_cost(input_tokens, output_tokens)` is `None` for a model with no price, which means unknown and never free. The
same model can cost many times more at another provider, so the price is a bound only on a profile whose routing sets it
as a ceiling (`extra_body={"provider": {"max_price": ...}}` on OpenRouter), as `deepseek-v4.1-flash`, `qwen4-35b` and
`gemini-4-neon` do.

---

## Coverage & caveats

- Covered: `astream_text` (the dominant path) and `build_structured`. Any remaining direct
  `build_model(...).invoke` caller is not yet instrumented (add the same `record_generation` pattern if one is
  found).
- Decision-model (Jev) calls are traced as `decision` generations (PS-99), and a VLM OCR conversion as one generation,
  since docling makes the page requests itself. Both are metered in-band by `measure_usage()`: Jev calls with the tokens and cost the endpoint reports, OCR as one
  uncosted call per page (`calls_without_cost`). Use `measure_usage()` for the full call count of an ingest.
- Token classes to expect: **per-document / per-chunk** calls (an over-cap section's chunk refinement; these scale
  with text size) and **per-unit** calls from your pack's extractor (small, times the number of units). Where the
  extractor asks the decision model instead, those are `decision` generations.
- Reference: `models/tracing.py` (emitter, `traced_run`), `models/seam.py::astream_text`, `api/invoke.py` (the
  `invoke:<name>` spans).
