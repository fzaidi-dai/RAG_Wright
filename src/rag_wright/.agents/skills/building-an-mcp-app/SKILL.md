---
name: building-an-mcp-app
description: How to give the tools a product serves over MCP an interactive view (MCP Apps, the `io.modelcontextprotocol/ui` extension that Claude, ChatGPT, VS Code and others host) on the RAG_Wright engine - when a view pays off and when text is enough, Prefab views versus the product's own HTML, the tool and view pair, the CSP and sandbox, theming from the host, the engine's run view for the agent, display modes, consent, and testing in a real host. Load before adding a view to an operation, a capability or the agent, or when a view does not render, cannot reach a domain, or a host shows only text.
---

# Building an MCP App on the engine

An MCP App is a tool whose result a host shows as a small interactive page inside the conversation, instead of
text. The page runs in a sandboxed iframe, gets the tool's typed result from the host, and can call the server's
tools, post into the chat and open links through the host. A host without the extension shows the tool's text, so
every tool still answers in words.

The engine attaches views; the product writes them (ADR-0164). These paths are in the engine repository: the plan and
its measured results (`docs/specs/mcp-apps/plan.md`) and the worked example (`examples/mcp_app.py`, served with
`uv run python examples/mcp_app.py`).

## 1. When a view pays off

| A view helps | Text is enough |
|---|---|
| Many rows to scan, sort or filter (a table, a list of findings) | One fact, one sentence, one number |
| A choice or a form (approve, pick, fill fields) the user acts on | A question the model can ask in words |
| A run that takes minutes (progress, a question back, the result) | A call that returns at once |
| A chart, a map, a document with its highlights | Prose the model will summarise anyway |

A view does not replace the text answer: the model reads the text, the person sees the view.

## 2. Pick the kind of view, per tool

| | `PrefabView` | `HtmlView` |
|---|---|---|
| What you write | `render(output)` returning Prefab components (`DataTable`, `Form`, `Metric`, charts, `Tabs`, ...), and `text(output)` | Your own HTML page, with its CSP and permissions |
| Install | `rag-wright[apps]` (Prefab, pinned) | Nothing |
| Looks like | Prefab's components, following the host's theme | Whatever you build; reuse your web front end's components |
| Start with it when | You want a table, form or chart today | Prefab cannot draw it, or the product already has its components |

Start with Prefab and move a tool to its own page when Prefab falls short. One server can mix both.

```python
from rag_wright.api import HtmlView, PrefabView, ViewCSP, add_views

add_views(server, {
    "findings": PrefabView(render=lambda out: DataTable(columns=COLUMNS, rows=out["rows"], search=True),
                           text=lambda out: f"{len(out['rows'])} findings"),
    "report": HtmlView(html=Path("views/report.html"), csp=ViewCSP(resource_domains=["https://cdn.jsdelivr.net"])),
})
```

The engine's builders take the same mapping: `build_operations_mcp(..., views=...)` and
`build_catalog_mcp(..., views=...)`. `add_views` works on any FastMCP server, and the server's name becomes part of
each view's address (`ui://<server>/<tool>.html`), so it must be letters, digits, `.`, `_` or `-`.

## 3. The tool and view pair

- **The tool returns typed data**, the view draws it. Keep the data the view needs in the output (the rows, the
  ids to act on), not only prose.
- **Always a real text answer.** For a Prefab view give `text(output)`; without it the text is the output as JSON.
  Never register a tool with FastMCP's own `app=True`: its text is `[Rendered Prefab UI]`, and a server with views
  refuses it.
- **Tools the view calls** (refresh, approve, page) are ordinary tools. `visibility=["app"]` hides one from the
  model, but it is **not a security boundary**: the server cannot tell who called, so the tool keeps its own checks.
  On the engine's servers every call, from the model or from a view, runs the caller's scope, metering and paywall,
  and is charged once.
- **Several tools can share one page** with `HtmlView(page="name")`; the view tells them apart by the result.

## 4. Writing your own page

Use the official SDK, pinned: `@modelcontextprotocol/ext-apps` (MIT). Its `App` connects to the host:

```js
import { App, applyHostStyleVariables, applyDocumentTheme }
  from "https://cdn.jsdelivr.net/npm/@modelcontextprotocol/ext-apps@2.1.0/dist/src/app-with-deps.js";
const app = new App({ name: "my-view", version: "1.0.0" });
app.ontoolresult = ({ structuredContent }) => draw(structuredContent);
app.onhostcontextchanged = (ctx) => { applyDocumentTheme(ctx.theme); applyHostStyleVariables(ctx.styles?.variables); };
await app.connect();
```

- **Call back** with `app.callServerTool({ name, arguments })`; **post into the chat** with
  `app.sendMessage({ role: "user", content: [{ type: "text", text }] })`; **open a link** with
  `app.openLink({ url })` (a sandboxed page cannot navigate itself).
