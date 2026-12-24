# ADR-0169: An agent run's lasting record is an ATIF v2.0 trajectory

**Status:** accepted (AT-1 to AT-4, `docs/specs/atif/plan.md`) · **Date:** 2026-12-24 · **Builds on:** ADR-0139, ADR-0167

## Context

Langfuse shows runs as they happen. Finding faults across many runs, improving prompts and the harness, making evals
and, later, training need each run's full record in a form other tools read. The harness's own recordings
(`RecordTheContext`) cut each message at 6,000 characters and hold no times or cost, since they are for grading. ATIF v2.0
(Agent Trajectory Interchange Format) became final on 2026-12-18.

## Decision

1. **ATIF beside Langfuse, not instead of it.** A trajectory names the run's trace.
2. **Written by one callback handler, attached where every run starts** (`harness/runs.py`), as one events file for
   the run. An answer or a later turn adds to it: it is read back first, and a message already there is known by an event
   id made from the message's own, so nothing is written twice. A file for each segment was tried first (AT-1); each
   repeated the conversation, and no reader joined them.
3. **One trajectory per agent, told apart by checkpoint namespace** (the same after a pause) and linked to the call that
   started it. A model call that failed and was made again is a `retry` branch, a cascade's members each say how their
   attempt ended, and a question to a person is an action of the type `user_interaction`, with their answer.
4. **A tool's result is what the next model call was shown**, since a refused call and one answered from the run's record
   reach no tool. What the tool returned is kept beside it when the two differ.
5. **Off until a folder is named** (`RAG_TRAJECTORY_DIR`), because the files hold customers' text. Files go under the
   run's scope. A failure to record never fails a run.
6. **The `atif` package writes it**, and Pydantic's floor becomes 2.14, which its validator and reader need.
7. **Where a record goes is a small interface** (`TrajectoryStore`), registered once for the process as an output store
   is. Files are the first store behind it. Every call names the scope, and `check_trajectory_store` checks that a store
   keeps scopes apart.
8. **Secrets are taken out before a store has anything**, by the recorder and not by each store, so no store can forget.
9. **A tenant's records are for that tenant.** Each segment carries `cross_tenant_use`, and only a context that says
   `True` makes it so.
10. **PostgreSQL is the store for search, totals and several servers** (`PostgresTrajectories`); files stay the default.
    Records are written by a background thread, so a run waits for the database only at the end of a segment. They are
    `json`, not `jsonb`, which would reorder a call's arguments. A run's row in `runs` is counted again from its records,
    not added to, so nothing is counted twice.
11. **The database keeps tenants apart**, by row-level security, beside the queries that name the scope. PostgreSQL does
    not use a word index under it, so the search is a function of the tables' owner that keeps to the tenant itself
    (measured on 60,000 records: 130 ms without it, under 2 ms with).
12. **A verdict is one more record of the run** (`record_verdict`), given whenever it is known. Nothing is written over,
    the last one stands, and none means unknown. A verdict that cannot be written raises, unlike a recording that fails.
    A tier's grade against the product's rules is kept apart from it: it judges behaviour, not the result.
    It is of one turn: the last when it is given, or the one it names. Each segment that starts a turn records what was
    asked, because the harness also puts messages of its own into a conversation (`judged_turns` reads both back).
13. What ATIF has no field for goes in the extension `io.dreamai.rag-wright`.

## Consequences

- A product must accept Pydantic 2.14 or later.
- `RecordTheContext` stays, for grading and for comparing a tier alone and orchestrated.
- A run resumed on a server that cannot see its file starts another there, which holds the conversation again. With
  several servers, use PostgreSQL or a shared disk.
- What a program calls (code acting) now reaches the run's callbacks, so Langfuse shows an RLM worker's sub-calls too.
- A secret in plain words, or in an image, is not found: a record is still the tenant's private data.
- With PostgreSQL, a process that crashes loses the last fraction of a second of its runs.
- Agreement is recorded as it was when the segment ran. When a tenant withdraws it, the product deletes the records or
  stops using them.
- Harbor 0.31.0 reads ATIF v1.8, so the benchmark runner puts a converted copy where Harbor's tools look for one.
