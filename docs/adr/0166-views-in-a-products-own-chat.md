# ADR-0166: MCP App views in a product's own chat, and capabilities as MCP servers

**Status:** accepted (built task by task, `docs/specs/chat-views/plan.md`) · **Date:** 2026-12-18 · **Builds on:**
ADR-0164, ADR-0159, ADR-0160, ADR-0161, ADR-0162, ADR-0117

## Context

ADR-0164 gave a served tool a view for third-party MCP hosts. A product that runs the chat-manager behind its own
chat UI (TexWright) could not show those views. The tools its agent calls are in process, the run stream named only
the tool, and its back end had no way to host a view. Its agent could not use an MCP server as tools either, and two
capability kinds (`function`, `agent_skill`) could not be served over MCP.

## Decision

1. **One view registry**, `AgentDefinition.views` (`{operation: HtmlView | PrefabView}`), is checked against the
   surface's exposed operations and also passed to `build_operations_mcp(views=)`. The same view shows on any host
   and in the product's chat (CV-1).
2. **A view travels on the run stream, never through the model:** a `view` run event per viewed tool result, from
   any tier (CV-2).
3. **The engine gives the back end the host's two server calls** on `AgentDoor`, `view_resource` and
   `call_from_view`, scoped, metered and paywalled as served calls are. The product owns the HTTP routes and the
   front end, which uses the MCP Apps SDK's host bridge (CV-3, CV-4).
4. **MCP servers are a tool surface** (`McpToolSurface`), forwarding the caller's credentials and never a shared
   one, and composable with the product's own surface (CV-5).
5. **Every capability kind has an MCP form:** `function` served as a tool, `agent_skill` as a prompt and resource
   (CV-6).

## Consequences

- A product writes a view once and it shows in Claude, ChatGPT and its own chat.
- A product can move capabilities behind MCP servers without its agent losing them.
- A front end that hosts views takes on the host's duties: the sandboxed iframe, the CSP and approving the calls a
  view makes.
