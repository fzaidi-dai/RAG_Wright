# ADR-0148: Large results are passed by reference, held in the LangGraph store

**Status:** accepted · **Date:** 2026-12-02 · **Related:** ADR-0139 (the harness tier), PS-96,
`docs/specs/public-surface/ps-96-results-by-reference.md`, TexWright's review
(`TexWright/docs/engine-requests/2026-12-01-ps-96-review-results-by-reference.md`)

## Context

Nothing passed one worker's result to the next except the models. A product tool's result landed whole in the
worker's context, the worker wrote it out again in its report, DeepAgents' `task` handed the report to the orchestrator,
where it stayed for every later call, and the orchestrator wrote what the next worker needed into a brief, which the
worker wrote out again as a tool's arguments. TexWright measured one run: 445,317 input tokens against 47,111 output,
63% of the input four dossiers carried across later turns. Every value was also copied by a model, which can change
what it copies.

## Decision

1. A product tool's result over `AgentDefinition.hold_over` (default 4,000 characters as JSON; `None` turns holding
   off) is held where it runs, on every tier, and the model is shown `{"$ref": "@h<10 hex>", "holds": ...}`: the
   result's own `result`/`detail`/`answer`/`note`, or its shape. `shown_in_full` names tools always shown whole.
2. A worker's report is held on the orchestrator, each field over the threshold shown as a reference to it.
3. A reference names a result or part of it (`.field`, `[n]`, `[]`). In a tool's arguments it is made the value before
   the product's tool runs; in a worker's report it is made the value and the report validated again against its
   schema (the library parses a report inside the innermost model handler, where no middleware reaches); in the
   chat-manager's answer it is replaced with the value, as plain lines. `read_result` reads a part. A reference that
   names nothing gets a signpost and no tool runs.
4. One middleware per tier (`handover.PassByReference`), outer of the tier's run record, so repeat suppression keys on
   the values a tool receives, and outer of its recording and grading.
5. Each held result is its own item in the LangGraph store, under `("rag_wright", "held", <thread id>)`, written once.
   Not a state key: LangGraph saves a changed key whole at every version, so an accumulating key rewrites every earlier
   result each time one is added (TexWright's checkpointer: 293 MB with none held, two thirds `messages`). Workers use
   the parent graph's store.
6. A run on a durable checkpointer must pass `store=`; one on the in-memory checkpointer gets an in-memory store. The
   build refuses the first without a store rather than hold where a resumed run would not find it.
7. Reference ids are random and checked unique, not derived from tool-call ids, which not every provider makes unique.
8. The recording keeps a call's arguments as written and, as `received`, as the tool got them; `guessed_identifiers`
   counts an argument that resolved as supplied.

## Consequences

- BREAKING for a product on a durable checkpointer: it passes a durable store (for example `PostgresStore`), or sets
  `hold_over=None`.
- Held results outlive the turn and are not removed with the thread: `forget_held` / `aforget_held` remove a
  thread's. They are the product's data at rest in the product's store.
- Every tier and worker is offered `read_result`.
- A chat-manager's answer streamed token by token shows a reference before it is replaced; the answer in the run's
  state carries values.
- Not here: two calls differing only in page size or in list order are still two questions (PS-97).
