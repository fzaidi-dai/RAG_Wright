# ADR-0169: An agent run's lasting record is an ATIF v2.0 trajectory

**Status:** accepted (AT-1 and AT-2, `docs/specs/atif/plan.md`) · **Date:** 2026-12-24 · **Builds on:** ADR-0139, ADR-0167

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
7. What ATIF has no field for goes in the extension `io.dreamai.rag-wright`.

## Consequences

- A product must accept Pydantic 2.14 or later.
- `RecordTheContext` stays, for grading and for comparing a tier alone and orchestrated.
- A run resumed on a server that cannot see its file starts another there, which holds the conversation again. The
  PostgreSQL store (AT-3b) is for a product with several servers, and for search and totals; files stay the default.
- What a program calls (code acting) now reaches the run's callbacks, so Langfuse shows an RLM worker's sub-calls too.
- Until AT-3a, secrets are not removed and images are named but not kept.
- Harbor 0.31.0 reads ATIF v1.8, so its own tools need a converted copy (AT-4).
