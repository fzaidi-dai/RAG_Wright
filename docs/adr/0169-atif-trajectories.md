# ADR-0169: An agent run's lasting record is an ATIF v2.0 trajectory

**Status:** accepted (AT-1, `docs/specs/atif/plan.md`) · **Date:** 2026-12-24 · **Builds on:** ADR-0139, ADR-0167

## Context

Langfuse shows runs as they happen. Finding faults across many runs, improving prompts and the harness, making evals
and, later, training need each run's full record in a form other tools read. The harness's own recordings
(`RecordTheContext`) cut each message at 6,000 characters and hold no times or cost, since they are for grading. ATIF v2.0
(Agent Trajectory Interchange Format) became final on 2026-12-18.

## Decision

1. **ATIF beside Langfuse, not instead of it.** A trajectory names the run's trace.
2. **Written by one callback handler, attached where every run starts** (`harness/runs.py`), as an events file that
   grows with the run, one file for each segment. One trajectory per agent, told apart by checkpoint namespace.
3. **A tool's result is what the next model call was shown**, since a refused call and one answered from the run's record
   reach no tool. What the tool returned is kept beside it when the two differ.
4. **Off until a folder is named** (`RAG_TRAJECTORY_DIR`), because the files hold customers' text. Files go under the
   run's scope. A failure to record never fails a run.
5. **The `atif` package writes it**, and Pydantic's floor becomes 2.14, which its validator and reader need.
6. What ATIF has no field for goes in the extension `io.dreamai.rag-wright`.

## Consequences

- A product must accept Pydantic 2.14 or later.
- `RecordTheContext` stays, for grading and for comparing a tier alone and orchestrated.
- Until AT-2, a resumed run's file repeats the earlier messages its agents were shown again, and agents are not linked
  to the calls that started them. Until AT-3, secrets are not removed and images are named but not kept.
- Harbor 0.31.0 reads ATIF v1.8, so its own tools need a converted copy (AT-4).
