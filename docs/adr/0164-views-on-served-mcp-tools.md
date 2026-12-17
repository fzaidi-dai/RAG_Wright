# ADR-0164: Views on served MCP tools (MCP Apps): the engine attaches them, the product writes them

**Status:** accepted · **Date:** 2026-12-17 · **Related:** ADR-0117, ADR-0159, ADR-0162 · **Plan:**
`docs/specs/mcp-apps/plan.md`

## Context

MCP Apps (SEP-1865, extension `io.modelcontextprotocol/ui`, stable since 2026-01-26) lets a host show a tool's
result in a sandboxed HTML view inside the conversation. Claude, ChatGPT, VS Code and others host it. A product
serves its operations, capabilities and agent through the engine's MCP builders and should be able to give a tool a
view without learning FastMCP's internals or weakening tenancy and metering.

## Decision

1. **The engine owns the mechanism; the product owns the view.** `rag_wright.api.add_views` (and `views=` on the
   builders) registers each view's `ui://` resource and links its tool. The engine ships no domain view.
2. **A view is chosen per tool**: `PrefabView` (Prefab components), `HtmlView` (the product's own page, with its CSP
   and permissions), or none.
3. **Prefab is an optional extra, `rag-wright[apps]`**, bounded to the range tested (`prefab-ui>=0.22,<0.23`). Its
   renderer loads from jsDelivr, declared in the view's CSP, unless `PREFAB_BUNDLED_RENDERER` serves it
   self-contained.
4. **A view changes nothing about who may call what, or what it costs.** `visibility=["app"]` is no security
   boundary; a call from a view runs the same scope, metering and paywall, and is charged once.
5. **A tool with a view still answers in text.** A Prefab result keeps the product's text (or the output as JSON),
   never FastMCP's `[Rendered Prefab UI]` placeholder.

## Consequences

- A product adds a view in a few lines and can mix Prefab and its own components on one server.
- Hosts without the extension see the text answer; host support for individual features varies.
- A tool served as an MCP task gets no Prefab rendering, since its result arrives later (plan MA-3).
