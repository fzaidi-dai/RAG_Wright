# MCP credits: metered, prepaid capabilities over MCP

**Status:** APPROVED 2026-12-08 (the tenant pays; `credits_per_usd` is product configuration with no default) · **Builds on:** ADR-0105 (`usage_scope`), ADR-0117 (the generic
capability MCP adapter), ADR-0159 (the harness over MCP, its OAuth), ADR-0161 (the `agent` kind) · **Decided
in:** ADR-0162

## Why

A product will charge for the capabilities it exposes over MCP: agents, subgraphs and models, served remotely
(scenario 1: the engine's capabilities directly; scenario 3: an MCP front for the product's own backend) or locally
over stdio (scenario 2, where nothing is charged). The chosen model is **prepaid credits**:

- The customer buys a credit package on the product's web portal (Stripe Checkout, outside MCP). The first purchase,
  and every top-up for now, happens there. A top-up over MCP by MPP is a later, separate step.
- Each MCP tool call is **metered** and its price drawn from the caller's balance. The caller is the OAuth identity
  the harness server already authenticates, so an MCP client needs no knowledge of payments.
- When the balance cannot cover a call, the call is refused with the portal's top-up link (asked inline by MCP
  elicitation when the client can be asked, else returned as a tool error).

## What exists

- `rag_wright.models.usage.usage_scope()` (ADR-0105): calls, tokens and cost of every model call in a scope.
- `rag_wright.harness.budget.SpendTheRunBudget`: an agent run's spend and its cap; nested agents report spend up.
- `rag_wright.harness.mcp.build_agent_mcp` / `build_operations_mcp`: `auth=` (OAuth 2.1, `harness/oauth.py`), the
  run's `RunScope` from the caller's token on every call, MCP progress, MCP tasks, `wait: false`, inline questions.
- `rag_wright.api.mcp.build_capability_mcp`: one capability per server, its workspace fixed when built, no `auth=`,
  untyped `inputs` for `subgraph`/`model`, and an agent without the long-run support.
- FastMCP 3.4.6 (installed): `Middleware.on_call_tool`, `FastMCP.mount`, `from_openapi`, `from_fastapi`, `as_proxy`.
- Nothing records what an MCP call cost, nothing carries a price, and nothing holds a balance.

## Decisions proposed (ADR-0162)

1. **The engine owns the mechanism; the product owns the money.** The engine ships: metering, the price on a
   capability, the `CreditLedger` seam with a reference implementation, the paywall middleware, and a Stripe
   fulfilment adapter (a mechanism, provider-named, no domain). The product owns: its portal and Checkout page, its
   packages in Stripe, its ledger's database, its markup and its top-up URL.
