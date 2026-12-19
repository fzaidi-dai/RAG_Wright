# ADR-0139: The agent harness substrate is engine scope

**Status:** accepted · **Date:** 2026-10-12 · **Amended by:** ADR-0146, ADR-0148, ADR-0160 (no tier split to declare) · **Supersedes in part:** ADR-0052 (the placement of the agent harness
in the product) · **Amends later:** ADR-0041 (an `agent` capability kind, PS-33) · **Related:** ADR-0128 (the public
tiers), ADR-0134 (skill placement), ADR-0015 (the RLM Deep Agent), RuleWright's request of 2026-10-12 and its
ADR-0021 amendment

## Context

ADR-0052 put the agent harness in the product: each product would hand-build its orchestration. RuleWright has
since built one on Deep Agents and LangGraph, and measured it: 32 modules, 7,514 lines. Only three import anything
from the product, and 21 name no domain concept. What it found expensive is domain-free: the loop, error levels and
deadlines, retry composition, human-in-the-loop and the interrupt protocol, replay on resume, chat interaction,
per-layer context management, memory practice (including cross-tenant namespaces), metering, bounded grading,
repeat suppression and the decision registry. Each of those cost it a real defect to get right. What makes the
product what it is lies elsewhere: its tools and the capabilities it gives each agent, the guardrails that read
content, its prompts and skills, its decision models.

Two more products on the engine are planned, and each needs a harness. Left in the product, the substrate would be
written three times and drift three ways. Since ADR-0052 the engine has also been de-domained into a substrate for
building domain products (ADR-0124, ADR-0128); driving its capabilities with agents is part of that job.

A second reason surfaced on review. `create_deep_agent(...)` returns a LangGraph `CompiledStateGraph`, the same type
as the engine's workflow subgraphs, and the capability invoker resolves any `impl_ref` factory without knowing what
is behind it (`capabilities/invoke.py`). So a harness, customised for one job, can itself be registered as a
capability: an agentic capability beside the deterministic functions, the models and the workflow subgraphs. The
RLM capabilities already are this, built by hand (ADR-0015). Only the engine owns the capability layer and ARD, so
only the engine can make that a supported pattern.

## Decision

1. **The agent harness substrate moves into the engine**, as a third public tier, `rag_wright.harness`, beside
   `rag_wright.api` (a product's seam) and `rag_wright.pack_sdk` (a pack's code).
2. **The substrate is what exists, separated; it is not redesigned for products not yet built.** It is RuleWright's
   working harness with its product parts removed. No protocol is added to serve a future product's needs; a
   product customises the substrate through what the agent framework already provides (middleware, tools, prompts,
   skills, subagents and plain functions), and a need it cannot meet that way is an engine request like any other.
3. **RuleWright does the separation**, because the code and the analysis are in its repo. It moves the substrate
   into a package that imports nothing from the product and names no domain concept, its product parts consume
   that package, and it hands the package over. The engine then adopts it (PS-32): the harness imports engine
   code only through `rag_wright.api`, no other engine module imports the harness (import contracts), the
   domain-vocabulary guard covers it, and its deployment-specific dependencies (the Postgres checkpointer) sit in an
   optional extra, `rag-wright[harness]`, so a plain engine install stays as it is.
4. **The product keeps** its tools and operations, its agents and their roster, prompts and skills, the guardrails
   that read content, its decision models, its tenancy model and its UI.
5. **The blueprint ships with the code.** RuleWright's `building-an-agent-harness` skill moves into
   `src/rag_wright/.agents/skills/` (ADR-0134), version-matched to the substrate it describes.
6. **Agentic capabilities are a later, separate workstream (PS-33).** It adds an `agent` capability kind (amending
   ADR-0041: invoked like a subgraph, but declared as non-deterministic, tool-using, possibly pausing for a human,
   and spending against a budget), typed contracts at the boundary, interrupts across the capability boundary,
   deadlines and budgets passed down nested agents, and a worked example on public data. Not started until agreed.

## Consequences

- One substrate, fixed once, for every product's chat agent and later for agentic capabilities.
- The engine's support surface and public API grow; a harness change ships as an engine release. The tier may
  change between minor releases until a second product uses it, and every change goes in that release's migration
  guide.
