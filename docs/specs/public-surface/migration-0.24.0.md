# Migrating to 0.24.0: MCP Apps views, openai 3, the ARD v0.91 skill type, and DeepSeek V4.1 Flash 1214

For a product building on the engine (TexWright, RuleWright). It covers everything since 0.23.0: views on the tools a
product serves over MCP (MCP Apps, MA-0 to MA-5, ADR-0164), openai 3 support, ARD v0.91's media type for skills
(ARD-091), and two more registered DeepSeek ids. **A product that installs the engine editable from a checkout runs it
as soon as it lands on `main`.** No code change is required; section 1 lists what can change underneath you.

## 1. What can change with no code change of yours

| Change | Who is affected | What to do |
|---|---|---|
| **openai 3 is allowed** (`openai>=2.26,<4`, was `<3`). A fresh `uv lock` may move you to openai 3, which builds its HTTP layer on `httpx2` (`openai.DefaultAsyncHttpxClient` now subclasses `httpx2.AsyncClient`). The engine's per-event-loop client subclasses openai's own, so it works on both majors (the full suite passes on 2 and 3). | Code of yours that subclasses, constructs or type-checks openai's HTTP client against `httpx`. | Check such code, or hold openai 2 in your own `pyproject.toml` (`openai<3`) until you have. |
| **langchain-openai 1.8 and langchain-core 1.9** are allowed with it. langchain-openai 1.8 raises `OpenAIInvalidRequestError` for a bad request, a subclass of `openai.BadRequestError`. | A test that matches the exception's class name exactly. | Catch `openai.BadRequestError` (it still matches), or compare with `isinstance`. |
| **A cancelled model call is recorded as abandoned** in the harness recorder under langchain-core 1.9 (it reports the cancellation through `on_llm_error`). | A test counting recorded attempts after cancelling a run. | None; the count is what it was under 1.8. |
| **Skills are published to ARD as `application/agent-skills+md`** (ARD v0.91, section 3.3), was v0.9's `application/ai-skill+md`. | Code that reads the engine's ARD records and filters skills by media type. | Match the new type (or both). |

## 2. New, and optional

Each is additive: existing signatures only gained keyword arguments with defaults.

- **Views on served MCP tools** (`rag_wright.api`, ADR-0164). A host that supports MCP Apps (Claude, ChatGPT, VS Code,
  MCPJam) shows a tool's result in a view inside the conversation; any other host shows the tool's text.
  - `PrefabView(render=..., text=...)`: the output drawn as Prefab components (tables, forms, metrics, charts). Needs
    the new extra **`rag-wright[apps]`** (`prefab-ui>=0.22,<0.23`). Its renderer loads from jsDelivr, declared in the
    view's CSP; `PREFAB_BUNDLED_RENDERER=1` serves it self-contained for a customer that blocks CDNs.
  - `HtmlView(html=..., csp=ViewCSP(...), permissions=..., page=...)`: your own page, which can reuse your web
    front end's components; no extra needed.
  - `add_views(server, {tool: view})` on any FastMCP server, and `views=` on `build_operations_mcp` and
    `build_catalog_mcp`. A call from a view runs the same scope, metering and paywall as any call and is charged once;
    a tool with a view still answers in text (a server with views refuses Prefab's `[Rendered Prefab UI]`
    placeholder, so register Prefab tools through `PrefabView`, not FastMCP's own `app=True`).
  - `build_agent_mcp(door, ..., view=True)`: the engine's run view for the agent's `ask`, `answer` and `status`
    (where a run is, its question answered in place, its answer with its links, a follow-up into the chat).
  - The skill **`building-an-mcp-app`** (link it into your `.claude/skills/` as the others) and the worked example
    `examples/mcp_app.py` in the engine repository. Tested live in MCPJam and in claude.ai behind `mcp_auth` (the OIDC
    proxy).
- **DeepSeek V4.1 Flash 1214** (`deepseek/deepseek-v4.1-flash-1214`) and OpenRouter's moving alias
  `~deepseek/deepseek-flash-latest` have model profiles, driven like `deepseek/deepseek-v4.1-flash` (throughput
  routing; reasoning off on the free-text path only). Choose them by configuration (`RAG_MODEL_<ROLE>` or the
  workspace's `EngineConfig.models`). **Pin the dated id for evals and production**: the alias moves to the next
  release without notice, so a changed score could be the model rather than your code. Note the price: 1214 costs
  about 3 times the input and 1.25 times the output rate of `deepseek/deepseek-v4.1-flash`.

## 3. Upgrading

1. Bump `rag-wright` to `0.24.0` (or pull `main` for an editable install) and `uv lock`.
2. If the lock moved openai to 3, check section 1; to stay on 2, add `openai<3` to your own dependencies.
3. For views, add `rag-wright[apps]` if you use Prefab, re-link the engine's skills so `building-an-mcp-app` appears,
   and read the skill before giving a tool a view.
