# For TexWright: MCP App views in your own chat, and your capabilities as MCP servers

**Engine:** `main` from 2026-12-18 (in 0.25.0 when released) · **Decided in:** ADR-0166 · **Plan:**
`docs/specs/chat-views/plan.md`

Your chat runs the engine's chat manager in your own UI, so your UI is the MCP Apps host. Tool results can now show as
interactive views inside your chat: your own components, Prefab, or both. You write a view once, and it shows in
your chat and in Claude or ChatGPT when a customer connects there.

## The streams to read

| Stream | What it gave you | Read |
|---|---|---|
| Harness over MCP | your agent served as MCP tools (`build_agent_mcp`), long runs, OAuth | ADR-0159, `docs/specs/harness-mcp/plan.md` |
| Agent capabilities | an agent as a capability, invoked and served by name | ADR-0160, ADR-0161, `docs/specs/agent-capabilities/plan.md` |
| MCP credits | metering and the paywall on every served call | ADR-0162, `docs/specs/mcp-credits/plan.md` |
| MCP Apps | views on served tools (`HtmlView`, `PrefabView`, `add_views`) | ADR-0164, `docs/specs/mcp-apps/plan.md` |
| Chat views (new) | the views in your own chat; MCP servers as worker tools; every kind servable | ADR-0166, `docs/specs/chat-views/plan.md` |

## Views in your chat, in five steps

1. **Declare the views on your definition**, keyed by the name each tool is called by:
   `AgentDefinition(..., views={"find_swatches": HtmlView(html=..., csp=ViewCSP(...)), "list_mills":
   PrefabView(render=..., text=...)})`.
   - Use `HtmlView` to reuse your own components: a page built from them that reads the tool's output.
   - Use `PrefabView` for a quick table or form (the `rag-wright[apps]` extra).
   - Mix the two freely, per tool.
2. **Stream turns with `door.ask(..., on_event=...)`.**
   - A `view` event carries `tool`, `call_id`, `input`, `kind`, `output` and `text`. The model never sees it.
   - A turn may end on a question (`result.waiting_on`). Send the next message with `door.answer`.
3. **Add two back-end routes:**
   - `door.view_resource(tool)` returns the page plus its CSP and permissions.
   - `door.call_from_view(context, tool, arguments)` runs a tool the view calls. It runs under the signed-in user's
     scope, metered, and priced through `tool_pricing` with your paywall.
4. **In the front end, use the MCP Apps SDK's `AppBridge`** (`@modelcontextprotocol/ext-apps/app-bridge`, pinned):
   - Render each page in a sandboxed iframe, with a CSP built from its `_meta.ui.csp`.
   - On initialisation, send the event's input and result.
   - Route the view's tool calls to your route.
   - Make its messages the next turn.
   - Keep one view per tool per turn.
5. **Give the same `views` mapping to `build_operations_mcp(views=definition.views)`**, so Claude and ChatGPT show
   them too.

`examples/chat_with_views.py` does all five in one file. Its pages are in `examples/chat_with_views_data/`. It was
tested live in Chrome:
- a Prefab table and an HTML page rendered;
- the page called a tool back;
- the page's message became a turn;
- a paused run was answered.

The `building-an-mcp-app` skill, section 6a, has the details.

## Your capabilities as MCP servers

**Serving them:**

| What | How |
|---|---|
| Your operations (your tool surface) | `build_operations_mcp(surface, only=..., scope_for=..., resources_for=..., views=...)` |
| Subgraph, model, function and agent capabilities | `build_catalog_mcp([...])`. A `function` now needs only an `impl_ref`. |
| Your skills | `build_catalog_mcp`, given each skill's `skill_ref="package:path/SKILL.md"`: an MCP prompt and `skill://<slug>/SKILL.md` |
| The agent itself | `build_agent_mcp(door, ...)` |

**Using them back from your own agent.** `served = await McpToolSurface.connect({"mills": {"transport":
"streamable_http", "url": ...}}, headers_for=lambda context: {"authorization": f"Bearer {token_for(context)}"})`.
Then:
- Use `CombinedSurface(your_surface, served)` as the definition's `surface`.
- Give a worker `served.build(context, resources, only=["mills.<tool>"])`.
- Add `served.views` to your `views`.

