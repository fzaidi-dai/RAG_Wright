# Migrating to 0.25.0: DeepSeek Flash by default, full run records, spend caps, worker patterns and views in your chat

For a product building on the engine (TexWright, RuleWright). **A product that installs the engine editable from a
checkout runs this as soon as it lands on `main`.** Run `uv lock` and `uv sync` first: the dependencies changed. Most
products need no code change; section 1 lists what changes underneath you. Up to date with `main` on 2026-12-25.

## 1. What can change with no code change of yours

| Change | Who is affected | What to do |
|---|---|---|
| **Every role defaults to `deepseek-flash`** (ADR-0165), was `qwen3.8-27b-modal-or`. It reaches OpenRouter's `~deepseek/deepseek-flash-latest`, which follows each new DeepSeek Flash release (`deepseek/deepseek-v4.1-flash-1214` today), text and images. | Code that relies on the default without naming a model: your ingestion, queries and agent tiers move to DeepSeek. | To stay on Qwen, set `RAG_MODEL_ALL=qwen3.8-27b-modal-or` (or per role, or `EngineConfig.models`). For an eval or a production run that must not move with a new release, pin `deepseek/deepseek-v4.1-flash-1214`. **A product with a tuned gold set should pin a dated build**: TexWright's behaviour gold fell from 20/26 to 14/26 with every instruction unchanged, between 2026-12-16 and 2026-12-19, when the alias moved from `-1017` to `-1214`. |
| **A harness run is traced whether or not you pass `settings`** to `start_run`, `resume_run` or `read_run`. Before, a run started without them emitted no generation. | Products with tracing on (`RAG_TRACE_LEVEL` and Langfuse keys) that started runs without `settings`: their runs now appear in Langfuse. | None. With tracing off nothing is emitted, as before. |
| **A tool-call turn's traced output carries its tool calls** (harness recorder and `agent_chat_model`), where it was empty. A worker's final report is now readable in the trace. | Code that reads generation outputs back from Langfuse and expects a string. | Accept a dict (`text`, `tool_calls`) for a turn that called tools. |
| **Decision-model calls (`jev_decision`) and vision OCR are traced** as generations (`stage="decision"`, `stage="vlm_ocr"`). | Dashboards counting generations. | None. |

**Dependencies**

| Change | Who is affected | What to do |
|---|---|---|
| **Pydantic 2.14 or later is required** (was 2.0), and `atif` 2.x is a new dependency. | Every product. | `uv lock` and `uv sync`; lift any pin of your own below 2.14. |

**How a run ends and what it counts**

| Change | Who is affected | What to do |
|---|---|---|
| **A run stopped by a tier's cap on model or tool calls reads `partial`**, where it read `complete`. A later turn that was cut off no longer reads `complete` on an earlier turn's answer. | Code that branches on `RunOutcome`. | Expect `partial` where a cut-off run used to pass for finished. |
| **`AgentDoor(entry="worker")` reads `complete` when the worker ends on its report**, a `blocked` one included; it read `partial`. | Products that open a worker directly. | Read the report's `status` and `need` to tell `done` from `blocked`. |
| **`AgentDoor(entry="orchestrator")` takes its first step with its own model**, not the decision model's shortcut, so it can ask the person when a question is open (ADR-0146). Beneath a chat-manager nothing changes. | Products that open the orchestrator directly. | Expect more questions back, and one more model call on a clear request. `RoutingThresholds.d2` has no effect there. If you call `build_orchestrator` yourself with no tier above it, pass `opens_the_run=True`. |
| **A model call counts towards the budget when it starts**, and is given back if it fails. An agent used as a tool counts against its caller as it goes. | Runs with workers or sub-calls side by side, which could pass the budget together. | If runs now stop earlier, raise `RunBudget`. |

**State kept between calls**

| Change | Who is affected | What to do |
|---|---|---|
| **A worker's interpreter or sandbox closes when its run pauses or ends**, however it ends. | A program that relied on its variables after a person's answer. | Keep what must last in files, with `keep_across_pause` on the sandbox profile; it now holds through `AgentDoor`. A snapshot the provider has deleted costs the worker its files, not the run. |
| **With no store given, large results held by reference last as long as the in-memory checkpointer.** They were lost after a person's answer or on the next turn. | A long-running server with neither a store nor a checkpointer of its own: its memory grows. | Pass a durable `store` and `checkpointer` when you serve. |
| **The door's default in-memory checkpointer reads back only types it was told of.** A worker entry's report types are named for you. | Products that keep types of their own in the run's state. | Keep plain data there, or pass a checkpointer that allows your types. |

**Tools and grading**

| Change | Who is affected | What to do |
|---|---|---|
| **A worker with two tools of one name is refused when the agent is built**, and a served operation counts as held only by the tool built for it. | Products using `McpToolSurface` or `CombinedSurface`. | Take only the tools you use with `McpToolSurface.connect(..., only=[...])`. |
| **The LLM grader judges only the rules the decision model left unsettled**, not the whole tier, and the decision model reads less: the last 6 turns and the answer's first 20 sentences. | Products that grade runs. | Read `graded_by` on each criterion; one verdict may now mix them. |

**Traces and usage**

