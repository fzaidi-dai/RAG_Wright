# Migrating to 0.23.0: the harness over MCP, agent capabilities, and metered MCP on prepaid credits

For a product building on the engine (TexWright, RuleWright). It covers everything since 0.22.0: the harness over
MCP (MCP-1 to MCP-5, ADR-0159), the chat-manager that holds no product tool (CM-1, ADR-0160), code-acting workers,
sandbox profiles and the `agent` capability kind (AG-C1 to AG-5, ADR-0161), and metered MCP charged from prepaid
credits (CR-1 to CR-9, ADR-0162). **A product that installs the engine editable from a checkout runs it as soon as it
lands on `main`.** Only section 1 needs code changes; everything else is new and optional.

## 1. Breaking: what you must change

| Change | What to do |
|---|---|
| **`AgentDefinition.planning` is gone.** There is no tier split to declare: the chat-manager holds no product tool. | Remove `planning=` from your `AgentDefinition`. |
| **Every operation on the agent's tool surface (`exposed_names`) must be held by a worker**, or `build_chat_agent` / `build_orchestrator` raises `ValueError: no worker holds [...]`. Operations registered in ARD or implemented but not on the agent's surface are not affected: leave a future one off the surface until a worker holds it. | Give each operation the chat-manager used to hold directly to a worker: an existing one, or a records worker that holds your reads. TexWright already has none on the chat-manager. |
| **`chat_manager_tools` and `direct_names` are removed** from `rag_wright.harness`. | Drop the imports. A guard on your roster uses `worker_operations(definition, context)`, which must equal `definition.surface.exposed_names`. |
| **`AgentPrompts.chat` is added to the engine's role**, not used alone: the system prompt is `CHAT_MANAGER_PROMPT` followed by your `chat`. | Cut your chat prompt down to what is yours: the product's vocabulary, its screens and the views a person may have open, what it declines. Remove what the role now says (delegate the request, present what comes back, ask when you cannot tell, keep the conversation). TexWright's generic core is what the engine's role was written from. |

## 2. Behaviour you will see, with no code change

- **D1 offers `delegate`, `ask_the_user` and `reply`.** A request that went to a direct tool goes to the orchestrator.
  `reply` leaves a greeting or a confirmation to the chat-manager's model with every tool.
- **A run's first message reaches the orchestrator verbatim**, whoever wrote the brief (`TheFirstBriefIsVerbatim`): a
  test whose scripted orchestrator keys on a brief the chat-manager wrote now sees the person's words.
- **`TheReportIsTheAnswer` is removed**: it took the chat-manager's direct tools away once a report was back, and there
  are none to take.
- Your `orchestrator_description` is what the chat-manager and the decision model read about delegating: describe
  everything the agent can do, reads included.

## 3. New, and optional

Each is additive: existing signatures only gained keyword arguments with defaults.

- **The harness over MCP** (`rag_wright.harness`): `AgentDoor` (one door for a run: `ask`, `answer`, `start`,
  `resume`, `live`, `read`), `build_agent_mcp(door, scope_for=...)` (progress, MCP tasks, `wait: false`, asking the
  client inline), `build_operations_mcp(surface, only=...)` for chosen operations as typed MCP tools,
  `mcp_auth(McpAuth(...))` for OAuth 2.1 (Claude and ChatGPT), and `ValkeyRuns` to share run liveness across processes.
  `fastmcp[tasks]` is now a core dependency.
- **Code-acting workers and sandboxes:** `worker_spec(..., code=CodeActing(...))` lets a worker act by writing code
  (QuickJS, or Python in a `SandboxProfile` on Modal or Daytona, the `modal` / `daytona` extras); `ModelProfile`
  gains `code_modes`; `TierSpend` and `UsageTotals` gain `sandbox_seconds`.
- **The `agent` capability kind:** `CapabilityManifest(kind="agent", agent=AgentBoundary(...), impl_ref=...)`, invoked
  by name with `ainvoke_agent` / `aread_agent`, its port `AgentCapability(door, context, output=...)`, nested with
  `agent_tool(slug, resources)`, published to ARD with its contracts.
- **The direct capability server:** `build_capability_mcp` now takes `resources_for=`, `scope_for=`, `auth=` (as the
  harness's servers do), `usage=`, `paywall=` and `tasks=`; `build_catalog_mcp(slugs, ...)` serves several from one
  server. An agent capability's tool gets MCP progress, MCP tasks and `wait: false`. A subgraph or model may name its
  input contract on its manifest (`input_contract="module:Model"`) for a typed tool.
- **Metering and credits** (`rag_wright.api`): every MCP call is metered to a `UsageRecord` (`usage=` sink, and
  `_meta` under `USAGE_META`); a capability may carry `pricing=Pricing(...)` (`rag_wright.pack_sdk`, optional);
  `CreditLedger` (`InMemoryLedger`, `SqliteLedger`, or your own, checked with `check_ledger`), `Paywall`, and
  `StripePurchases` + `stripe_webhook` (the `payments` extra) for credits bought with Stripe Checkout. The worked
  example is `examples/paid_desk.py`; scenario 3 (an MCP front for a backend you already run) is a template in the
  `building-a-product-backend` skill.

## 4. Behaviour you may see in tests

- **An agent capability's MCP tool streams the run when the client asks for progress**, so a scripted
  `GenericFakeChatModel` that answers with tool calls fails with "No generations found in stream". Build the fake with
  `disable_streaming=True` (a standard LangChain field); a real model is unaffected.
- `ainvoke_agent(..., on_event=)` and `AgentCapability.ask/answer(..., on_event=)` are new; a port of your own that
  does not take `on_event` is only called without it.

## 5. TexWright

Its definition (`src/texwright/agent/definition.py`) puts every operation in `planning` to empty the direct surface:
remove the argument, and confirm every operation is held by one of its three workers (`refuse_unworked` already
required it). `tests/agent/test_what_the_router_reads.py` uses `direct_names`; the condition it guarded ("holds no
tools" is claimed exactly when the direct surface is empty) is now always true, so the test can assert the claim
alone. Its chat prompt keeps the vocabulary list, `screens_block()`, its per-tier rules and the `<on_screen>` framing.

Then run its whole suite against `main` (editable install) and report any failure with its traceback: a failure
outside section 1 is the engine's to fix, not TexWright's to work around. Nothing in sections 3 and 4 requires a
change unless TexWright adopts it.
