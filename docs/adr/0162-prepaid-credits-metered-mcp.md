# ADR-0162: Capabilities served over MCP are metered and charged from prepaid credits

**Status:** accepted · **Date:** 2026-12-08 · **Related:** ADR-0105 (`usage_scope`), ADR-0117 (the generic
capability MCP adapter), ADR-0159 (the harness over MCP and its OAuth), ADR-0161 (the `agent` kind) · **Plan:**
`docs/specs/mcp-credits/plan.md`

## Context

A product will charge for the capabilities it serves over MCP. Per-call payment protocols (MPP, x402) need the MCP
client to hold a wallet and retry with a credential, so an ordinary MCP host cannot use them. Prepaid credits need
nothing from the client: the caller is the OAuth identity the server already authenticates.

## Decision

1. **Prepaid credits.** Credits are bought on the product's web portal (Stripe Checkout), outside MCP. A top-up over
   MCP by MPP may come later. A call the balance cannot cover is refused with the portal's top-up link.
2. **The engine owns the mechanism, the product the money.** The engine: metering, a price on a capability, a
   `CreditLedger` seam (in-memory and SQLite implementations, a conformance suite), the paywall middleware, a Stripe
   fulfilment adapter. The product: its portal, packages, ledger database, `credits_per_usd` (configuration, no
   default) and top-up URL.
3. **The tenant pays.** The balance belongs to the tenant (the run's scope from the token); every charge records the
   user.
4. **Integer credits; hold, settle, release.** A metered call holds its cap before it runs, settles the metered cost
   after and releases the rest; nothing overdraws. A hold belongs to a `run_id` and lasts across a pause. Every
   ledger write carries an idempotency key.
5. **Metering is always on; charging is configuration.** Every served call yields a `UsageRecord`; with no ledger
   (stdio, a local install) nothing is charged.

## Consequences

A plain MCP client can use a paid capability. Usage is recorded whether or not anything is charged. MPP can be added
later as another way to grant credits without touching the paywall.
