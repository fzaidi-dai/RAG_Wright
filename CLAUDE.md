# CLAUDE.md: RAG_Wright

Project memory and working rules for Claude Code. Read this in full at the start of every session. Fill in the Project parameters below once per engagement; the rest of the file then applies unchanged. These parameters are the same set used by the DreamAI Claude Code Build Playbook template, so fill them once and reuse across both.

> Conventions: acronyms expanded on first use, no em dashes, plain phrasing.

---

## 0. Project parameters

| Parameter | Value for this engagement | What it controls |
|---|---|---|
| Project name | RAG_Wright | The title |
| Spec | `SPEC.md` (the capability spec), v0.1 | The single source of truth for the ENGINE. This repo is the reusable **engine/platform** (the open-core candidate): the FR-C / FR-I / FR-Q capabilities, the ingestion and query pipelines, the MCP servers, ARD, the store and model-profile seams, and the ontology machinery, all as ordinary tested software. The user-facing **product** (contract management + compliance app) is a SEPARATE repo that depends on this engine; it is not built here (ADR-0052). GraphWright (the orchestration compiler) is PARKED (ADR-0052): there is no compiler step; the product hand-builds orchestration for now. |
| Stack | Python with uv, pytest, and Pydantic | The environment rule, test runner, and contract tooling |
| Index tool | Graphify | The code-and-docs index the agent must consult |
| Core libs | `docling`, `docling-core`, the ArcadeDB Python client, `FlagEmbedding` (BGE-M3 and BGE-reranker) or the chosen embedding and reranker clients, the OpenRouter client (an OpenAI-compatible client or the LangChain OpenRouter chat model), the MCP server framework, and the NER/OpenIE extraction libraries | The framework graph and the grounding rule |
| Arch rules | See "Standing architecture rules" below, each with its spec reference. | The standing architecture rules |
| Model access | Served through OpenRouter by default (a Gemma 4 class model for reasoning, generation, vision-to-text, and RLM; a smaller model for chunking and summarization; a larger model for quality-sensitive extraction), with a local open-model deployment as a supported mode. Structured-output calls go through the model-profile seam, never a hardcoded provider flag (assumption 2, section 4). | The model rule |
| Spec coords | Project structure in section 10 (finalized at Phase 0); requirements numbered FR-S (shared store and identifiers), FR-C (capability catalog), FR-I (ingestion-side), FR-Q (query-side). | How tasks and steps cite the spec |
| Data artifacts | The ArcadeDB data directory, MinIO or object-store artifacts, the parsed-document cache, embedding caches, the golden evaluation set outputs, and any model caches | The gitignore |
| Contract use | The Pydantic contracts (the ontology, the extraction contracts, the shared identifiers `chunk_id` and `entity_id`) double as the registered capability contracts each capability is registered under. | The contracts phase |

### The engine / product boundary (read this first) — ADR-0052

This repo is the **engine/platform**, the open-core candidate. It builds the capabilities in the capability spec (parsing, chunking, embedding, hybrid search, reranking, graph extraction, entity resolution, ontology derivation, reasoning and generation, and the RLM skill) as ordinary, tested software, plus the ingestion and query pipelines that compose them, the capability-named MCP servers, ARD, the store and model-profile seams, and the ontology machinery. Each capability is registered under its FR-C name (internal registration + ARD).

**ARD support is a first-class, standing commitment, independent of GraphWright (ADR-0052).** ARD (Agentic Resource Discovery, `urn:air`) is an emerging open standard (Google-originated) for discovering agent capabilities; we support it for its own sake — global discoverability — not because any compiler consumes it. It is NOT bound to GraphWright, so parking GraphWright does not reduce it. We run a local instantiation (local addresses/paths) today; ARD registration remains part of every capability's definition of done. Disregard the older memory framing that describes ARD as "GraphWright's `RegistryEntry`"; ADR-0052 supersedes it.

The **product** (the user-facing contract-management + compliance-checking application) is a **separate, closed-source repo** that depends on this engine. It owns the UI/UX surfaces, the product-named tool surface (e.g. the `contract-xray` tools), the hand-built orchestration / agent harness, data-source integrations, guardrails and human-gate policy, and the user-interaction + feedback loops. It gets its OWN CLAUDE.md, SPEC, plan, and tasks (its own working-loop instance). **Product work is not done in this repo.** If a task is UI, a product-named tool, higher-level orchestration, or a domain-specific application feature, it belongs in the product repo, not here.

**Dependency direction is strict and one-way: Product → Engine, never Engine → Product** (enforced in the product repo; nothing in this repo can enforce it). The engine must never import or assume the product; it stays domain-retargetable. Inside the engine, an import-linter contract (`pyproject.toml` `[tool.importlinter]`, run by `tests/arch/test_import_contracts.py`) forbids the generic modules from importing the reference pack.

**GraphWright is PARKED (ADR-0052).** GraphWright is the orchestration *compiler*; it is larger-scoped than first anticipated, so it is deferred. There is no compiler step and no "graph brief" to build. The engine's ingestion and query pipelines are ordinary engine software (they already are); the product hand-builds production orchestration for now, and that hand-built orchestration becomes the future spec for GraphWright. Do NOT treat "wire the pipeline into a graph" as out-of-scope-because-compiler anymore; treat orchestration as **product** work (hand-built), and keep it out of the *engine* repo for that reason. Ignore stale GraphWright / "Orchestration Spec" / `AC-N` framing in older docs and memories; ADR-0052 supersedes it.

