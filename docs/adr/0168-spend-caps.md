# ADR-0168: Spend caps hold a call's highest cost before it is sent

**Status:** accepted (MR-7, `docs/specs/model-routing/plan.md`) · **Date:** 2026-12-24 · **Builds on:** ADR-0105,
ADR-0162, ADR-0167

## Context

`RunBudget` bounds the calls of one question and says nothing of money over a day or a month. A credit ledger charges a
customer for what they used; it does not bound what the deployment pays its providers. Workers run in parallel, so a limit
that counts a call's cost after the call is passed by every call made at the same moment.

## Decision

1. **Hold, call, settle.** A call holds the most it can cost against every cap that applies, in one step across processes,
   and settles at the cost the provider reports. One that does not fit is not sent.
2. **In the model seam, not in the harness.** Every chat model the seam builds, and the decision model, keeps to the caps
   in force (`spend_scope`), so tiers, tools, sub-calls and graders are covered in one place. `AgentDoor(spend=)` puts them
   in force for a run.
3. **A call needs a price and an output limit.** An unpriced model is refused under a cap: unknown is not free. A call that
   sets no output limit is given `max_output_tokens`.
4. **A cap reached is a stop, not a failure.** The tier ends as it does on the run's budget, naming the cap and passing on
   what came back. A `RoutePolicy` passes over a model with no money left, and a `Cascade` does not move up to one.
5. **What is said names the cap and not what is left**, which would tell one tenant of the others' spending.
6. **A call that never came back holds until its lease ends, and is then freed** rather than charged in full. A hold is many
   times what a call costs, so charging it for good would use a cap up on timeouts.
7. **The store is a protocol** (`SpendStore`, with `check_spend_store`), as the credit ledger is: `SqliteSpend` for the
   processes of one machine; a product with several machines implements it in the database they share. Spending is kept by
   day, tenant and model whatever the caps are, so a cap added later counts what was already spent.

## Consequences

- What was settled never passes a cap while each profile's `price` is a ceiling on what is paid. A provider that charges
  more is logged (`spend_above_its_hold`) and counted at its real cost.
- Calls that never came back but were billed are missing from the record. A limit on the provider's key covers them.
- Near a cap, calls are refused while money is left, because a hold is larger than the cost. A lower `max_output_tokens`
  narrows that and shortens the longest reply.
- Docling's page reading by a vision model is not covered: it reports no cost and runs at ingestion, not in a run.
