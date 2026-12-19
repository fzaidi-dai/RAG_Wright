# Migrating to 0.25.0: DeepSeek Flash is the default model, every model call is traced, and views show in your own chat

For a product building on the engine (TexWright, RuleWright). **A product that installs the engine editable from a
checkout runs this as soon as it lands on `main`.** No code change is required; section 1 lists what changes underneath
you.

## 1. What can change with no code change of yours

| Change | Who is affected | What to do |
|---|---|---|
| **Every role defaults to `deepseek-flash`** (ADR-0165), was `qwen3.8-27b-modal-or`. It reaches OpenRouter's `~deepseek/deepseek-flash-latest`, which follows each new DeepSeek Flash release (`deepseek/deepseek-v4.1-flash-1214` today), text and images. | Code that relies on the default without naming a model: your ingestion, queries and agent tiers move to DeepSeek. | To stay on Qwen, set `RAG_MODEL_ALL=qwen3.8-27b-modal-or` (or per role, or `EngineConfig.models`). For an eval or a production run that must not move with a new release, pin `deepseek/deepseek-v4.1-flash-1214`. **A product with a tuned gold set should pin a dated build**: TexWright's behaviour gold fell from 20/26 to 14/26 with every instruction unchanged, between 2026-12-16 and 2026-12-19, when the alias moved from `-1017` to `-1214`. |
| **A harness run is traced whether or not you pass `settings`** to `start_run`, `resume_run` or `read_run`. Before, a run started without them emitted no generation. | Products with tracing on (`RAG_TRACE_LEVEL` and Langfuse keys) that started runs without `settings`: their runs now appear in Langfuse. | None. With tracing off nothing is emitted, as before. |
| **A tool-call turn's traced output carries its tool calls** (harness recorder and `agent_chat_model`), where it was empty. A worker's final report is now readable in the trace. | Code that reads generation outputs back from Langfuse and expects a string. | Accept a dict (`text`, `tool_calls`) for a turn that called tools. |
| **Decision-model calls (`jev_decision`) and vision OCR are traced** as generations (`stage="decision"`, `stage="vlm_ocr"`). | Dashboards counting generations. | None. |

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
- **`ModelUsage.served_models`**: `measure_usage()` records which model the provider says served each engine model id's
  calls, so a score that moves after a new release can be traced to the model rather than your code. Each id is recorded once per release (a streamed agent turn had recorded it doubled, `"<id><id>"`, before PS-106).

## 3. Upgrading

1. Bump `rag-wright` to `0.25.0` (or pull `main` for an editable install).
2. Decide per product whether DeepSeek Flash is your default; if not, set `RAG_MODEL_ALL` as above.
3. Re-run your evals once on the new default and pin the dated id in the ones that gate a release.