2. **Credits are integers** (no floats in a ledger). A price is in credits: either `per_call` (a fixed number) or
   `metered` (the metered cost converted by the product's `credits_per_usd`, with a minimum per call). A metered
   call **holds** an estimate before it runs (its cap: the agent's `AgentLimits` budget, or a declared maximum),
   **settles** the actual cost after, and **releases** the rest. A call never overdraws: a hold the balance cannot
   cover is refused before any work starts.
3. **A hold belongs to a run, and every ledger write has an idempotency key.** An agent that pauses keeps its hold
   on its `run_id` across `_answer` calls and settles once when the run finishes; a retried call, or a redelivered
   Stripe webhook, is never charged or credited twice.
4. **Metering is always on; charging is configuration.** Every served call yields a `UsageRecord`, to a
   `UsageSink` seam and in the result's `_meta`. Without a ledger (stdio, scenario 2) nothing is charged.
5. **The ledger's reference implementation is SQLite (stdlib)**, with a transactional hold/settle; the in-memory
   one serves tests. A product with its own database implements the same protocol (a conformance suite ships with
   it). No new dependency.

## Tasks

CR-1: done 2026-12-08. CR-2: done 2026-12-08. CR-3: done 2026-12-08 (a price is optional). CR-4: done 2026-12-08. CR-5: done 2026-12-08 (a ledger per tenant or one ledger; token prices; held before a run goes to the background). CR-6: done 2026-12-09 (Stripe Checkout purchases granted from the signed webhook, once per session; live in a sandbox). CR-7: done 2026-12-09 (typed inputs; progress, MCP tasks and wait:false on the direct server, each charged once). CR-8: done 2026-12-09 (an MCP front for a remote backend: the skill section and its template, run by a test). CR-9: done 2026-12-09 (examples/paid_desk.py; live: refused, bought in a Stripe sandbox, called and charged 55). Workstream complete.

Each task: tests first, review then simplify, a live test, and our approval before the commit.

| Id | Task | Closes | Verified by |
|---|---|---|---|
| CR-1 | **Metering.** Every tool call on both servers produces a `UsageRecord` (caller, tenant, capability, `run_id`, call id, model calls, tokens, cost, wall time, outcome), sent to a `UsageSink` and returned in `_meta`; nested agents' and sub-queries' spend included | G6 | unit tests on both servers; live: a real agent call's record matches its Langfuse/`usage_scope` totals |
| CR-2 | **Direct server parity.** `build_capability_mcp` takes `auth=` and `scope_for` like the harness server, and one server can serve many capabilities (`build_catalog_mcp(slugs, ...)`) | G1, G2 | tests: no token refused, tenant from token, many slugs listed; live over streamable HTTP |
| CR-3 | **A price on a capability.** `Pricing` on the manifest and the agent card (`per_call` / `metered`, minimum, maximum hold), published to ARD; validated at registration | G7 | contract tests; ARD card carries it |
| CR-4 | **The credit ledger.** `CreditLedger` protocol (`balance`, `hold`, `settle`, `release`, `grant`, `history`), in-memory and SQLite implementations, and a conformance suite: concurrent holds never overdraw, every write idempotent | G7, G9 | conformance suite on both, with a concurrency test |
| CR-5 | **The paywall.** A FastMCP middleware: price, hold, run, settle from CR-1's record, release; refused with the top-up link (elicited when the client can be asked); a paused agent's hold kept on its `run_id`; the balance as a `<server>_credits` tool. Ledger mocked | G7, G9 | tests over an in-memory MCP client: refused at zero, charged once on a retry, one settle across a pause; live: a real agent run charged its metered cost |
| CR-6 | **Stripe fulfilment.** A webhook handler: verifies the signature, on `checkout.session.completed` grants the credits named in the purchased Price's metadata to the customer the session names, idempotent on the event id. Needs Stripe test-mode keys (below) | top-up path | tests with Stripe's signed fixtures; live in test mode: Checkout with a test card, the webhook through the Stripe CLI, the balance rises, an MCP call spends it |
| CR-7 | **Typed inputs and long runs on the direct server.** JSON Schemas for `subgraph`/`model` inputs where a contract exists; an agent capability gets progress, MCP tasks and `wait: false` | G3, G5 | tests; live: a long agent run as an MCP task |
| CR-8 | **Scenario 3, documented.** A skill section and template: an MCP front for a remote product backend (`from_openapi`/`as_proxy`), forwarding the caller's token, passing the backend's run envelope and usage through, metered and charged at the front | G8 | the template executed by a test against a local backend |
| CR-9 | **Worked example and docs.** The plate inspection desk served remotely with prices, a ledger and the paywall; `docs/harness.md` and the skills updated; an end-to-end live run | all | live: buy in test mode, call, see the charge and the balance |

G4 (`function`/`agent_skill` over MCP) stays EP-API-2c. CR-6 is last of the money path on purpose: CR-1 to CR-5 run
with the ledger and Stripe mocked.

## What we need from you, at CR-6 (Stripe test mode)

Not needed before CR-6. The steps, so they are ready:

1. **Use a sandbox, not live mode.** In the Stripe Dashboard, open the account picker (top left) and create a
   **Sandbox** (Stripe's isolated test environment; the older "Test mode" toggle works the same way). Everything
   below is done inside it; live keys and live products are never used.
2. **Copy your product into the sandbox.** Live products do not appear in a sandbox. Recreate the product and its
   credit packages there (Product catalog, Add product, one Price per package), or use **Copy to sandbox** on the
   live product's page where your Dashboard offers it.
3. **Name each package's credits.** On each Price, add metadata `credits` = the number of credits the package buys
   (for example `credits: 1000`). CR-6 grants exactly that number; no package sizes live in code.
4. **Make a restricted API key.** Developers, API keys, Create restricted key, with: Checkout Sessions write,
   Customers write, Prices read, Products read, Webhook endpoints read. The key starts `rk_test_`. (The standard
   `sk_test_` key also works; the restricted one limits what a leaked key can do.)
5. **Install the Stripe CLI and log in:** `brew install stripe/stripe-cli/stripe`, then `stripe login` (pick the
   sandbox). Then `stripe listen --events checkout.session.completed,checkout.session.async_payment_succeeded --forward-to localhost:<port>/stripe/webhook` prints a webhook signing secret
   `whsec_...` and forwards events to the local server.
6. **Put the secrets in `.env`** (never anywhere else): `STRIPE_SECRET_KEY=rk_test_...`,
   `STRIPE_WEBHOOK_SECRET=whsec_...`. Tell me only that they are set; never paste them in the chat.
7. **Pay with a test card** in Checkout: `4242 4242 4242 4242`, any future expiry, any CVC and postcode.

Adding the `stripe` Python package is a new dependency; I will ask for it at CR-6.

## Questions for you

1. **Markup and conversion:** `credits_per_usd` (how many credits one dollar of metered cost becomes) is the
   product's setting; confirm the engine should take it as configuration with no default.
2. **Who is the payer:** the OAuth user (`sub`), or their organisation (the tenant)? I propose the tenant, so a team
   shares one balance, with the user recorded on every charge.