Each call carries the signed-in user's own credentials, never a shared one. A third party's MCP App renders in your
chat the same way as your own.

## Your code against this (surveyed 2026-12-18, read-only)

Converting is configuration for most of what you have. Five things in your code need a decision or a change first.

| What you have | Serve it with | What it needs |
|---|---|---|
| The agent's 11 read operations (`OperationSurface`, `agent_tools()`: `count-records`, `measure-records`, `rank-by-count`, `filter-trials`, `query-records`, `bulk-case-dossiers`, `similar-by-document`, `similar-by-case`, `settings-by-precedent`, `compare-cases`, `search-reports`) | `build_operations_mcp(OperationSurface(), only=..., scope_for=..., resources_for=...)` | Nothing new. Choose `only` and the prices. |
| The 7 `texwright_*` capabilities (5 subgraphs, 2 models), all with an `impl_ref` | `build_catalog_mcp([...])` | An `input_contract` on each, or callers get untyped inputs. The three ingestion subgraphs write to the store and the two models are ingestion helpers, so serving them to outside agents is a choice, not a default. |
| The agent | `build_agent_mcp(door, ...)` | An `AgentDoor` over `DEFINITION`. Today chat runs through `agent/asking.py`, not a door. |
| Your SKILL.md files | — | Nothing to serve: they are development guides, not domain skills. |

**Decisions and changes first:**

1. **Operations off the agent surface.** The 9 writes and `case-dossier`, `open-document`, `draft-inquiry`, `saved-inquiry`, `list-saved-inquiries` and `upload-batch` are unreachable through `OperationSurface`. Its `build` and `exposed_names` come from `agent_tools()`, which drops every write by construction (AC-17), so `only` cannot widen it.
   - **To serve them,** use a second surface over the whole registry, served by its own `build_operations_mcp`.
   - **The writes are a product decision.** Serving one means another agent can make a change no person in TexWright confirmed. Our recommendation is to keep the writes off any served surface until the intake slice and sign-in exist.
   - **`open-document` returns the whole file.** Give it a page or an excerpt first.
2. **Identity.** A served call's scope comes from its access token (`scope_for(token)`), and there is no sign-in yet: chat keys a run by the client's session id. Until PR-35 brings real identity:
   - `scope_for` can only be `context_for(<session or constant>)`;
   - `McpToolSurface`'s `headers_for` could only forward the shared Basic credential, which the engine's rule (no shared credential) is there to stop.

   Treat real per-user auth as the prerequisite for serving anything beyond a trusted internal client. `build_agent_mcp` and the builders already take `auth=` with OAuth when you have it.
3. **Scope does not restrict data in your operations.** Your tools ignore `context` and `resources`; the single-tenant workspace is resolved through your seam. That is right for one pilot tenant. For a second tenant, the operations must read the tenant from the run's context.
4. **Your chat has no run stream.** `POST /api/chat` returns `Answered` when the run ends, so a `view` event has nowhere to go.
   - **What views need:** stream the turn with `door.ask(..., on_event=...)` (server-sent events, as `examples/chat_with_views.py` does) and render `view` frames in `Chat.tsx`.
   - **What it also gives you:** live progress, not just `RunState`.
   - **This is the biggest piece of work, and it is yours.** The engine side is done.
5. **Large results.** `filter-trials` is capped only by the agent wrapper's defaults (`AGENT_DEFAULTS`). A served tool, or a `view` event, carries what the operation returns. Cap the operation itself.

**Where your components fit:**
- `DataTable`, `Provenance`, `DocumentView`, `CaseDossier`, `SimilarCases` and `CaseComparison` are natural `HtmlView` pages for `query-records`, `bulk-case-dossiers`, `similar-by-case` and `compare-cases`.
- Build each as its own small page that reads the tool's output through the MCP Apps SDK's `App`. The rest of your bundle doesn't go into the view's sandbox.
- Prefab covers quick tables, such as `count-records` and `rank-by-count`.

## What to check when you adopt it

- **Views are keyed by tool name**, not operation name. A name no worker's tool has is refused when the agent is built.
- **A tool with a Prefab view returns its drawn view to any caller.** Read its `content` text when another view calls
  it.
- **The run event carries the tool's whole output.** If an output can be very large, tell us the size you see.
