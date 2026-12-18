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

## What to check when you adopt it

- **Views are keyed by tool name**, not operation name. A name no worker's tool has is refused when the agent is built.
- **A tool with a Prefab view returns its drawn view to any caller.** Read its `content` text when another view calls
  it.
- **The run event carries the tool's whole output.** If an output can be very large, tell us the size you see.