| Change | Who is affected | What to do |
|---|---|---|
| **An agent run is one Langfuse trace**, where each model call had its own. A resume or a later turn is another trace of the same session. A nested agent's calls are no longer recorded twice. | Dashboards that count traces, or that corrected for the double count. | Count generations, or group by session. |
| **Secrets are taken out of everything sent to Langfuse**, at every trace level, and a failed step sends its error's text without the stack. | Anyone who read stacks in Langfuse. | Read stacks in your own logs. Add your own patterns with `register_secret_patterns`. |
| **Cached input is counted**, as part of `input_tokens`. In Langfuse it is `input_cached_tokens`, and `input` leaves it out. | Products that price models in Langfuse themselves. | Give `input_cached_tokens` a price. |
| **The model calls an `rlm` worker's programs make are traced.** | Dashboards counting generations. | None. |
| **The decision profile `jev-latest` works**: it named a model that does not exist. It now also has a fallback. | Products that selected it. | None. |

## 2. New, and optional

- **Views in your own chat (ADR-0166).** `AgentDefinition(views={tool name: HtmlView | PrefabView})` gives a tool its
  view. Your chat and every MCP host show the same view: pass the same mapping to `build_operations_mcp(views=)`.
  - **What the chat gets.** A viewed tool's result reaches your chat as a `view` run event (`tool`, `call_id`,
    `input`, `kind`, `output`, `text`). It does not pass through the model.
  - **Two back-end routes.** `AgentDoor.view_resource(tool)` returns the page and its sandbox settings.
    `AgentDoor.call_from_view(context, tool, arguments)` runs a tool the view calls, scoped, metered and priced with
    `AgentDoor.tool_pricing`.
  - **Where to start.** The reference host is `examples/chat_with_views.py`; the `building-an-mcp-app` skill,
    section 6a, walks through it.
  - **Views are keyed by the name a tool is called by.** A name no worker's tool has is refused when the agent is
    built.
- **MCP servers as tools (ADR-0166).** `McpToolSurface.connect({name: connection}, headers_for=...)` and
  `CombinedSurface(own, served)` give your workers tools served over MCP.
  - **Credentials.** Each call sends the caller's own headers, never a shared credential.
  - **Views.** A served tool's view arrives in `surface.views`.
  - **View-only tools** (`visibility: ["app"]`) are never offered to the model, but `call_from_view` reaches them.
- **Every capability kind over MCP (ADR-0166).**
  - A `function` capability with an `impl_ref` is invoked by name (`ainvoke_function`) and served as a tool by
    `build_catalog_mcp`.
  - An `agent_skill` with `skill_ref="package:path/SKILL.md"` is served as an MCP prompt and the resource
    `skill://<slug>/SKILL.md`.
- **A full record of every run (ADR-0169).** Off until you name a folder in `RAG_TRAJECTORY_DIR` or register a store
  with `register_trajectory_store`: `FileTrajectories`, `PostgresTrajectories` (the `rag-wright[postgres]` extra) or
  your own. **It holds the full text of the run**, so it is your tenant's data; secrets of the common kinds are taken
  out. See [the harness guide](../../harness.md), section 7.
- **Evals from failed runs.** `record_verdict` says how a run turned out, `judged_turns` collects the wrong answers,
  `write_cases` and `load_cases` take them through a reviewer, `agent_task` runs your agent on them, and
  `compare_evals` says what a fix changed. See [Evals](../../evals.md).
- **Spend caps (ADR-0168).** `AgentDoor(spend=SpendLimits(...))` bounds what model calls cost in a day, a week or a
  month, for the deployment and each tenant. Every model used under a cap needs a `price` in its profile, and the
  default `deepseek-flash` has none: name a model that does, such as `deepseek-v4.1-flash`.
- **Worker patterns (ADR-0167).** `worker_spec(pattern=Route(...))` chooses a model for each task, and `Cascade(...)`
  tries a cheap one first. The run events gain `member` and `dispatch`, which name models and carry cost: decide what
  your browser is sent. The example is `examples/worker_patterns.py`.
- **Model profiles** can hold `price`, `context_tokens`, `input_kinds` and `agent_call_timeout_s`, for a model whose
  thinking passes the 60 s limit on one call. New profiles, none of them a default: `deepseek-v4.1-flash`, `qwen4-35b`
  and `gemini-4-neon`.
- **`AgentDoor.ask(earlier=...)`** starts a run from a conversation held elsewhere.
- **Grading again without a run**: `Grading(on_recording=)` hands back what a grade was taken from, `regrade` grades it
  again, and `rules_per_call` sets how many rules one decision-model call carries.
- **`ModelUsage.served_models`**: `measure_usage()` records which model the provider says served each engine model id's
  calls, so a score that moves after a new release can be traced to the model rather than your code. Each id is recorded once per release (a streamed agent turn had recorded it doubled, `"<id><id>"`, before PS-106).

## 3. Upgrading

1. Bump `rag-wright` to `0.25.0` (or pull `main` for an editable install), then `uv lock` and `uv sync`.
2. Decide per product whether DeepSeek Flash is your default; if not, set `RAG_MODEL_ALL` as above.
3. Search your code for `RunOutcome`, `entry="worker"`, `entry="orchestrator"` and `build_orchestrator`, and check each
   against section 1.
4. Re-run your evals once on the new default and pin the dated id in the ones that gate a release.
