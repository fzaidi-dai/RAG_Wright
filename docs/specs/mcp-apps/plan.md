# MCP Apps: interactive views on the tools a product serves

**Status:** COMPLETE 2026-12-17 · **Builds on:** ADR-0117 (the generic capability MCP adapter), ADR-0159 (the
harness over MCP, its OAuth), ADR-0162 (credits and metering) · **Decided in:** ADR-0164

## Why

MCP Apps (SEP-1865, extension `io.modelcontextprotocol/ui`, stable since 2026-01-26) lets a tool show its result as
an interactive view inside the conversation, instead of text. Claude (web and desktop), ChatGPT, VS Code with
GitHub Copilot, Goose, Cursor, Postman and MCPJam host it; which features each host supports still varies.

A product on the engine serves its operations, its capabilities and its agent over MCP already. It should be able to
give any of those tools a view (a table, a form, a run's progress, an approval) without learning FastMCP's internals,
and without the view weakening tenancy or metering.

## How it works (the parts the engine touches)

- **Negotiation:** the host advertises `extensions["io.modelcontextprotocol/ui"]` with
  `mimeTypes: ["text/html;profile=mcp-app"]`. Every tool must still return a useful text `content`, for hosts
  without the extension.
- **A tool's view:** `_meta.ui.resourceUri` names a `ui://` resource. `_meta.ui.visibility` is `["model"]`,
  `["app"]` (hidden from the model, callable only by the view) or both (the default).
- **The view:** an HTML resource of type `text/html;profile=mcp-app`, rendered by the host in a sandboxed iframe.
  Its `_meta.ui` declares a CSP (`connectDomains`, `resourceDomains`, `frameDomains`, `baseUriDomains`; with none
  declared, every network connection is blocked), `permissions`, a sandbox `domain` and `prefersBorder`.
- **The flow:** the view sends `ui/initialize`; the host answers with its context (theme, style variables, display
  mode, size, locale, platform). The host then sends the call's `tool-input-partial`, `tool-input`, and
  `tool-result` or `tool-cancelled`. While shown, the view may call this server's tools (`tools/call`), read
  resources, post a user message (`ui/message`), add to the model's context (`ui/update-model-context`), open a
  link, change display mode (inline, fullscreen, picture-in-picture) and report its size. The host may ask the user
  to approve a call the view makes.

## What exists

- FastMCP 3.4.6 (installed) implements the extension: `FastMCP.tool(app=...)` and `FastMCP.resource(app=...)`;
  `fastmcp.apps`: `AppConfig` (`resource_uri`, `visibility`, `csp`, `permissions`, `domain`, `prefers_border`),
  `ResourceCSP`, `ResourcePermissions`, `UI_EXTENSION_ID`, `UI_MIME_TYPE`; `FastMCPApp(name)`, a provider whose
  view-called tools keep stable names when servers are mounted; `Context.client_supports_extension`. A `ui://`
  resource is served with the MCP App MIME type automatically.
- Prefab views: `@mcp.tool(app=True)` returning Prefab components, from FastMCP's `apps` extra
  (`fastmcp-slim[apps]` requires `prefab-ui>=0.18.0`, no upper bound; `prefab-ui` 0.22.0 is the latest).
  Not installed here.
- The engine's three MCP builders, all FastMCP servers returning typed results (`structured_content`):
  `rag_wright.api.mcp.build_catalog_mcp` (capabilities by name), `rag_wright.harness.mcp.build_operations_mcp` (a
  product's typed operations) and `rag_wright.harness.mcp.build_agent_mcp` (the agent: questions back, long runs,
  MCP tasks). They carry the caller's tenancy (`scope_for`), OAuth (`auth=`) and the paywall (ADR-0162).
- Nothing lets a product attach a view to a tool these builders serve.

## Decisions proposed (ADR-0164)

1. **The engine owns the mechanism; the product owns the view.** The engine attaches views to served tools,
   registers their resources and keeps the guarantees below. The product writes the view: Prefab components or its
   own HTML. The engine ships no domain view.
2. **A view is chosen per tool**, and one server can mix them:
   - **Prefab:** the tool returns Prefab components (FastMCP's `app=True`). The quickest start: tables, forms,
     status cards and approvals with no HTML.
   - **Custom HTML:** the product's own page as a `ui://` resource, with its CSP and permissions. For what Prefab
     cannot do, and for a product that already has its own components (TexWright's front end).
   - **None:** text only, as today.
3. **Prefab is an optional extra, `rag-wright[apps]`**, pulling `fastmcp[apps]` with `prefab-ui` bounded at both
   ends (the range the engine is tested on, as openai's is; `tests/arch/test_dependency_bounds.py`). The core
   install does not change. Asking for a Prefab view without the extra fails when the server is built, naming the
   extra; custom HTML never needs it.
4. **A view changes nothing about who may call what, or what it costs.** `visibility=["app"]` is no security
   boundary: the server cannot tell a call the view made from one the model made. So a call from a view goes
   through the same `scope_for`, OAuth, metering and paywall as any call, and is charged once.
5. **A tool with a view still answers in text.** Its `content` is a useful text answer, and its typed result goes
   in `structuredContent` for the view. The text is all a host without the extension sees.

## Tasks

Each task ends with its own approval gate and a live test.

| Id | What | Verify |
|---|---|---|
| MA-0 | **Ground Prefab before building on it** (no code): install `fastmcp[apps]` in a scratch environment; confirm the Prefab API (components, `app=True`, how a Prefab view calls back into the server); whether its renderer loads from a CDN (a domain a view's CSP must allow, and one a host or customer may block); how far it follows the host's theme; its licence; the version range to pin. Add `prefab-ui` to the grounding index. | A short note added to this plan; the user decides whether decision 3 stands |
| MA-0 result | done 2026-12-17, no engine code (a scratch environment with `fastmcp[apps]==3.4.6`, which resolved `prefab-ui` 0.22.0, Apache-2.0). **API:** `@mcp.tool(app=True)` returning a Prefab component (64 of them: `DataTable`, `Form`, `Metric`, charts, `Dashboard`, `Tabs`, `Mermaid`, ...); FastMCP makes one renderer resource per tool, `ui://prefab/tool/<hash>/renderer.html`. A view calls back through Prefab actions: `CallTool`, `SendMessage`, `UpdateContext`, `RequestDisplayMode`, `ReadResource`, `DownloadFile`. **CDN:** by default the renderer is a 471-byte page loading `renderer.js` from `cdn.jsdelivr.net`, pinned to the installed version, and FastMCP adds that origin to the view's CSP itself. `PREFAB_BUNDLED_RENDERER` serves a self-contained 7.1 MB page that needs no domain (for customers who block the CDN); `PREFAB_RENDERER_URL` points at a self-hosted copy. Prefab's generative views (Pyodide in the browser) also need `pypi.org` and `files.pythonhosted.org`: not offered by the engine. **Theme:** the renderer reads the host's style variables (`hostContext.styles.variables`) and follows changes (`onhostcontextchanged`); a Prefab `Theme` can override. **Found:** a Prefab tool's text answer is `[Rendered Prefab UI]` (FastMCP's fallback), which breaks decision 5. A tool returning `ToolResult(content=<text>, structured_content=PrefabApp(view=...).to_json())` keeps its own text and the view (checked), so MA-1 builds Prefab views that way, and MA-2 refuses the placeholder. **Pin:** `prefab-ui>=0.22,<0.23` (0.x, released often). **Index:** `prefab_ui` joins the grounding index in MA-1, once the extra is declared and installed. Decision 3 stands; the CDN default and the bundled option go in the skill. | |
| MA-1 | **Views on served tools.** An optional `views=` on `build_operations_mcp` and `build_catalog_mcp`, mapping a tool name to its view: a Prefab view, or custom HTML (a file or a string, its `ui://` name, CSP, permissions, border, visibility). The engine registers the resource and sets the tool's `app=` configuration. The extra `rag-wright[apps]`, its bounds and the import guard. | Hermetic: `tools/list` shows each tool's `_meta.ui`; `resources/read` returns the HTML with its MIME type and CSP; a Prefab view without the extra fails at build naming it; suites run with and without the extra |
| MA-1 result | done 2026-12-17: `rag_wright.api.views` (`HtmlView`, `PrefabView`, `ViewCSP`, `add_views`), `views=` on `build_operations_mcp` and `build_catalog_mcp`; one middleware links each viewed tool (`_meta.ui`) and draws a Prefab result as `PrefabApp(view=render(output))` with the product's text (or the output as JSON); one shared Prefab page per server (`ui://<server>/prefab.html`), one page per HTML view (`ui://<server>/<tool>.html`); a server name unusable in a URI refused. `rag-wright[apps]` (`fastmcp[apps]`, `prefab-ui>=0.22,<0.23`, bound tested); `prefab_ui` in the grounding index. Hermetic: 10 tests (with the extra blocked too); a Prefab result on the operations server keeps its usage record. Live over HTTP: both views linked, "2 suppliers" in text with its view, the renderer's CSS and JS served by jsDelivr (200). Found: a tool served as an MCP task is not rendered (to MA-3). | |
| MA-2 | **The guarantees, enforced.** A tool with a view returns text `content` (checked when the server is built); a call with the view's visibility goes through `scope_for`, the paywall and metering exactly as a model's call; a tool hidden from the model is absent from its `tools/list`. | Hermetic tests for each; live: one call from a view charged once on the reference ledger |
| MA-2 result | done 2026-12-17: a server with views refuses a result whose only text is Prefab's placeholder (`[Rendered Prefab UI]`, a tool registered with FastMCP's own `app=True`), naming the fix; the engine keeps its own copy of the text, with a canary test against FastMCP's private constant. Hermetic: an HTML-view tool answers in text (FastMCP writes the typed output as JSON); a caller without a scope neither lists nor reaches a view-only tool; a Prefab call and a view's call each pay once. Live over HTTP on the reference ledger (10 credits): the model's call to a Prefab-viewed operation answered "3 navy" with its usage record, the view's call to a `visibility=["app"]` operation answered its output; charged 4 and 3, balance 3. Corrected: the server cannot leave a view-only tool out of the model's `tools/list` (one list serves both); it marks it (`visibility: ["app"]`) and the host keeps it from the model, while the tool keeps its own scope and price. | |
| MA-3 | **An agent run view.** A generic view for `build_agent_mcp`: a long run's progress, its questions back answered in place, and the cited answer, each source opened with `ui/open-link`, "dig into this" sent back with `ui/message`. Domain-free; a product may replace it. | Live: a long run on the quickstart data, followed and answered from the view |
| MA-3 result | done 2026-12-17: `build_agent_mcp(view=True)` links `ask`, `answer` and `status` to one engine page, `ui://<server>/run.html` (`rag_wright/harness/views/run.html`, in the wheel; `HtmlView.page` lets tools share a page). The page uses `@modelcontextprotocol/ext-apps@2.1.0` (MIT, pinned from jsDelivr, in its CSP; its calls checked against the 2.1.0 `App`): host theme, a running run polled through `status` every 2 s, its question answered in place through `answer`, the answer with its URLs opened by the host (`openLink`), "Dig into this" sent to the chat (`sendMessage`), partial and error states, polling stopped on teardown. Hermetic: 3 tests. Live in MCPJam 3.27.2 (its Claude Haiku pane calling `ask` with `wait: false`, a scripted fake model asking one question then answering with a link): the model saw `running` while the view polled to "waiting on a person", the answer "ss26" given in the view ran to COMPLETE ("Three navy jerseys in ss26") with no model turn, the link opened in a new tab through the host, "Dig into this" reached the chat and the model replied, an exhausted run showed its error, the host's dark theme applied. Not as planned: a scripted run, not the quickstart data (MA-5 runs real models); the run's result carries no structured sources, so "Dig into this" sends the answer and its URLs are linked. | |
| MA-4 | **The skill and the example.** A shipped skill, `building-an-mcp-app` (ADR-0134 placement): when a view pays off and when text is enough; start with Prefab and move a tool to custom HTML when Prefab falls short or the product has its own components; the tool and view pair; CSP and the sandbox; theming from the host's style variables; display modes; consent; testing with MCPJam and a real host. `examples/mcp_app.py` on the quickstart's data, one Prefab view and one custom view, through the public tiers only. Pointers from the domain-adaptation guide and `using-the-rag-wright-engine`. | `tests/arch/test_doc_references.py`; `tests/arch/test_shipped_skills.py`; the example runs |
| MA-4 result | done 2026-12-17: the shipped skill `building-an-mcp-app` (when a view pays off; Prefab or the product's own page per tool; the tool and view pair; writing a page with the pinned SDK; CSP, sandbox, the bundled Prefab renderer; the run view; testing hermetic, in MCPJam, in the users' hosts; known limits), linked in `.claude/skills/`. `examples/mcp_app.py`: the quickstart's workspace with `sections` (a Prefab `DataTable`) and `ask` (the product's page `examples/mcp_app_data/answer.html`: the answer, each cited passage, "Dig into this"), through `rag_wright.api` only. Pointers: `docs/harness.md`, the guide's phase 10, `using-the-rag-wright-engine`, CLAUDE.md. Tests: 3 hermetic; live (ArcadeDB, real models, under a cent) ingests and calls both tools, the answer citing B-2002. Full suite 2,513 passed. | |
| MA-5 | **The live gate.** The example served over HTTP and driven by a real host: MCPJam first, then Claude through the existing OAuth path. The view renders, receives the result, calls back into the server, and the call is metered once. | Recorded in this plan with what each host did |
| MA-5 result | done 2026-12-17. **MCPJam 3.27.2** (local, real ingest and models, `meter_calls` logging): in its Claude Haiku, GPT-6 Luna and Cursor panes the `sections` Prefab table (all six sections, its renderer from jsDelivr, the filter narrowing to 3 rows) and the `ask` page (the B-2002 answer, both cited passages) rendered; 6 calls metered once each ($0.0028); its inspector showed 2 blocked `eval` calls from the SDK bundle probing for eval (harmless, in the skill). **Claude (claude.ai), behind OAuth**, the first live test with Claude itself (MCP-5 used the MCP SDK's client against a local Keycloak): the example deployed on Modal (ArcadeDB in its container, the reports ingested at start in 82 s, `McpAuth(mode="oidc_proxy")`) with a throwaway Keycloak 26.4.7, also on Modal, as the person's provider. The user added it as a custom connector; Claude registered by its client metadata document, our consent page was approved, the user signed in at Keycloak, `/auth/callback` then `/token` 200, and later a second `/token` (a refresh). Both views rendered in Claude, the table's filter and the follow-up button worked; `sections` and `ask` were metered once each under the Keycloak user's id ($0.0012). Fixed in-task from Claude's own review of the run: the follow-up buttons sent no intent ("Follow up on: <question>"), so the model had to guess the next call; the example's page now offers "Explain the sources" and "Check the other reports" and the run view "Explain how it got this", each sending what the person wants, and the skill says so. Not tried in a host (in the skill's limits): display modes other than inline, and tools a view exposes to the host (`onlisttools` / `oncalltool`). Behind Modal's TLS edge Keycloak needed `--hostname` set to its public URL and `sslRequired=none` on its realms (set over localhost). The apps, their secrets and the Volume were removed after the test. | |

## Out of scope

- A product's own views and screens (ADR-0052): the engine ships the mechanism, the example and the agent run view
  only.
- DOC-3, the product UI template, stays parked. When TexWright and RuleWright share their front-end experience, it
  should cover components shared between a product's web front end and its MCP App views.
- Views in the capability-per-server builder `build_capability_mcp`, unless a product asks.

## Risks

| Risk | Mitigation |
|---|---|
| Hosts differ in what they support (display modes, `ui/update-model-context`, consent prompts) | The text fallback is required; the skill lists what to check per host; MA-5 records what each host did |
| `prefab-ui` moves fast with no upper bound upstream | Bounded in the extra; a test holds the bounds |
| A view's CSP is too open, or blocks what it needs | Custom views declare their domains explicitly; the engine's default is the spec's restrictive one; MA-0 finds what Prefab needs |
| A view's calls bypass tenancy or metering | Decision 4 and MA-2's tests |