- **A message a view posts says what the person wants**: one button per follow-up ("Explain the sources", "Check
  the other reports"), each sending its intent and the ids it concerns. Claude, reviewing a live run, found a bare
  "Follow up on: <question>" left it guessing which call to make next.
- **Theme from the host**: use its CSS variables (`--color-text-primary`, `--color-background-primary`, ...) with a
  fallback, so the page matches light and dark hosts.
- **Write text with `textContent`**, never `innerHTML` with data from a tool.
- **Size** follows the content (the SDK reports it); `app.requestDisplayMode({ mode: "fullscreen" })` asks for more
  room where the host allows it.

## 5. The CSP and the sandbox

A view may reach only the origins it declares (`ViewCSP`: `connect_domains` for fetch, `resource_domains` for
scripts, styles, images and fonts, `frame_domains`, `base_uri_domains`). With none, every connection is blocked.

- A page loading the SDK from jsDelivr declares `resource_domains=["https://cdn.jsdelivr.net"]`.
- **Prefab's renderer loads from jsDelivr** by default, and the engine declares it. For a customer that blocks
  CDNs, set `PREFAB_BUNDLED_RENDERER=1` on the server: the renderer is served self-contained (about 7 MB, no
  domain). `PREFAB_RENDERER_URL` points at a copy you host.
- Browser permissions (`camera`, `microphone`, `geolocation`, `clipboard_write`) are asked for, not granted; the page
  must work without them.
- A host's inspector may report blocked `eval` in a view that loads the SDK: the bundle probes whether it may use
  `eval` and works without it (seen in MCPJam, 2026-12-17). Do not widen the CSP to silence it.

## 6. The agent's run view

`build_agent_mcp(door, ..., view=True)` shows `ask`, `answer` and `status` in the engine's own page: where a run is,
its question answered in place, the answer with its links, and "Explain how it got this" back into the chat. A run started with
`wait: false` is followed by the view itself, polling `status`, while the model sees only `running`. Write your own
`HtmlView` for the agent's tools when the product needs more (its sources as cards, its own actions).

## 6a. Your own chat as the host (ADR-0166)

When your product's chat runs the engine's agent itself, it is the host:

1. **Views.** Put the views on the definition, keyed by the name each tool is called by:
   `AgentDefinition(..., views={...})`. Pass the same mapping to `build_operations_mcp(views=definition.views)`, so
   Claude and your chat show the same view.
2. **Events.** Stream the run with `door.ask(..., on_event=...)`. A `view` event carries `tool`, `call_id`, `input`,
   `kind`, `output` and `text`. A turn can also end on a question (`result.waiting_on`), and the next message
   answers it with `door.answer`.
3. **Two back-end routes.** `door.view_resource(tool)` returns the page and its `_meta.ui`.
   `door.call_from_view(context, tool, arguments)` runs a tool the view calls, with the request's scope, metered and
   priced (`tool_pricing`).
4. **The front end.** Use the SDK's host side (`AppBridge` and `PostMessageTransport` from
   `@modelcontextprotocol/ext-apps/app-bridge`, pinned):
   - Render the page in an iframe with `sandbox="allow-scripts"` and a CSP built from `_meta.ui.csp`.
   - In `oninitialized`, send `sendToolInput` and `sendToolResult` (the event's `text` and `output`).
   - Route `oncalltool` to your call route.
   - Make `onmessage` your next turn.
   - Resize on `onsizechange`.
   - Tear a view down when the same tool shows a newer one in the turn: a worker that searches five times would
     otherwise stack five views.

`examples/chat_with_views.py` (its pages are in `examples/chat_with_views_data/`) is all of this in one file, tested
by `tests/harness/test_chat_with_views_example.py`. It ran live in Chrome:
- a Prefab table and the product's own page rendered;
- the page called a tool back;
- the page's message became a turn;
- a paused run was answered.

A Prefab-viewed tool called from another view returns its drawn view, so read its `content` text there, not its
`structuredContent`.

## 7. Testing

1. **Hermetic:** with `fastmcp.Client(server)`, check each tool's `_meta.ui`, read each `ui://` page, and call each
   tool to check its text and its `structuredContent`.
2. **In a real host, locally:** serve over HTTP (`server.run_http_async(port=...)`) and connect MCPJam
   (`npx @mcpjam/inspector`, a version a few weeks old). Its Tools page calls a tool; **views render only in its
   Chat**, where a model calls the tool. Its own models need no key. To have the model your users run call the
   tools (an OpenRouter model, for example), sign in to MCPJam and add the key under Organization → AI providers;
   MCPJam keeps it with your organization, and its chat never reads `.env`. The model then appears under "Your
   providers" in a pane's model picker (tested with DeepSeek Flash, 2026-12-19: both views, the filter and the
   follow-up button).
3. **In the hosts your users have:** Claude or ChatGPT reach a remote server (with OAuth, `docs/harness.md`). Hosts
   differ in display modes, consent prompts and what they defer; check each one you ship to.

## 8. Known limits

- Host support for individual features varies; the text answer is what every host shows.
- A tool served as an MCP task gets no Prefab rendering (its result arrives later); give such a tool an `HtmlView`.
- The run's result carries no structured sources, so the run view links the URLs in the answer's text.
- **Not yet tried in a host** (2026-12-17): display modes other than inline (fullscreen, picture-in-picture, a
  host's sidebar), and tools a view exposes to the host itself (the SDK's `onlisttools` / `oncalltool`, which Claude
  lists as widget tools: filtering a view by document, expanding a citation). Check them in your host before relying
  on them.
