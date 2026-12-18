# Chat views: MCP Apps inside a product's own chat, and capabilities as MCP servers

**Status:** IN PROGRESS (CV-1 to CV-3 built 2026-12-18) · **Builds on:** ADR-0164 (MCP Apps views), ADR-0159 (the harness over MCP),
ADR-0160/0161 (agent capabilities), ADR-0162 (metering), ADR-0117 (the capability MCP adapter) · **Decides:**
ADR-0166

## Why

A product like TexWright runs the engine's chat-manager behind its own chat UI. It wants a tool's result shown as an
MCP App view inside that chat: its own components (`HtmlView`), Prefab (`PrefabView`), or both. It also wants to
serve its capabilities as MCP servers and have its agent use them, its own and third parties' alike.

ADR-0164 built views for a third-party host (Claude, ChatGPT, MCPJam) calling a served tool. The product's own UI is
not such a host, and its agent does not call tools over MCP.

## What the code does today (checked 2026-12-18)

| # | Gap | Where |
|---|---|---|
| G1 | A view attaches only to a FastMCP server (`add_views`). The tools an agent run calls come from the product's `ToolSurface` in process, and nothing links them to a view. | `api/views.py`, `harness/definition.py` |
| G2 | The run stream says only that a tool ran (`RunEvent("tool", {"tool": name})`): no call id, no input, no output and no view. A worker's result reaches the chat-manager as a report and is relayed as text, so nothing renderable reaches the client. | `harness/events.py` |
| G3 | Nothing gives a product's back end what a host needs: the view's HTML with its CSP and permissions, and a scoped, metered way to run a tool a view calls (`tools/call`, including `["app"]`-only tools). | none |
| G4 | No reference for a product's front end acting as the host (the MCP Apps SDK's host bridge in a sandboxed iframe). | none |
| G5 | The agent cannot use an MCP server as tools. There is no MCP-client `ToolSurface`; `langchain-mcp-adapters` is a dependency but no engine code uses it. A product that moves its capabilities to MCP servers, or wants a third party's MCP App, cannot give them to its workers. | `harness/definition.py` |
| G6 | `build_catalog_mcp` serves `subgraph`, `model` and `agent` capabilities only. A `function` capability is refused (EP-API-2c), and an `agent_skill` (6 in the engine) has no MCP form. | `api/mcp.py` |

What already works: `build_operations_mcp` serves a product's `ToolSurface` operations as typed MCP tools for each
caller's scope, metered and with views; `build_catalog_mcp` serves invokable capabilities; `build_agent_mcp` serves
the agent itself.

## Decisions proposed (ADR-0166)

1. **One view registry for both paths.** The `{tool name: HtmlView | PrefabView}` mapping a product passes to
   `build_operations_mcp` also goes on its `AgentDefinition` (`views=`). The same view is shown in Claude and in the
   product's own chat.
2. **A view travels on the run stream, never through the model.** When a viewed tool returns, in any tier, the run
   emits `RunEvent("view", {...})` in that tool's namespace. It carries the call id, tool, input, output (Prefab
   already drawn) and the view's `ui://` URI. The model still gets the tool's text, as before. A result held over
   (`HOLD_OVER`) still reaches the view whole. The tool's own output carries no tenancy, by the module's rule.
3. **The engine gives the back end the host's two server calls; the product owns HTTP.** These are
   `view_resource(uri)` (the HTML, CSP, permissions and border) and `call_from_view(tool, arguments)` (runs the tool
   for the caller's scope through the same surface, metering and paywall as `build_operations_mcp`). Both live on
   `AgentDoor`, so a product adds two routes. A view's `ui/message` is a new turn through the door the product already
   uses.
4. **The front end uses the MCP Apps SDK's host bridge.** The engine ships a reference page in an example and in the
   `building-an-mcp-app` skill, not a front-end package.
5. **MCP servers become a tool surface.** `McpToolSurface(servers, headers_for=)` loads tools with
   `langchain-mcp-adapters`. Each tool keeps its `_meta.ui`, so a third party's MCP App renders in the chat too.
   `headers_for(scope)` forwards the caller's credentials, so a server sees its own caller and never a tenant the
   model named. It composes with the product's in-process surface (`CombinedSurface`).
6. **Every capability kind has an MCP form.** A `function` capability is served like a subgraph, through a new
   function invoker. An `agent_skill` is served as an MCP prompt and resource (its SKILL.md).

## Tasks (one at a time, each with its approval gate and a live test)

| Id | What | Gap | Verify |
|---|---|---|---|
| CV-1 | `AgentDefinition.views`, keyed by the name a tool is called by (as `add_views` is), refused at agent build when no worker's tool has the name; passed to `build_operations_mcp(views=)` too | G1 | unit tests |
| CV-2 | The `view` run event from any tier (namespace, call id, input, output, URI; Prefab drawn; whole when held over) | G2 | unit tests plus a live DeepSeek run with a viewed operation, traced |
| CV-3 | `AgentDoor.view_resource` and `AgentDoor.call_from_view` (scope, metering, paywall, `["app"]` visibility) | G3 | unit tests (tenancy and refusals) |
| CV-4 | Reference host: `examples/chat_with_views.py` (FastAPI back end plus one page with the MCP Apps host bridge), and a skill section "your own chat as the host" | G4 | live: an `HtmlView` and a `PrefabView` rendered in Chrome from a real run, and a view calling a tool back |
| CV-5 | `McpToolSurface` and `CombinedSurface`; views from a served tool's `_meta.ui` flow into CV-2 | G5 | unit tests against an in-process FastMCP server; a live run whose worker uses a served capability and shows its view |
| CV-6 | `function` capabilities on `build_catalog_mcp`; `agent_skill` as prompt and resource | G6 | unit tests; MCPJam check |
| CV-7 | Docs: `docs/harness.md`, the skill, a migration-guide entry, and a note for TexWright | all | `tests/arch/test_doc_references.py` |

## Risks

- **The host bridge's API is young.** Ground `@modelcontextprotocol/ext-apps` from its source before CV-4, and pin
  its version.
- **Credentials to third-party MCP servers.** `headers_for` must never fall back to a shared credential: no header
  means the call is refused (as `scope_resolver` does).
- **Event size.** A large output goes to the client in the event. A cap with a fetch-by-call-id fallback is decided
  in CV-2 only if a measured result needs it.