- `deepagents`, `langgraph` and `langchain-quickjs`, until now used only by the parked RLM agent, move onto a
  supported path. Their floors stay floors (ADR-0112). A product still declares its own floors for the agent
  framework it calls directly (RuleWright's ADR-0021, decision 1).
- Publishing the substrate in the open core cannot be undone. It is accepted because the substrate is not where a
  product's value lies; the product keeps its tools, guardrails, prompts, skills and decision models closed.

## Alternatives considered

- **Each product writes its own** (ADR-0052 as it stood): the same expensive code three times, the same defects
  rediscovered.
- **Wait for a second product's harness, then decide:** guarantees a second copy to merge later.
- **A separate open package, its own repo:** clean scope, but a second CI and release line and an engine-by-harness
  compatibility matrix, every seam change becoming two releases; and agentic capabilities would still need the
  capability layer, which is the engine's.
- **A private shared package:** right only if the harness were where a product's value lies; RuleWright's
  measurement says it is not.

## Correction, 2026-10-13

RuleWright re-measured its harness before starting the separation (its engine request
`2026-10-12-correction-to-the-harness-measurement.md`). The Context's figures were wrong: **13** modules import
something from the product (6 of them a domain package), not three; **16 to 19** name no domain concept once comments
and docstrings are stripped, not 21; **10 modules (1,092 lines) lift unchanged and 22 modules (6,422 lines) need
work** (32 modules, 7,514 lines), so the separation is staged work, not three imports turned into protocols. (These
three figures were first published here as 18, and as 12 / 2,193 lifting against 20 / 5,321; RuleWright's committed
measurement script corrected them the same day, see below.) A third axis, invisible to both of those
measurements, also keeps code product-shaped: deployment choice, vendor names and tenancy shape (a model id and an
`is_openrouter()` helper in code, a direct `psycopg` import, a `(customer, workspace)` memory namespace).

The decision is unchanged; its reasons did not rest on these figures. Two details of it are sharpened:

- **The substrate's seams are the agent framework's own types**, not new protocols: it accepts a LangGraph
  checkpointer, a memory namespace prefix from the caller, and a chat model (or a model profile name), and names no
  model, vendor, database driver or tenancy shape. The product builds the Postgres checkpointer and passes it in, so
  **the engine needs no `rag-wright[harness]` Postgres extra** (Decision 3's extra is withdrawn).
- **PS-32's acceptance gains two checks:** RuleWright's third guard (deployment, vendor and tenancy shape) runs over
  `rag_wright.harness` in the engine's suite, and the engine repeats all three measurements itself at handover.
  Building an agent's chat model from a model profile, with tracing and usage metering, goes on `rag_wright.api`
  first (PS-36), so the product's model code is deleted rather than moved.

### The measurement, as RuleWright's committed script reports it (2026-10-13)

- **The lift/work split counts all three axes.** The first 12 / 2,193 counted only the product-import and
  domain-vocabulary axes, so it credited `models.py` (a vendor named in code) and `checkpoints.py` (a `psycopg`
  import) as lifting unchanged. With the deployment, vendor and tenancy axis, 10 modules (1,092 lines) lift and 22
  (6,422 lines) need work: less lifts for free than first written.
- **The domain-vocabulary count is a band, 16 to 19.** The stem list is curated (14 stems), because a list derived
  from the ontology (173 tokens) holds generic English such as "change" and "available" and would wrongly mark
  generic code as domain-bound. Six stems (audit, document, matter, party, policy, requirement) are both a domain
  term and an ordinary word in a generic harness, so they are counted both ways.
- **The third guard is RuleWright's `tests/test_harness_genericity.py`**, which PS-32 runs over `rag_wright.harness`
  from adoption. It is a ratchet: the known violations may only shrink, a new violation fails, and a stale exemption
  fails, so a finished stage cannot go unrecorded. A re-implementation must read tokens, not lines: four tenancy hits
  (the `customer_id=…, workspace_id=…` pairs in `accounting.py`, `composition.py`, `runs.py` and `tools.py`) span
  source lines and are invisible to `grep`.
- **Progress since:** `models.py` went from 538 to 448 lines (PS-36 adopted: the default model id, `is_openrouter()`,
  both `extra_body` dialects, the provider pin and the profile registration deleted), and `checkpoints.py` left the
  harness as product deployment code, so the deployment axis is 0 and the harness is 31 modules.

## Addendum, 2026-10-13: the run context is the product's, against a protocol

RuleWright found that the substrate's central type, `AgentContext(customer_id, workspace_id, user_id)` (every
agent's `context_schema`), encodes its own two-level tenancy plus a user, so a product scoped any other way cannot
fill it (its engine request `2026-10-13-agentcontext-encodes-our-tenancy-and-our-guard-was-blind.md`). The substrate
reads those fields in two places only: the memory namespace and the run's session key.

**Decision.** The product supplies its own context type; the substrate defines one `runtime_checkable` protocol
whose single member is `scope: tuple[str, ...]`, the caller's namespace prefix this ADR already prescribes. Memory
uses `scope + (<leaf>,)`; the session key is built from `scope` and the run id; an empty scope, or a part containing
the key separator, is refused, so two scopes cannot collide. Starting a run takes the built context, and still
refuses an agent compiled without a `context_schema`, or whose context does not satisfy the protocol. The product's
own fields, typing and construction rules (for RuleWright: frozen, built only from an authenticated session) stay
in the product. Not chosen: a generic `AgentContext[S]` (type machinery for no gain as a `context_schema`) and an
opaque `scope: Any` (loses typing in the product's tools and moves the same question into the prefix).

**Memory has three mounts, and the substrate enforces which a run may learn into** (RuleWright's follow-up, the
same day: its memory is a deliberate hierarchy, its AR-10). The protocol gains an optional
`shared_scope: tuple[str, ...] | None`, the one wider scope a run may promote learned facts into:

- `scope` (required): the run's own writable memory, `scope + (<leaf>,)`, mounted at `/memories/scope/`.
- `shared_scope` (optional): writable, mounted at `/memories/shared/`; it must be a strict, non-empty prefix of
  `scope` (an ancestor in the run's own chain), so it is never sideways, never the root and never outside the run's
  chain. A one-part scope therefore has none; a deeper scope chooses which ancestor, and the substrate checks it.
- the authored, everyone-wide mount (`/memories/product/`): a fixed namespace the substrate owns, read-only by
  construction; the product supplies its contents. A writable scope shared by every tenant cannot be configured.

Not chosen: deriving the parent as `scope[:-1]` (it silently decides which scope learning may promote into, which is
product policy) and caller-supplied prefixes (the substrate could no longer enforce the three rules). The mount
names are neutral; a product names them in its own terms in its prompts.

**PS-32's acceptance gains two items.** RuleWright's `tests/test_greenfield_conformance.py` (a second, different
product implementing the seams, its open gaps as strict expected failures that may only shrink) is a fourth check,
the only one that tests reuse rather than a proxy for it; and the genericity guard is taken at handover in its
updated form (it now also matches field declarations such as `customer_id: <type>`, which it missed before). At
handover this ADR also states that the lift figures above measure decoupling (the substrate imports no product
code), not reusability.

## Handover and adoption, 2026-10-14 (PS-32)

RuleWright handed over the separated substrate (`harness-handover/`, regenerated by its
`scripts/stage_harness_handover.py`: 25 modules, 5,590 lines, three engine-side imports left) and the engine took it
in as `rag_wright.harness`. Measured here at adoption by the committed `scripts/measure_harness_genericity.py`: 26
modules (the 25 plus `definition.py`), 0 product or engine-internal imports, 0 driver imports, 0 tenancy hits, one
vendor word (a trace-metadata key shared with the reference pack's extraction, kept on the ratchet), and 24 to 26 of
26 modules naming no domain concept. **These figures measure decoupling, not reusability**: the evidence for reuse is
the greenfield conformance test (a second, three-part-scope product driving the seams) and a live interrupt-and-resume
run of that product on a real model.

Adoption made four choices the handover left open:

- **The definition types are the tier's.** `AgentDefinition`, `AgentPrompts` and the `ToolSurface` protocol had stayed
  in the product, so the substrate read its main input untyped and a second product could only copy the first's
  dataclasses. They are public in `rag_wright.harness`.
- **One generation emitter.** The engine's `agent_chat_model` gained `trace=False`: the harness builds its model with
  it, so the engine meter only meters and the harness's recorder (tier labels, abandoned attempts) emits each
  generation once. The recorder uses the engine's tracing configuration through `rag_wright.api` (`tracing_on`,
  `trace_level`, `start_generation`, `finish_generation`, `flush_tracing`), not a product settings object.
- **The question encoder is `api.query_embedder()`**, built once per process; its off switch is `RAG_QUESTION_ENCODER`.
- **The tier's surface is `__all__`** (the public names a product imports); everything else is the harness's own.

One defect was fixed on the way in, found by reading and then reproduced: the recorder closed EVERY open span as
"abandoned" whenever another call started or ended, but one recorder serves a whole run, so a parallel worker's
in-flight call was mislabelled and its real end emitted a second, zero-duration generation. Measured: retries of one
model turn share a parent run and a parallel worker's call does not, so only a retry of the same turn now abandons an
earlier attempt (the end-of-run sweep still closes the rest), and a call that fails is closed as an error.


## Amendment (2026-11-12, PS-48a)

Porting the harness's behaviour tests onto the fabric fixture (`tests/harness/fabric.py`) found that a product's
skill without a `description` was skipped by deepagents' skills middleware with only a logged warning, so the model
was never told it existed. `AgentPrompts` now refuses, at declaration, a skill the middleware would never advertise:
one not published at `/skills/<name>/SKILL.md`, or whose frontmatter deepagents' own parser rejects.

## Amendment (2026-11-12, PS-48b)

A failure a product named both in `retry_on` and in `message_for` was never retried: `ToolErrorMiddleware` sits
inside the retry and converted it to a message first, so the product's retry setting silently did nothing (found on
the fabric fixture: one attempt, "try again" handed to the model). `error_middleware` now never converts a failure in
`retry_on`; it is retried, and surfaces once the retries are spent.

## Amendment (2026-11-12, PS-48c)

`build_chat_agent(model=)` passed the model to the chat-manager only; the orchestrator tier beneath it built its own
from `definition.model_id_for`, so an agent built with a scripted model still made a real call on delegating. A model
passed in is now the model of every tier the call builds. Separately, a tool declaring a bare `ToolRuntime` (which is
`ToolRuntime[None]`) logs a serializer warning on every call with a real context; the engine declares none, and the
shipped `building-an-agent-harness` skill now teaches `ToolRuntime[MyContext]`.

## Amendment (2026-11-12, PS-48d)

The id detector `guessed_an_identifier` checked one product's `read_compliance_check(check_id)` in code, so for any
other product it could never fire and every run read as clean; the vocabulary guard enumerated tool names and missed
it. It is replaced by `guessed_identifiers(arguments)`, a detector over the tool arguments the product names (an id
counts as supplied when a dispatch brief or the system prompt carries it). Inferring every `*_id` argument was
rejected: a recording clips each message at 6,000 characters, so an id in a long tool result would read as guessed.
A breaking change to one function; the guard now lists the source product's tool and worker names.

## Amendment (2026-11-12, PS-48e)

The rule detectors and the grader read a run recording that only the source product's eval code wrote, so a second
product could not use either without reverse-engineering its shape. The recorder is now the harness's own,
`rag_wright.harness.recording` (`RecordTheContext` and its read helpers), with the shape documented beside it; writer
and readers are tested against each other, including on recordings the recorder makes from the fabric product's runs.
It and the grading middleware are on the tier's public surface. The harness is a core part of the engine: substrate
code a product still carries (its fault injector and preflight, PS-48h) moves here, and the names products reach
through submodules join `__all__` (PS-48i).

## Amendment (2026-11-13, PS-48f)

`seen.answered_nothing` decided a counted result by one product's keys (`matched_count`, `possible_count`), so another
product's `{"swatch_count": 0}` read as an answer and its repeat was never refused. A result that carries integer
`*_count` fields is now empty when every one of them is zero, whatever they are called; a result without counts keeps
the generic rule (every collection empty).

## Amendment (2026-11-13, PS-48g1)

Porting the worker, tier, batching, dispatch and agent-wiring tests found three gaps. A model a product passes to
`build_chat_agent` or `build_orchestrator` kept DeepAgents' catch-all `general-purpose` subagent, because the profile
that removes it was registered only for a model the engine built, and under a key a model without an identifier is
never looked up by; every passed model now gets it removed too (`models.catch_all_disabled`), so a scripted tier's
roster is production's. `AgentPrompts.worker_filesystem_note` was declared and read by nothing; `worker_spec(definition=)`
now appends it to the worker's prompt unless the prompt already carries it. And the audit of tier middleware against
worker middleware never classified the orchestrator's `SkillsMiddleware`; `NOT_ON_WORKERS` now states why workers do
not carry it.

## Amendment (2026-11-13, PS-48g2)

The orchestrator could not read its own authored skills. `TheSubjectIsNotAFilesystem` let only `/memories/` and
`/large_tool_results/` reach the real filesystem tools, and the skills middleware tells the model to `read_file`
`/skills/<name>/SKILL.md`, so every skill read was answered with the product's "not files" signpost. The rule that
grades filesystem calls already counted `/skills` as the agent's own: two hand-kept lists had drifted.
`filesystem.OWN_ROOTS` (the memory roots plus the skills root) is now the one list, the signpost reads it, and
`rules.OWN_FILESYSTEM` is derived from it.

## Amendment (2026-11-13, PS-48h)

A product's harness evals need two instruments every product would otherwise write for itself: a fault injector
that causes a slow, failing, empty or truncated call deterministically, and a preflight that says what a run will
build, with a cut that measures the chat-manager alone. Both moved from the first product's eval code into the
harness as `harness.faults` (`Fault`, `InjectFaults`) and `harness.preflight` (`what_will_run`, `report`,
`stub_orchestrator`, `only_the_chat_manager`), taking the product's definition instead of importing its roster.
The injector now ships in the wheel, so "off in production" is guarded differently: nothing in the engine
constructs one, asserted over the engine's source.

## Amendment (2026-11-13, PS-48i)

The first product reached into harness submodules for seventeen names its own code needed -- the run's decision
ledger, `run_key`, `build_worker`, `withhold` and the derived tier split among them -- because they were never
exported. They are now in `rag_wright.harness.__all__`, and the surface is guarded: the fabric product (the engine's
stand-in for a greenfield product) imports nothing from a submodule, no engine-facing doc shows a submodule import,
and the names a product's code uses stay exported. `RecordTheDecisions(worker_names=)`, stored and never read (a
decision's options come from the product's declared `DecisionPoint`s), is removed: a breaking change for a caller
passing it. With this, PS-48 is complete: the harness's behaviour is tested in the engine, on the fabric product.

## Amendment (2026-11-25, PS-84)

The orchestrator plans and dispatches; it calls no product operation. The rule of 2026-09-15, *"an operation the
orchestrator cannot see is a plan it cannot make"*, took seeing an operation for holding it: a tool bound to a model is
one the model can call, so the orchestrator held, and could run, every operation no worker held (`orchestrator_direct`),
and its `eval` interpreter bridged the whole surface, the workers' operations included, so a program could bypass every
worker. The rule retires. The orchestrator now binds no operation (it keeps `task`, `write_todos`, routing, batching
the workers' needs, and asking the person); what each worker can do reaches it as text, the name and first line of each
of the worker's tools, which `worker_spec` adds to the worker's description for `task` and the D2 decision to read; an
operation in `planning` that no worker holds is refused when the agent is built, since nothing could run it. The
harness's interpreter is removed (`code_interpreter`, `bridged_tools`, `js_name`), and `orchestrator_direct` and
`orchestrator_reachable` with it: a breaking change. A direct operation is out of reach once a message is delegated, so
a product gives a worker any direct operation that may arrive with planning work.

## Amendment (2026-12-19, PS-102)

A graded tier's evidence was built and dropped inside `graded()`, so grading could only be re-tried by paying for the
agent turn again (TexWright's request `2026-12-19-grading-cannot-be-replayed-or-asked-cheaply`). `Grading` gains
`on_recording`, handed per graded tier, before grading, the recording and the tier's messages (`messages_to_dict`) as
JSON; a callback that raises is logged and the tier is still graded. `regrade(saved, rules=, threshold=, decision_model=, ...)`
grades a saved run on the same path as a live tier (`GradeThisTier._graded`) and returns the same verdict. Additive.

## Amendment (2026-12-19, PS-103)

The decision model's grading state had shared the LLM grader's transcript bound (30 turns x 4,000 characters, the answer
whole), against its vendor's guidance that unrelated state costs it accuracy (TexWright's request, part 2). It gets its
own: `DECIDER_TURNS` (6) x `DECIDER_CHARS_PER_TURN` (500), and the answer's first `DECIDER_ANSWER_SENTENCES` (20). The
trace is unchanged. Measured with `regrade` on a committed gold set (`tests/harness/data/grading_gold.json`, TexWright's
seven judgement rules, pass and planted fail, short and with twelve unrelated earlier exchanges; 3 repeats, 168
`jev-1.14` calls): settled 64 of 84 against 60, none wrong in either arm, mean state 1,753 characters against 18,238.
PS-95's gold set had been lost with a scratchpad; this one is committed with its builder
(`scripts/build_grading_gold.py`) and measurement (`scripts/measure_decider_bounds.py`).

## Amendment (2026-12-20, PS-104)

Every judgement rule of a tier was asked in one decision-model call, and one unsure part sent the whole tier to the LLM
grader. TexWright measured (request `2026-12-20-grade-a-tier-one-rule-per-decider-call-in-parallel`, jev-1.16, threshold
0.8): one rule per call settled 9 of 9 rules, every rule in one call settled 8 of 69 gold tiers. `Grading(rules_per_call=N)`
groups the rules into calls of at most N, gathered; None (the default) keeps one call. The LLM grader is now asked only
about the rules left unsettled, with a rubric naming just those; detector rules are settled in code whenever a decision
model is configured. Each criterion carries `graded_by` (`code`, `decision_model`, `llm`); the verdict's `graded_by` is
the costliest. `regrade(rules_per_call=)` lets a product find its N offline.