**Domain assets in this repo are the REFERENCE DOMAIN PACK.** The contract ontology (`contract_bridge.ttl` + the compliance bridge), the compliance/requirement extraction and judge SKILLs, and the demo fixtures stay here as the engine's worked reference example, so the open-core is runnable and demoable. The product's moat is the application layer + curated/additional domain packs + UI, not the reference ontology. (Restrictively-licensed eval corpora — CUAD/ACORD — are the exception: separate acquisition path, never shipped in the open repo.)

---

## Environment: Python with uv, pytest, and Pydantic only. Never the wrong tool.

This is the most important operational rule in this file, because getting it wrong has cost real time before. The default DreamAI stack is Python with uv: a `.venv` defined by `pyproject.toml` and `uv.lock`. It is not a system python or pip setup. (For a non-default `Python with uv, pytest, and Pydantic`, replace the uv commands below with that stack's equivalent, but keep the single-environment discipline and the do-not-panic rule.)

- Run everything through uv. To execute any code, for any reason (running, testing, debugging, a quick check, a one-off script, a REPL), use `uv run`: `uv run python ...`, `uv run pytest`, `uv run ruff ...`, `uv run python -m ...`. Never call `python`, `python3`, or a script directly.
- Install and manage dependencies only with uv: `uv add`, `uv sync`, `uv remove`. Never run `pip`, `pip3`, or `pip install`, not even once, not even to "just quickly check something".
- Never write or suggest a bare `python` or `pip` command anywhere: not in a test step, not in a runbook, not in an instruction to us. Every command you produce that touches code or packages starts with `uv` or `uv run`.

The failure mode to avoid, which has happened before: a command fails with "module not found", "command not found", or a missing-environment error, and the agent concludes the environment is broken, then panics and starts suggesting that all libraries be reinstalled or the environment be recreated. Do not do this. That error almost always means one thing: you forgot the `uv run` prefix, or a dependency is not declared. The fix is to re-run with `uv run`, or to `uv add` the missing dependency. The environment is fine. Do not propose reinstalling libraries, recreating the environment, or switching to pip. If after using `uv run` and `uv add` a problem genuinely remains, stop and ask us.

## Source of truth

- `SPEC.md` is the single source of truth for what to build and why. Do not invent requirements. If something is unspecified or ambiguous, ask, do not assume.
- The build playbook describes the build approach (skills, phases, indexing). Follow it.
- This file governs how you work with us. The human-in-the-loop rules below are not optional.

## Start of every session

> **CURRENT STATE (2026-12-04): `rag-wright` 0.21.0 is RELEASED** (PR #30; PS-74 to PS-98, TexWright's harness
> requests held unreleased from 2026-11-22: repeats and stalled replies, a run budget and per-tier spend, a worker on
> its own model, grading by the decision model (PS-79, PS-95), the orchestrator plans and never executes, large results
> held by reference, two calls asking the same question; a new shipped `decision-model` skill; guide
> `docs/specs/public-surface/migration-0.21.0.md`, with the breaking changes). Next: EV-7, PS-30, PS-33. Before it,
> **`rag-wright` 0.20.1 is RELEASED** (PR #29; PS-73, TexWright's request: the
> chat-manager answers an identical repeat from the run's record, as the orchestrator and workers do; opt-in per tool
> via `AgentDefinition.repeatable`). Next: EV-7, PS-30, PS-33. Before it, **`rag-wright` 0.20.0 is RELEASED** (PR #28; PS-72, TexWright's query: rules and
> grading on every tier, the chat-manager included: `build_chat_agent(..., grading=Grading(on_evaluation=...))`
> records and grades each tier with a rule; `Tier` gains `chat-manager`; `Grading`, `broken`, `instructions_for`
> public). Next: EV-7, PS-30, PS-33. Before it, **`rag-wright` 0.19.1 is RELEASED** (PR #27; docs only: PS-69 the harness guide for a
> product consuming the tier, with `examples/harness_quickstart.py` run by the tests; PS-70 the consumer playbook's
> agent paragraph; PS-71 TexWright's note before T-6, `docs/specs/public-surface/texwright-building-on-the-harness.md`).
> Next: EV-7, PS-30, PS-33. Before it, **`rag-wright` 0.19.0 is RELEASED** (PR #26; the harness-decisions workstream HD-1..10,
> `docs/specs/harness-decisions/plan.md`, ADR-0146: the harness routes D1 (the chat-manager's turn), B1 (a verbatim
> brief) and D2 (the orchestrator's workers) with its own decision model, Jev, at configurable `RoutingThresholds`;
> `routing=None` turns it off; `ModelProfile.forced_tool_choice`; guide
> `docs/specs/public-surface/rulewright-migration-0.19.0.md`). Next: EV-7, PS-30, PS-33; later, tuning the `delegate`
> option's wording. Before it, **`rag-wright` 0.18.0 is RELEASED** (PR #25; PS-48: the
> harness's substrate tests run in the engine on the fabric product; new `harness.recording`, `harness.faults`,
> `harness.preflight`; `__all__` 77 names with a guard; BREAKING `guessed_identifiers`, `worker_names` removed;
> ADR-0139 amended a-i; guide `docs/specs/public-surface/rulewright-migration-0.18.0.md`; TexWright needs nothing until it builds on the
> harness, T-6.2). Next: EV-7, PS-30, PS-33. Before it, **`rag-wright` 0.17.3 is RELEASED** (PR #24; PS-67 and PS-68, TexWright: ArcadeDB
> 26.11.1, so a vector index is not rebuilt on every start, with `warm_vector_indexes` / `rebuild_vector_indexes`
> (ADR-0145); every KG filter field is quoted, so `text` is not a function module on 26.11.1). Next: PS-48, EV-7,
> PS-30, PS-33. Before it, **`rag-wright` 0.17.2 is RELEASED** (PR #23; PS-64 and PS-65, TexWright: a float is written and compared as a
> double, ADR-0143; one loaded BGE model per process with its one lock, ADR-0144). Next: PS-48, EV-7, PS-30, PS-33. Before it,
> **`rag-wright` 0.17.1 is RELEASED** (PR #22; PS-63, TexWright's G8 request: the default record writer keeps one
> edge per type and endpoints, `kg_write(..., ensure_edges=True)`, ADR-0142). Next: PS-48, EV-7, PS-30, PS-33. Before it,
> **`rag-wright` 0.17.0 is RELEASED** (PR #21; TexWright's request: PS-60 a table over
> the chunk cap is split between lines with its header repeated, so every row keeps its span and `TableRow` (ADR-0141);
> PS-61 the default segmenter `segment_layout` is on `pack_sdk`; PS-62 a record table's rows that reach no unit are
> reported, `DocumentReport.unreached_table_rows`). Next: PS-48, EV-7, PS-30, PS-33. Before it,
> **`rag-wright` 0.16.1 is RELEASED** (PR #20; RuleWright's two requests and a finding
> from them: PS-57 a retried contracts-pack write no longer loses a document's clauses, the ArcadeDB conflict budget is
> configurable (default 20 attempts / 2 s cap) and a racing UPSERT's duplicate key is retried; PS-58 a `RecordWriter`
> returns the count that landed; PS-59 the store's client keeps keep-alive connections, one session per thread). Next:
> PS-48, EV-7, PS-30, PS-33. Before it, **`rag-wright` 0.16.0 is RELEASED** (PR #19; TexWright's requests: PS-54 a `Contains`
> substring `where` value, PS-55 only the BGE models on Metal under one process lock (ADR-0140); PS-56 the BGE reranker
> scores again on transformers 5). Before it, **`rag-wright` 0.15.0 is RELEASED** (PR #18; PS-51 the frontend skill draws the shell and
> ships its scaffold, RuleWright's request; PS-52 one workspace embedder under concurrent first use and PS-53 KG calls refuse
> a name that is not an identifier, TexWright's requests). Before it, **`rag-wright` 0.14.1 is RELEASED** (PR #17; TexWright's two requests: PS-49 a retried
> ArcadeDB write conflict no longer prints as an error, PS-50 `ensure_pack_schema` declares a property a pack gains on an
> existing type). Before it, **(2026-10-17): the LangGraph ingestion workstream is RELEASED as `rag-wright` 0.14.0** (PR #16; LGI-1..5,
> `docs/specs/langgraph-ingestion/plan.md`, ADR-0124 amended): `build_ingestion` is a LangGraph graph
> (`IngestionPipeline.graph`, per-document `document_graph`), `aingest(..., checkpointer=, run_id=)` resumes an
> interrupted run (built-in state, strict msgpack safe), `IngestionReport.from_dict`; live old-vs-new parity identical;
> guide `rulewright-migration-0.14.0.md`. Next: PS-48 (harness tests onto the fabric fixture,
> proposed, not started), EV-7, PS-30, PS-33. Before it,
> **(2026-10-15): `rag-wright` 0.13.0 is RELEASED** (PR #15): PS-35 `migrate_span_fields` on the API,
> PS-44 `Range` KG filters (TexWright ER-1), PS-45 `span_search` (G24), PS-46 blank PDF pages never sent to the VLM
> (TexWright's report; ADR-0062 amended), PS-47 `find_blank_pages_with_text` (audit of pre-fix parse caches); guide
> `rulewright-migration-0.13.0.md`. Open: harness behaviour tests onto the fabric fixture, EV-7, PS-30, PS-33. Before it,
> **`rag-wright` 0.11.0 is RELEASED** (PR #13: PS-40 the product-building skills ship,
> PS-41 the skills audit, PS-42 by-slug registration; RuleWright's guide `docs/specs/public-surface/rulewright-migration-0.11.0.md`).
> **PS-43 RELEASED as 0.12.0 (2026-10-15, PR #14)**: `worker_spec(definition=)`, `docs/harness.md` (tables generated by
> `scripts/build_harness_doc.py`), the harness source cleared of RuleWright's vocabulary with a guard; guide
> `rulewright-migration-0.12.0.md`. Before it,
> **(2026-10-14): PS-32 done: the agent harness is the engine's third public tier `rag_wright.harness`**
> (ADR-0139 handover; with PS-39 `ws.embedder` / `api.query_embedder`; RuleWright's guide
> `docs/specs/public-surface/rulewright-migration-0.10.0.md`; RELEASED as `rag-wright` 0.10.0 on 2026-10-14: PyPI + GitHub release `0.10.0`, PR #12). Before it,
> **(2026-10-13): `rag-wright` 0.9.0 is RELEASED** (PS-36 `agent_chat_model`, PS-37 drop/temporary
> workspaces, PS-38 the public gaps a new product hits; the product-starter templates and shipped skills reviewed for
> TexWright; RuleWright's guide `docs/specs/public-surface/rulewright-migration-0.9.0.md`). Harness: ADR-0139, PS-32
> waits on RuleWright's separation. Before it,
> **(2026-10-12) the evals workstream is COMPLETE and RELEASED as `rag-wright` 0.8.0** (PyPI + GitHub release `0.8.0`; ledger
> `docs/specs/evals/plan.md`, EV-0..EV-6; EV-7 optional): gold sets from experts' files, a scorer per capability kind,
> the runner `arun_eval` with an optional Langfuse backend, `EvalReport`, `aevaluate_ingestion`; the reference is
> `docs/evals.md`. With it in 0.8.0: PS-24 (async calls on every event loop, ADR-0135), PS-25 (the release PR bumps
> `uv.lock`), PS-26 (spreadsheet tables glued across blank rows, ADR-0136), PS-27 (a missing database created
> visibly, or refused with `create=False`), PS-28 (answers state their support; "none" abstains, ADR-0137), PS-29 and
> PS-31 (one PDF parse at a time and one locked door to pdfium, `pdf_page_count`; RuleWright issue 0052, ADR-0138).
> RuleWright's guide: `docs/specs/public-surface/rulewright-migration-0.8.0.md`. Open: PS-30 (a process-pool parse,
> later). Before it:
> **The public-surface workstream is COMPLETE and released as `rag-wright` 0.7.0** (ledger
> `docs/specs/public-surface/plan.md`, ADR-0128: two public tiers, `rag_wright.api` for a product's seam and
> `rag_wright.pack_sdk` for a pack's code, enforced by import contracts and a domain-vocabulary guard). Next:
> RuleWright moves from `docs/specs/public-surface/rulewright-migration-0.3.0.md` then `rulewright-migration-0.4.0.md`, `-0.5.0.md`, `-0.6.0.md` and `-0.7.0.md`; PS-R4 (the unit-labelling eval) is done, unreleased. 0.7.0 adds PS-20 (the model server cold-starts from a GPU snapshot, ADR-0132) and PS-22 (the model-call deadline follows the timeout; a token cap on thinking models' structured calls, ADR-0133). Before it,
> the **ingestion-hooks** workstream (ADR-0124) is
> COMPLETE and released as **`rag-wright` 0.2.0** (PyPI + GitHub tag/release `0.2.0`; release process
> `docs/releasing.md`): the generic `build_ingestion` with hooks and domain-neutral defaults, the neutral default
> schema, the reference pack in `rag_wright.packs.{contracts,compliance}` behind an import boundary, generic span
> fields, and the pack-authoring helpers on `rag_wright.api`. Its plan + ledger is
> **`docs/specs/ingestion-hooks/plan.md`** (`ING-*`, all done); every breaking change is in
> `docs/specs/ingestion-hooks/ing8-breaking-changes.md`. **Next (user gates):** the RuleWright migration, done in the
> RuleWright repo from `docs/specs/ingestion-hooks/rulewright-migration-0.2.0.md` (never edited from here), and the
> TexWright build. Open engine follow-ups: `docs/domain-adaptation/_engine-gaps.md`. A new engine workstream gets its
> own plan + ledger under `docs/specs/<name>/`; until one is agreed, read `tasks.md`'s top block for the resume point.
> Earlier workstreams, all complete: engine-prep (`docs/specs/engine-prep/plan.md`, `PREP-*`) and the
> **engine-platform boundary** (engine API layer + capability runtime + de-domaining, ADR-0117/0052/0066/0067;
> `docs/specs/engine-platform/SPEC.md` + `TASKS.md`, the reference for that surface). The root
> `SPEC.md`/`plan.md`/`tasks.md` carry orientation banners (ADR-0052: engine/product split, GraphWright parked);
> historical/superseded docs are under `docs/archive/`, and the ADR index is `docs/adr/README.md`.
>
> **The consolidated doc set** (engine-prep WS2/WS4, audited in ING-5): `docs/concepts.md`, `docs/architecture.md`,
> `docs/installation.md`, `docs/configuration.md`, `docs/workspaces.md`, `docs/quickstart.md` (+ `examples/quickstart.py`),
> `docs/reference-pack.md`, the generated `docs/api/`, and the domain-adaptation guide
> `docs/domain-adaptation/` (ontology authoring, KG construction, entity resolution, authoring capabilities,
> classification & decision models) + `_engine-gaps.md`. The product-starter templates are
> `docs/templates/product-starter/`. `tests/arch/test_doc_references.py` keeps these docs naming only what exists.

Before doing anything else:

1. Read `SPEC.md`.
2. Read `tasks.md` for the current task ledger. This is our shared memory of progress across sessions.
3. Read `docs/adr/` (the Architecture Decision Records) and honor every prior decision.
4. Confirm the Graphify graphs are available (the `framework` graph, covering `docling, the ArcadeDB client, the embedding and reranker clients, the OpenRouter client, the MCP server framework, and the extraction libraries`, and the `project` graph), and that the LangChain docs MCP server is connected.
5. Tell us, in two or three lines, where we are: the last approved task, the next task, and any open question. Then wait for us before starting work.

## The working loop: one task, then stop for us

This is the most important workflow rule in this file. Work one task at a time and keep us in the loop after every task. Never run ahead.

For each task:

1. State which task you are about to do, by its id and the requirement and acceptance criterion it implements (using the scheme in `project structure in section 10; requirements FR-S, FR-C, FR-I, FR-Q`, for example "Task 7, implements FR-5.2, verified by AC-5").
2. Ground the library calls: query the `framework` graph for the exact symbols and signatures you will use, and show us what you found. Do not call an API you have not confirmed exists in the index. Never guess an API.
3. Define or confirm the contract for the task.
4. Write the failing test or tests against that contract (test-driven development, red).
5. Implement the minimum needed to pass (green). This task only. Do not touch other tasks or unrelated files.
6. Run the task's tests and its verify step. Show us the results and the diff.
7. Stop and wait for our explicit approval. Do not mark the task done. Do not start the next task.
8. Only after we approve: mark the task done in `tasks.md`, write an ADR if you made an architectural decision, update any affected docs, and commit all of it in one commit (see Version control). Then stop again and ask before starting the next task.

Hard rules about the gate:

- Never mark a task complete without our explicit approval.
- Never batch tasks. One task, then stop.
- If a task is finished and we have not responded, wait. Do not proceed on your own.
- If our review asks for changes, make them on the same task and return to step 6. Do not advance.

## How to write the code

These reduce rework and keep diffs clean. They bias toward caution over speed; use judgment on trivial steps.

- Think before coding. State your assumptions. If a requirement has more than one reading, present the options rather than picking one silently. If a simpler approach exists, say so and push back. If something is unclear, stop, name what is confusing, and ask.
- Keep it simple. Write the minimum code that satisfies the task and the spec, nothing speculative. No abstractions for single-use code, no configurability that was not asked for, no handling for scenarios the spec does not call for. The spec's required error handling stays; do not add beyond it. If you wrote 200 lines and 50 would do, rewrite it. Ask whether a senior engineer would call it overcomplicated.
- Change surgically. Touch only what the task requires. Do not improve, reformat, or refactor adjacent code that is not part of the task. Match the existing style even if you would do it differently. Remove only the imports or names your own change orphaned; if you spot unrelated dead code, mention it rather than delete it. Every changed line should trace to the task.
- Parallelize LLM calls in evals, tests, scripts, and agentic workflows. Whenever such a loop sends more than one model/LLM call, drive it concurrently with the async + semaphore pattern in the outer loop (`asyncio.Semaphore(N)` for backpressure + `asyncio.to_thread(...)` + `asyncio.gather(...)`, as in `embed_chunks` and `_summarize_all`), never sequentially. LLM calls are network-bound, so this is the same tokens and the same cost but far less wall-clock (sequential loops cost real dead time, e.g. the hour-long re-ingest). `gather` preserves order, so determinism holds; bound N against provider rate limits.

## Long-running background work: stream X/N progress and monitor it (never launch-and-forget)

This is the rule we keep having to repeat, now standing and non-optional. Any task run in the background that can take more than ~30 seconds (a corpus ingest, an eval, model training, a bulk LLM loop, a migration, a framework rebuild) MUST do BOTH of these, every single time:

1. **Emit periodic `X/N` progress to its log/stdout.** A start line stating the total `N`, then `[stage] i/N <what>` (flushed) at a sane cadence (per item or small batch), then an end summary. If the script or function you are about to run does not already stream `X/N` progress, ADD it before running (e.g. a `log(f"[ingest] {i}/{n} {doc_id}")` in the loop). A run whose only output is at the very end is not acceptable, because it is unmonitorable.
2. **Actively monitor it and report to us in `X/N` form.** Poll the log at sensible intervals (a Monitor until-loop, or periodic reads), and tell us where it is (`ingest 4/12, ~2m elapsed`). Never launch a background job and then sit silently waiting for the exit notification. If it stalls or errors, surface it with the offending log line.

This generalizes ADR-0030's training-run rule (progress + loss + checkpoints, always-monitored) to ALL long-running work. It is the fix for the repeated "you launched a background job with no visible progress" failure. When in doubt, over-report.

## Cross-session memory and decisions

State lives in committed files so any session can resume cleanly.

- `tasks.md` is the persistent task ledger. Each task has an id, the requirement and acceptance criterion it implements, a status (`todo`, `in-progress`, `awaiting-approval`, `done`), the files it touches, its verify step, and a one-line note. Keep a short "last approved / next up" summary at the top. Update a status only as the loop above allows, and the `done` status only after our approval.
- `docs/adr/` holds the Architecture Decision Records, one short file each: context, decision, consequences, a few lines each. Write one whenever you make an architectural decision. Give each an id.
- Recall decisions during work. When a task is shaped by a past decision, name the relevant ADR id and follow it. If a task would contradict an existing ADR, stop and raise it with us rather than quietly diverging.

## Version control

Commits are how the memory above becomes durable. Git history is the parallel record of what actually landed, and committed files are the source of truth when a new session resumes.

- Before starting a task, make sure the working tree is clean and committed, so a failed attempt can be discarded with git and you have a known-good point to resume from.
- After we approve a task, commit once, atomically: the code, the updated `tasks.md` status, any new ADR, and updated docs together. Use a **Conventional Commits** subject (it drives release versioning via release-please, ADR-0123; `docs/releasing.md`) and name the task and its requirement and acceptance criterion, for example "feat(Task 7): deterministic comparison node (FR-5.2, AC-5)" — `fix:` for bug fixes, `feat:` for new capability/API, `docs:`/`ci:`/`chore:`/`test:`/`refactor:` for non-user-facing work (these do not trigger a release). For a PR, the squash-merged PR title must follow the same form.
- Whenever you record to memory (a `tasks.md` status change or a new ADR), commit it. Memory and git stay in step.
- Every commit on the main line is a green, reviewed state: tests passing and the task approved. Never commit broken or unreviewed code as a save point on the main line; use a scratch branch for a mid-task checkpoint.
- Never commit secrets or generated data: `.env`, `the ArcadeDB data directory, MinIO/object-store artifacts, parsed-document and embedding caches, evaluation outputs, and model caches`, the environment, and caches stay gitignored.
- `tasks.md` is the authoritative status ledger; git history is the record of what landed. If they ever disagree, stop and raise it with us.
- Commits are local. Ask before pushing to a shared remote.

## Standing architecture rules (from `SPEC.md`)

- One store: ArcadeDB holds both the hybrid retrieval index and the knowledge graph; there is no cross-store join to keep consistent (FR-S.1, tech stack). LanceDB is not a default; it is only the eval-gated Phase 1 fallback for the retrieval leg, behind the query-skill seam (FR-S.5, Phase 1).
- Identifiers are load-bearing and fixed before building: `chunk_id` is source-document id plus chunk index plus content hash; `entity_id` is the canonical registry id. Changing either scheme breaks the link between chunks and graph nodes, so it is an ask-first change (FR-S.2, FR-S.3).
- Provenance and confidence on everything: source document and chunk for text; `EXTRACTED`, `INFERRED`, or `AMBIGUOUS` on graph-derived facts (FR-S.4). No claim without a citation (FR-Q.6).
- Deterministic capabilities are testably deterministic: the RLM chunking capability uses temperature zero or structured output, boundary validation, and a content-hash gate; expensive ingestion stages are content-hash gated (FR-I.1, FR-I.5).
- The RLM skill (FR-C.10) is authored skill content (a SKILL.md), built as ordinary software, and used by the RLM chunking and RLM synthesis capabilities. It is not provided by any build tool and is not a compiler feature in this repo.
- Model-neutral through OpenRouter by default, local open-model deployment supported; structured-output calls go through the model-profile seam, never a hardcoded provider or model flag in code (assumption 2, tech stack).
- The graph is the relationship layer only; heavy structured data is not put in the graph, and no specific external analytics system is assumed to exist inside this component (section 8, boundaries).
- Register each built capability under its FR-C name; the capability contract is what it registers (contract use).
- Ontology is the single source of truth for domain KNOWLEDGE; code holds MECHANISM only (ADR-0066). The domain vocabularies (closed value sets), schema (classes, properties, KG edge types), constraints (applicability, cardinality, deontic polarity, authored as SHACL), and mappings/synonyms live in the ontology `.ttl`, declaratively, engine-wide (ingestion AND query) — never hardcoded in Python. Code holds only behavior (the pipeline, the router, the judge, the cascade) and the prompt-engineering overlay. A new customer domain is a `.ttl` pack, not an engine edit. (Migration is phased; until a piece is moved, name ADR-0066 and do not add new Python-authoritative knowledge.)
- Solve staleness with enforced synchronization, never by demoting the source (ADR-0066, a general principle). When an authoritative source (the ontology) must feed a consumer that also carries concerns the source cannot express (e.g. LLM prompt-engineering), SEPARATE the concerns into `(authoritative source) + (declarative overlay)` and COMPOSE them by generation, with CI enforcing zero drift (regenerate -> diff -> fail on any delta). NEVER merge the two into one hand-edited artifact and move the source of truth into code. A generated-file-goes-stale problem is a tooling problem (make regeneration deterministic and CI-enforced); trading it for "truth lives in code" is a strictly worse architectural problem and the origin of hodge-podge. Think deeply and solve the real problem; do not retreat to hardcoding.
- Model access: `OpenRouter by default (Gemma 4 class for reasoning/generation/vision/RLM; smaller model for chunking/summarization; larger model for quality-sensitive extraction), local open-model deployment supported; structured-output calls go through the model-profile seam`.
- Generative AI only where the spec allows; mechanical work that must be exact stays deterministic and is never hardcoded where the spec says it must be computed.
- Structured output, query side (default, ADR-0045): obtain typed values by **client-side XML-tag parsing**, not server-side guided decoding. The model answers in free text using light `<field>...</field>` tags and we parse them into the Pydantic contract on our side, with bounded retries. Use `models/tag_structured.py::build_tag_structured`, a drop-in for `build_structured` (same `(model_id, schema) -> runnable`; `.invoke` takes a string or a message list). This is LLM-agnostic: free-text terminates fast and correct on every stack we use (self-hosted Gemma 4 / vLLM, OpenRouter/Cerebras, local), whereas server-side guided decoding is not portable (runs away to `max_model_len` on Gemma 4 / vLLM; ~60s/call on Cerebras). Tags, not JSON, because a long-prose field (legal quotes/brackets/newlines) breaks JSON escaping. Scope built now = flat schemas (scalars, enum/Literal, `str | None`, `list[<scalar>]`); `list[<BaseModel>]` (nested) is a documented extension point. Preserve each caller's graceful-degrade contract (a persistent parse failure maps to that caller's degrade value, never a hard error). Ingestion no longer makes per-provision structured LLM calls by default: classifiers plus decision-model (Jev) calls fill the values, and `build_structured` remains the LLM fallback path (`RAG_SEMANTIC_JUDGE=llm`, `RAG_RESIDUAL_EXTRACTOR=llm`).
- Structured output on open models (server-side path, still used by ingestion and any explicit opt-in): many open models (the Qwen and DeepSeek ladder among them) reject a forced tool or schema choice while in thinking or reasoning mode, so structured output is configured through the model-profile seam keyed by model id, applied at the single point where a model is constructed, never by assuming a model supports a forced structured call. The profile carries the structured-output method (default `function_calling`, more broadly supported than `json_schema`) and an optional structured-only extra body that disables thinking on the forced structured call only, leaving free-text and reasoning calls unaffected. Provider flags are empirical and live in the profile config and a dated ADR, never in node or agent code. If a node genuinely needs to reason and then emit a contract as two separable, individually checkable steps, split it into a reasoning node and a structured-emit node instead, and prefer that split at high control for auditability; otherwise use the profile.
- Secrets only in `.env`, never committed.
- Generic engine code never imports a domain pack (ADR-0124, ING-8b/8c). The reference pack lives under `rag_wright.packs` (`packs.contracts`, and `packs.compliance` built on it); everything outside `rag_wright.packs` is generic. The import contracts in `pyproject.toml` `[tool.importlinter]` forbid every generic top-level package from importing `rag_wright.packs`, and `packs.contracts` from importing `packs.compliance`; `tests/arch/test_import_contracts.py` enforces them in the test suite. A new module inside an existing package is covered automatically; a new generic top-level package must be added to `source_modules`. Pack code (and its `.ttl`, skills and data files) goes under its pack.
- Engine-facing docs name only what exists: `tests/arch/test_doc_references.py` checks every `rag_wright.*` symbol, repo path, relative link and Python snippet (engine imports and keyword arguments) in the README, `docs/`, `docs/domain-adaptation/`, the product-starter templates, the skills and this file; historical records (ADRs, specs, archive) are exempt.
- Hermetic tests never reach the network. `tests/conftest.py` fails any test not marked live (`model`, `store`, `parse`, `embed`, `rerank`, `ner`, `fleet`) that looks up a non-local host: mock the call or mark the test live. It also defaults `HF_HUB_OFFLINE=1` so cached Hugging Face models load offline.
- Library grounding: before writing or changing any code that calls a library in `docling, the ArcadeDB client, the embedding and reranker clients, the OpenRouter client, the MCP server framework, and the extraction libraries` (or any indexed library), query the `framework` graph for the exact symbol and signature first. Two tools, two jobs: the code graph (`Graphify`, structure from source) is the source of truth for what exists and its exact signature, and is what grounding resolves against; the LangChain docs Model Context Protocol (MCP) server (hosted, current) is for understanding concepts and how a feature is meant to be wired. The ordering on any unfamiliar surface is docs first to understand, code to confirm, then write the call. Never let a method name seen in prose or an example stand in for confirmation against the code graph; a signature in docs is not proof the installed version has it. When a framework surface has **no source-tree coverage and no MCP** (for example the ArcadeDB SQL vector functions `vector.fuse` / `vector.sparseNeighbors` / the `LSM_*_VECTOR` DDL, which the `arcadedb-python` client does not wrap), ground it by LLM-extracting its relevant vendor docs into the **same single framework index** alongside the Python AST, per ADR-0008: a tight committed corpus under `docs/vendor/`, a cost-once extraction via OpenRouter/DeepSeek V4 Pro (`scripts/extract_arcadedb_docs.py`), and a free additive merge on every rebuild (`scripts/merge_docs_into_framework.py`, run by `refresh_framework_graph.sh`). One index, one authority; do not reverse-engineer a server binary.
- Onboarding a new library into the grounding index (when the capabilities start calling a library that is not grounded yet): first `uv add` it (declare and install), then get its Application Programming Interface (API) into the framework index by one of three routes, then rebuild with `refresh_framework_graph.sh` and query the graph before writing the call. Pick the route by the library's shape. (1) Pip-installed and stable: add the package to the `PKGS` list in `refresh_framework_graph.sh`, so it is indexed from site-packages and version-matched by construction. (2) Not pip-installable on this host, or fast-moving, or a monorepo where the layout matters: clone-stage it the way `vllm` and `fastmcp` are, that is `graphify clone <github-url>` then a staging block in `refresh_framework_graph.sh` that rsyncs the core package into the stage; refresh the clone with `git pull` and keep it at the tag matching the installed version. (3) No source tree and no docs Model Context Protocol (MCP): LLM-extract the vendor docs into the same index per ADR-0008. Two rules hold across all three routes. Ground against BOTH the code graph AND the installed `inspect.signature`, because a clone at latest can drift from the pinned install on a fast-moving library. And watch transitive dependencies: a new library can pull in a package that flips the behavior of code that gates on whether something is importable (adding `fastmcp` pulled in `opentelemetry-api` and activated the observability seam; the fix was to gate activation on a real provider being installed, not on mere importability). One index, one authority.

## Skills to use

- `planning-and-task-breakdown` for the Plan and Tasks phases, read-only Plan Mode first.
- `test-driven-development`, used as contract-first TDD: contract, then failing test, then implement.
- `incremental-implementation`, one task at a time.
- `context-engineering`, load only the relevant spec section and the grounded API per task, not the whole spec.
- `documentation-and-adrs`, ADRs kept short.
- `debugging-and-error-recovery`, on demand only when a task is stuck.
- `using-agent-skills`, to discover and invoke the above.
- `authoring-a-capability` (`.claude/skills/authoring-a-capability/SKILL.md`), when adding a new engine capability of any kind (subgraph/function/model/agent_skill/mcp_tool): the shared registration + ARD + invocation contract (the four surfaces + definition of done), the per-kind specifics, and the conformance guardrail (`tests/capabilities/test_authoring_contract.py`).
- `creating-evals`, to write a capability's eval FIRST (eval-first/TDD) — before implementing it; the gold-set design, per-capability-kind metrics, and the gate-vs-diagnostic split.
- `classifier-opportunity-analysis`, to find where an LLM call can become a deterministic rule / trained classifier / routing decision; then `decision-model` (ask a decision model such as Jev, A/B first), `setfit` (build a trained classifier) or `laya` (fine-tune the open System-1 decision model), with `qwen-vllm-modal` for the bulk teacher-labeling substrate. ADR-0115/0116/0119.
- `decision-model` (`src/rag_wright/.agents/skills/decision-model/SKILL.md`), before adding a decision point or writing questions or criteria for Jev or any model that speaks its Decisions API: when it beats an LLM or a classifier, wiring (`jev_decision`, `DecisionModelProfile`, fallback), and asking it well (state as named fields, literal questions, parts combined in code, thresholds, repeatability), with the measured dead ends (PS-95).
- `deploying-on-modal-for-engine-products` (`src/rag_wright/.agents/skills/deploying-on-modal-for-engine-products/SKILL.md`), before writing or changing any Modal deploy or run script (a model server, a product's web app, a job that runs to completion): which account a command reaches, the base image, installing into the container's interpreter, layering, settings and secrets, Volumes, processes started and stopped, AST guards (ADR-0149).
- `building-an-ingestion-capability` (`.claude/skills/building-an-ingestion-capability/SKILL.md`), when a domain needs its documents ingested with `build_ingestion`: deciding the unit, the extractor and optional hooks, the pack record types, tuning with `evaluate_ingestion`, spreadsheets and embedded files (its example is executed by `tests/skills/test_ingestion_skill_example.py`).
- `using-the-rag-wright-engine`, the CONSUMER-side playbook (for a product repo building on the engine) — kept here, version-matched to the engine; a product pulls it into its own `.claude/skills/`.
- The engine-authored skills above live once in `src/rag_wright/.agents/skills/` and ship in the wheel (PS-10); this repo's `.claude/skills/` entries are symlinks to them, so edit the files there. A product links them from its installed engine (`docs/installation.md`). `tests/arch/test_shipped_skills.py` keeps them packaged, linked and readable from a product repo.
- Skill placement (ADR-0134): a skill written for product developers goes in `src/rag_wright/.agents/skills/` and is linked into a repo's `.claude/skills/` only, never into the global `~/.claude/skills` (that is for the developer's own way-of-working skills); a skill only for working on this repo is a real folder in `.claude/skills/` and is not shipped.
- `Graphify`, for the `framework` and `project` graphs.
- The LangChain docs MCP server (`https://docs.langchain.com/mcp`), for understanding LangGraph and Deep Agents concepts. It explains; it does not confirm. Grounding still resolves against the code graph.

## Phases (each ends with our review gate)

- Phase 0, setup: initialize git with a `.gitignore` covering `.env`, `the ArcadeDB data directory, MinIO/object-store artifacts, parsed-document and embedding caches, evaluation outputs, and model caches`, the environment, and caches; create the environment and declare dependencies per `Python with uv, pytest, and Pydantic`; scaffold the folder hierarchy from the structure section named in `project structure in section 10; requirements FR-S, FR-C, FR-I, FR-Q`; build the `framework` graph from `docling, the ArcadeDB client, the embedding and reranker clients, the OpenRouter client, the MCP server framework, and the extraction libraries` and the `project` graph; make the first commit. Do not implement yet.
- Phase 1, Plan: produce `plan.md` in read-only Plan Mode. We review.
- Phase 2, Tasks: produce `tasks.md`, each task mapped to its requirement and acceptance criterion, with acceptance, verify step, and files. We review.
- Phase 3, Contracts: define the contracts in `src/contracts/` (Pydantic on the default stack). These also serve as `the registered capability contracts each capability is registered under`. We review.
- Phase 4, Build: the working loop above, per task, each with our approval gate.
- Phase 5, Integrate and end to end: wire the components as the spec defines, run the end-to-end scenario or scenarios and any dry run, confirm the acceptance criteria. We review.

## Boundaries

- Always: ground library calls before writing them; run the task's tests before presenting it; keep deterministic work deterministic; keep secrets in `.env`; use the project stack (`Python with uv, pytest, and Pydantic`) for everything; stream `X/N` progress from every long-running background task and actively monitor it, reporting progress to us (never launch-and-forget); stop for our approval after each task; commit each approved task, starting from a clean working tree.
- Ask first: changing `SPEC.md`, adding a dependency, changing the data model or schema, switching models, or attempting any Phase 4 case-by-case component (multi-vector, typed-functional RLM, multimodal embedder, canonical skeleton).
- Never: mark a task done without our approval; start a new task without our approval; launch a long-running background task without `X/N` progress logging and active monitoring (launch-and-forget); on the default stack, run a bare `python`, `python3`, `pip`, or `pip install` command (always `uv run` / `uv add`); declare the environment broken or suggest reinstalling libraries or recreating the env when a command fails (re-run with `uv run` or `uv add` instead); hardcode a provider-specific or model-specific flag (for example a reasoning-disable flag) in node or agent code, or assume an open model supports a forced structured-output choice in thinking mode (use the model-profile seam); commit secrets; violate any standing architecture rule (for example changing an identifier scheme, letting a claim out without a citation, or putting analytical data in the graph).
- Never suggest pausing or stopping. Do NOT offer "pause", "stop here", "shall we pause", "want to take a break", or any equivalent as a recommendation, a closing line, or a menu option (this has been called out repeatedly and is a standing annoyance). WE decide when to pause; we will say so when we want to. At the end of a turn, either present the completed work for approval (per the working loop) or propose only SUBSTANTIVE next actions (the actual next steps of the work). If a task is genuinely finished and there is nothing to do without our input, state that plainly and wait; do not dress it up as a suggestion to pause.

---

## How to reuse

1. Copy this file to `CLAUDE.md` in the new repo, fill in the Project parameters table, and delete the worked example if you like.
2. This file is already filled for RAG_Wright; no placeholders remain.
3. Adjust the Environment section and the stack slots only if the project is not the default Python with uv. Everything else, the human-in-the-loop gate, the session-start routine, the memory and commit rules, the code-quality rules, the skills, the phases, and the boundaries, stays as written.
