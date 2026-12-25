---
name: building-an-agent-harness
description: The blueprint for an agent harness over a retrieval engine - the three-tier loop, the eight doors the domain comes through and how to keep it out, tenancy the model cannot reach, human-in-the-loop under replay, what to do when a step does not finish, context and memory management, per-tier reasoning, and where a decision model pays. Load before building or changing a harness, an agent tier, a tool surface, a middleware or a guardrail. Built on DeepAgents/LangGraph; every rule here was paid for by a live run, and the figures were corrected once a real separation measured them.
---

# Building an agent harness over an engine

Repository paths in this skill (`docs/`, `scripts/`, `tests/`, `src/`) are in the engine repository: read them there or on GitHub, at the tag matching your installed engine.

> **This skill was distilled from a shipped harness and is written for a DIFFERENT product.** It ships in the
> engine wheel; link it into your repo's `.claude/skills/` (`docs/installation.md`).
>
> **Every rule below was paid for by a live run**, and the measurements are kept because they are why
> anybody follows the rule. Where a number appears, it was observed, not estimated.
>
> **What is generic and what is yours.** The loop, the error levels, the deadlines, the interrupt protocol,
> context and memory PLUMBING, metering and the decision taxonomy are generic: they are about running an
> agent, not about your domain. Your tools, your workers, your reports, your prompts, your tenancy shape,
> your ledger schema, your continuation types, your model choice and your checkpointer are all yours.
>
> **That split is more lopsided than it looks, and the next line is the one to believe.** Separating a
> 7,514-line harness yielded roughly **1,750 lines of genuinely generic substrate and ~1,900 lines of
> product code that had to move out of the harness package** -- the rest being prompts and tests. (That
> first figure was 1,300 when the separation was two thirds done; finishing it moved modules INTO the
> liftable set, which is the direction to expect.) If you
> are reading this before building, the payoff is real; if you are reading it to estimate, estimate with
> the script in the next section and not with this sentence.

## FIRST: check whether the engine already SHIPS the substrate

**Do not start by building. Start by importing.**

```python
import importlib
tier = importlib.import_module("rag_wright.harness")   # ModuleNotFoundError -> build; otherwise consume
print(sorted(tier.__all__))
```

**From `rag-wright` 0.10.0 the engine ships it** as `rag_wright.harness`, its third public tier (ADR-0139): the separation was handed over and adopted, and the tier declares `__all__` (reference:
`docs/api/harness.md`). On an older engine the import raises `ModuleNotFoundError` and everything below applies
as instructions. On 0.10.0 or later, **consume the tier**: most of this skill becomes background reading, and
following it as instructions means hand-building several thousand lines the engine ships and maintains. A
product declares an `AgentDefinition` (its `ToolSurface`, the workers that hold it, context type satisfying
`RunScope`, retry set, model id, `AgentPrompts`, rules and decision points) and runs it through `start_run` /
`resume_run` / `stream_run`. **From 0.18.0 it also ships the instruments its evals need**: the run recorder
(`RecordTheContext`), a deterministic fault injector (`Fault`, `InjectFaults`) and a preflight with a
chat-manager-only cut (`what_will_run`, `only_the_chat_manager`). Import everything from `rag_wright.harness`,
never from a submodule.

So check, every time, and pin what you find:

- **Record the tier's surface the way you record the engine's API**, in whatever file already holds that
  pin, and fail your suite when reality disagrees with the record **in either direction**. A guard that
  *skips* while the tier is absent is a guard that never runs -- and the absent state passes trivially, so
  drive it into the published state once with a planted module or you have tested nothing.
- **Require the tier to declare `__all__`.** An undeclared surface makes every import a guess about what
  is public, and under an editable or path dependency an unreleased name is indistinguishable from a
  released one. That mistake has been made twice here.
- **Build the guard BEFORE you consume the tier.** One written after the first import is shaped to agree
  with whatever you happened to import.

**What stays yours either way** is the list in the preamble above, and it does not shrink because the
substrate arrives pre-built: your tools, workers, prompts, tenancy shape, ledger, continuations, model
choice and checkpointer. **The sections below on the eight doors, tenancy the model cannot reach, the
replay rule, and the decision registry apply unchanged to a harness you consume** -- they are about what
you hand the substrate, not about how the loop is written.

**And the second product (build order step 4) survives the tier's arrival with its question inverted.**
Building, it asks *"did I write this generically?"* Consuming, it asks *"does the engine's tier actually
satisfy my seams?"* -- which is the cheaper question and the one you can answer in an afternoon, so there
is no version of this where writing that fake product is wasted.

## If you consume the tier: what it already does, and what is yours

**Start from `examples/harness_quickstart.py`** in the engine repository: a whole product in one file (context,
tools, worker, prompts, definition, entry point), which the engine's tests run, so it is a working composition.
**`examples/agent_quickstart.py` is the next step**: the same shape, its worker acting by code over public data, made
an `agent` capability that is invoked by name, asks back, and is served over MCP, with a live eval beside it.

Most sections below describe a lesson **the tier already implements**. Read those to know what it does for you
and to verify it, not to build it again; a product that cards them as its own work rebuilds the engine.

| the lesson (section below) | who does it when you consume the tier |
|---|---|
| the tool surface and the workers that hold it | **yours**: a `ToolSurface` over your operation registry and a worker roster that holds every operation on it; the tier derives which worker holds what (`worker_operations`) and refuses an operation none holds |
| the context type, tenancy the model cannot reach | **yours**: a context type with `scope` / `shared_scope` and tools reading it from the run; the tier validates the scope and keys memory and threads by it |
| one entry point | **yours**: one function that builds the context from the authenticated principal and calls `start_run` / `resume_run` / `stream_run`; the tier refuses an agent that cannot carry a context |
| take the tool away, the dispatch bound, per-tier reasoning, error levels and their order, signposts | **the tier's**, inside `build_chat_agent` / `build_orchestrator` (`withhold`, `error_middleware`, `DISPATCHES_PER_RUN`) |
| the ask-only tool, workers that cannot ask | **the tier's** (`clarification_tool`, `CANNOT_ASK`): a worker reports `status: "blocked"` with its `need`; what a paused run asked, of every kind, is `RunResult.waiting_on` (a `Pending`), and a `waiting` event on the stream |
| a changed subject confirmed deterministically | **the tier's** (`ConfirmTheView`); your continuation type and its resolution are yours |
| memory that refuses without a context | **the tier's** (`MemoryWithoutTenancy`); you pass the `store` |
| large results passed by reference between tiers | **the tier's** (ADR-0148): a result over `AgentDefinition.hold_over` is held in the store and the model shown a reference with the result's own `result`/`detail`/`answer`/`note`, so fill one; your tool receives real values, your report's fields take references, the person's answer carries values, and `read_result` on every tier reads part of a held result. **Yours**: a durable `store` beside a durable checkpointer (the build refuses without one), `forget_held` (`aforget_held` on an async store) where you remove a thread, `shown_in_full` for a tool a worker must read whole, `hold_over=None` to turn it off |
| two calls written differently that ask the same question | **yours to declare**: `AgentDefinition.same_question`, per `repeatable` tool, a `SameQuestion` naming the arguments whose order does not matter (`unordered`) and a page size with your test of whether a page held every match (`page_size`, `complete`); **the tier's** to serve the second from the record, in one turn or across turns, saying what differed |
| routing D1, B1, D2 with a decision model | **the tier's** (ADR-0146); your descriptions are what it reads, `routing=None` turns it off |
| the durable checkpointer, in its own schema | **yours**, passed as `checkpointer=`; the default is in-memory and loses a suspended run on restart |
| tracing, metering, the run's duration | **the tier's** (`accounted_run`, `harness_tracing_on`, `spend`), on the engine's configuration; the `accounting` object is yours |
| the event contract | **the tier's** `translate`: `stream_run`'s items become `RunEvent`s; your client routes on their names |
| what one question may spend | **yours**: `AgentDefinition.budget` (`RunBudget`, per question, counted from the person's latest message: model calls, tool calls, a reserve each tier keeps for the tiers above it, and `dispatches`, the workers the orchestrator may dispatch per thing asked), and `worker_spec(..., model_calls=, tool_calls=)` for one worker's cap per dispatch; what each tier spent, and what it dispatched or had refused, is `WhatTheRunSpent`, passed as `build_chat_agent(spent=)` |
| what a worker hands back | **yours**: its report, a `WorkerReport` subclass, is the whole of what the orchestrator reads of it (DeepAgents returns the structured report as the `task` reply, not the worker's messages or tool results); key it the way the plan asks, or the orchestrator re-dispatches to recover what the report dropped |
| which model each worker reasons with | **yours**: `definition.model_id_for` for every tier, or `worker_spec(..., model_id=)` for one worker; the tier builds it through the profile seam, meters it under its own id and names it on that worker's verdicts |
| a worker on more than one model | **yours to declare**: `worker_spec(..., pattern=)` (ADR-0167), a `Route` (one model per task), a `Cascade` (cheap models first), a `Vote` or a `BestOf` (several attempts); **the tier's** to run, count and record. See "More than one model, or more than one attempt" below, and `examples/worker_patterns.py` |
| the agent's skills | **yours**: `AgentPrompts.skills` is `{path: text}`, so keep the files anywhere version-controlled and load them |
| your rules, decision points, gold sets, the replay test against YOUR asking tools | **yours**; the grading, the ledger and the instruments are the tier's: declare `rules` and pass `grading=Grading(on_evaluation)` to `build_chat_agent`, and every tier with a rule (the chat-manager included) is recorded and graded |

**The order, consuming:** pin the tier's surface; the context and the entry point; the tool surface; one tier
end to end, live; your checkpointer; your rules, decision points and gold sets; then measure, and tune your
descriptions and `RoutingThresholds` on your own runs.

## The thesis, measured -- and CORRECTED, which is the first lesson

**An earlier version of this skill said "32 modules, 7,514 lines, and only THREE import anything from the
product." That was wrong, and it is worth knowing how wrong before you trust anything else here.** When the
harness was actually separated, module by module, the figures were:

| claimed | measured |
|---|---|
| 3 modules import product code | **13** (6 of them a domain package) |
| 21 name no domain concept | **18** |
| "turning three imports into protocols, not a refactor" | **~1,900 lines of product code to move** |

The claim had been made by counting the *kinds* of door rather than the modules that walk through them, and
it was repeated into a downstream ADR before anybody re-measured. **If you take one thing from this
section: a separability claim you have not derived with a script is a guess, and it will be believed.**

What actually came out of a 7,514-line harness when it was separated: the tool registry and tool surface
(1,129 lines), the worker roster with its domain prompts and reports (226), the continuation types and
their renderer (308), the planning classification, the ledger schema, a vendor and model name, a database
driver, and a context type encoding the product's tenancy. **Not "mostly prompt text."**

What genuinely stayed generic, and did lift: the loop, dispatch, error levels and deadlines, retry
composition, the interrupt protocol, checkpoint and memory plumbing, tracing, the decision taxonomy, the
worker-spec builder, the report envelope. That half is real and worth the work. Finished, it was **13
modules and about 1,750 lines** of the 7,500 -- measured on the three axes intersected, which is the only
figure worth quoting because each axis alone credits modules the others fail.

## The import guard is NECESSARY and NOT SUFFICIENT -- three axes, and a second product

**This is the section the rest of the skill was missing, and its absence cost a full separation's worth of
rework.** "No harness module imports the retrieval primitives" is a good rule and a cheap test. It is also
blind to most of what actually ties a harness to one product:

| axis | question | what it caught |
|---|---|---|
| 1. imports | does a module import product code? | the obvious half |
| 2. vocabulary | does its CODE name a domain concept? | prompts and reports, with comments and docstrings stripped |
| 3. **deployment, vendor, tenancy** | does it carry a choice only THIS product made? | everything the first two missed |

Axis 3 is the one nobody writes. In a harness that passed axes 1 and 2 cleanly it found: a module
hardcoding `"openai:qwen/..."` and an `is_openrouter()` helper; a module importing `psycopg` and converting
a connection URL; four modules keying memory and ledgers on a `(customer, workspace)` pair; and -- the
sharpest -- **the context type every agent is built with, declaring `customer_id` and `workspace_id` as
fields.** A product with one tenancy level, or three, could not fill it.

**And axis 3's own first implementation was blind to that last one**, because it matched call shapes
(`f(customer_id=..., workspace_id=...)`) and not field declarations (`customer_id: UUID`). The most central
instance of the thing it checked for scored zero. **Match declarations too.**

### None of the three measures the thing you actually want

All three ask *"is the substrate coupled to this product?"* -- a necessary condition. None can ask *"is what
the substrate asks for usable by someone who is NOT this product?"* Those come apart, and the gap is where
a bad seam hides: handing the substrate three pre-computed sets scores perfectly on every axis while
letting the next product supply three that disagree with each other.

**So write a second product. On day one, before the seams exist.**

A ~200-line fake product in a domain with nothing in common with yours -- ours was fabric composition
against a product's (e.g. RuleWright's) legal-contract harness -- implementing each seam as it stands. Hermetic: no model, no store, no
credentials. Mark what it cannot do yet as `xfail(strict=True)` so a gap that closes without its exemption
being removed fails.

It is the cheapest high-value test in the whole harness. In one separation it caught, each time before the
code shipped:

- a seam design that would have let a second product state a tier split inconsistent with its own
  classification -- it scored perfectly on all three axes;
- the context type encoding the first product's tenancy;
- a surface contract gaining a parameter (`build(..., only=)`) that an outside implementer could not have
  known about;
- a required member added to a definition object, which every product must now supply.

**The rule it encodes: when a seam changes, change the fake product FIRST.** If that is awkward, the seam is
wrong.

## The doors the domain comes through -- there are EIGHT, not three

**An earlier version of this section said three.** When the harness was separated, these are what actually
had to become seams or move. Build them as doors from the start and the separation is bookkeeping; discover
them later and each one is a refactor with its own test fallout:

| door | shape that worked |
|---|---|
| the tool surface | one object: `build(context, resources, only=None)` + `exposed_names` |
| the worker roster | a tuple of factories, passed in |
| which worker holds which operation | DERIVED by the substrate from the workers; the chat-manager holds none |
| the context type | a `runtime_checkable` protocol whose members are `scope: tuple[str, ...]` and `shared_scope` (a tuple, or `None`) |
| accounting | an object with `collecting()`, `record(...)`, `trace_metadata` |
| the checkpointer | built by the product, accepted by the substrate |
| resuming a suspended run | the continuation renders ITSELF; the substrate asks |
| the agent's chat model | from the engine's model profile, never a string in the substrate |

**Collect them into ONE object the substrate is handed** -- `AgentDefinition`, with FOURTEEN required
fields, and **the substrate derives everything else**. Three are the shape: the tool surface (`surface`), the
worker roster (`workers`) and the context type (`context_schema`). The other eleven are the customization surface, and an agent without them runs but is quietly less capable:
`retry_on`, `message_for`, `model_id_for`, `prompts` (an `AgentPrompts`, eleven fields of its own: every word
the model reads), `repeatable`, `question_argument`, `framings`, `carry_forward`, `rules`, `decision_points` and
`read_framing`. The rest are optional, with defaults: `routing`, `budget`, `hold_over` and `shown_in_full` (results
passed by reference), and `same_question` (per `repeatable` tool, a `SameQuestion` saying which
differences in how a call is written leave it the same question -- an argument whose order does not matter, and a
page size with your test of whether a page held every match -- so the second is served from the record). The
field-by-field reference, generated from the tier, is `docs/harness.md` in the engine repository.

**Build every worker with `worker_spec(..., definition=...)`.** `worker_spec`'s policy parameters default to
inert values, and all but the ledger are fields of the definition you already declared; a worker built
without threading them ran with no retries, no repeat suppression and no decision recording while every test
passed. With `definition=`, each parameter you leave at its default is taken from the definition, and a value
you pass still wins.

That last clause is the whole trick. The alternative -- let the product pass the derived sets too -- is a
smaller diff and scores perfectly on every axis, and it exports an invariant as a convention the next
product can break silently. **If a value follows from two others, derive it on the substrate side.**

### Three doors are still worth building first

Build these three and most of the rest follows:

1. **The tool surface, DERIVED from your operation set.** Never hand-list it. A hand-written manifest
   silently omits the operation somebody added last week, and nothing fails: the capability exists, is
   routed, is tested, is reachable by API, and the agent simply cannot see it. Derive it, and assert exact
   equality against the operation registry.
2. **A tenant-bound facade over the primitives.** One object, built per run from the run's own context,
   exposing moves the agent can recombine. The harness imports the facade and nothing below it. Two guards:
   no method of the facade takes a tenancy key or a document scope, and every primitive that accepts a scope
   is reachable *only* through the facade.
3. **The prompts.** One per tier, plus the workers' skills.

**The facade is not a tool, deliberately.** If the manifest is derived from the operation set in exact
equality, a facade move exposed as a tool would be a tool with no operation behind it and the ratchet would
rightly refuse it. The facade is for composition - what the orchestrator runs in code and what a worker
recombines - not for prompt-directed calling. Both properties hold because they are about different surfaces.

> **Caveat, and it is an honest one: in the harness this came from, the facade was never wired.** It was
> built, specified against two requirements, covered by eight tests -- and across the whole project nothing
> ever called it. Its bridge function had no production caller at all; the tests were the only exerciser,
> which is why that went unnoticed for months.
>
> **So build the facade when a tier actually needs to recombine moves in code, not because this skill lists
> it.** And if you build it early, put one assertion somewhere that a production path reaches it: a
> green test suite over an unwired component looks exactly like a working feature.

## Tenancy the model cannot reach

**The tenant never appears in a tool signature.** Pass it through the framework's injected runtime, which is
excluded from the schema sent to the model:

```
search(question, runtime: ToolRuntime[MyContext])    model sees -> ['question']
search(question, workspace_id: str)                  model sees -> ['question', 'workspace_id']   <- the leak
```

**Parameterize it with your context type.** A bare `ToolRuntime` is `ToolRuntime[None]`: the context still
arrives, but every call logs a `PydanticSerializationUnexpectedValue` warning, because the library checks the
context against `None`.

That is not stylistic. **In a product like this the documents are adversarial by origin** - somebody outside
your company wrote them - so an identifier the model can name is one an injected instruction inside an
uploaded document can name too. The same rule covers the system prompt and any event you stream to a client:
a workspace id in a prompt is a workspace id a document can quote back.

**Ids, not rows.** The context is serialized into the graph on every invocation. A run has no business
carrying a customer's billing status or a user's password hash past the model.

### Memory: four scopes, and the factory must REFUSE rather than fall back

| path | namespace | writable |
|---|---|---|
| per-workspace | `(customer, workspace, "memories")` | by the run |
| per-customer | `(customer, "memories")` | yes: facts true of the customer |
| product-authored | shipped with the product | **no** |
| anything else | ephemeral, for the life of the run | n/a |

**Read your library's fallback before trusting it.** The one here, given no namespace factory, falls back to
a legacy path returning either an agent-scoped namespace or **a single global one**. Both are catastrophic
and neither raises: one global namespace is every customer's memory merged silently, and an agent-scoped one
is shared across every user of the agent by construction - the shape library docs warn about, *"if one user
can write to memory that another user reads, a malicious user could inject instructions into shared state."*

**So forgetting the factory is not a crash; it is a cross-tenant merge that looks like everything working.**
Make the factory read the run context and raise when there is none.

**Authored knowledge and learned memory live in separate namespaces.** A skill is a file you wrote and
reviewed. Memory is what an agent noticed. Promoting one customer's observation into another's run is the
failure that separation exists to prevent, and it is a mechanism, not a tidiness preference.

## One entry point, because context is PER-INVOCATION

Runtime context is per-invocation, not per-thread: **a resume that omits it wakes every tool with a null
context.** Combine that with the memory fallback above and a forgetful resume reads and writes another
tenant's memory, silently, at the moment a human approved an action.

A rule saying "always pass the context" is obeyed until the first refactor. **Make the call site incapable of
omitting it:** one or two functions that take the authenticated principal, build the context themselves, and
expose no parameter through which a caller could supply a different one. Then guard it - nothing else may
invoke an agent, and nothing outside the package may build one.

**On the engine's tier, a surface drives the agent through `AgentDoor`.** Which tier opens a run (`entry`:
`chat_manager`, `orchestrator` for a caller that is itself an agent, or `worker` for one worker as the whole agent) is
a setting, not code. **Register the agent as an `agent` capability** (ADR-0161; `docs/harness.md` section 14) and any
caller invokes it by name with typed input and output, a worker nests it with `agent_tool`, and
`build_capability_mcp` serves it; a route, a job and an
MCP server all depend on the door alone. `build_agent_mcp` serves the agent to other agents (questions asked inline
or returned, long runs as progress, MCP tasks or `wait: false`), and `build_operations_mcp` serves chosen operations
as typed tools beside it. The scope comes from the caller's token on every call; `auth=mcp_auth(McpAuth(...))` gives the OAuth 2.1 that Claude and ChatGPT require (an OIDC proxy over your provider, or a resource server behind one that speaks the MCP flow). See `docs/harness.md` section 5.

## Tiers: three, and the chat-manager holds no product tool

```
user  <->  CHAT-MANAGER      conversation, threads, the view, asking, delegating, relaying
             |
             +-- ORCHESTRATOR    planning, decomposition, fan-out, re-planning
                   |
                   +-- WORKERS   one skill, few tools each; between them, every operation
```

**The chat-manager is the conversation, and nothing else** (ADR-0160). It asks the person, delegates to the
orchestrator, relays what comes back, and keeps the thread and its memory. Its role is the engine's
(`CHAT_MANAGER_PROMPT`); your `AgentPrompts.chat` adds your vocabulary, your screens and what you decline. **Give it
no product tool**: TexWright gave it a direct read surface so a listing would not pay for three tiers, and the tier
answered from its tools instead of delegating - 0 questions of 10 delegated while one query tool was left on it -
refused from a schema it could read, and duplicated what the workers held. Eight prompt rewrites did not move it;
taking the tools away did. The hop it saves is one model call with reasoning off.

**The orchestrator plans and dispatches; it runs nothing.** A tool bound to a model is a tool the model can
call, and there is no way to show it one it may read but not run. So workers hold every operation, and the
orchestrator plans from each worker's description, which the engine ends with what that worker can call. An
operation on the agent's tool surface that no worker holds is refused when the agent is built; a capability
registered in ARD but left off the surface is not affected.

**The routing decision has a structural decider, but not a certain one.** In the engine's tier a decision model
routes the chat-manager's turn (D1, ADR-0146): `delegate`, `ask_the_user` or `reply`, above its threshold; below it,
or without the decision model, the tier's model routes. `reply` keeps every tool (a tool-less `answer` had the model
answer data questions from its own knowledge), and without it a confirmation was delegated and asked again. **A run's
first message goes down verbatim, whoever writes the brief**: told not to, the chat-manager still added details
nobody asked for, and the orchestrator dispatched six times for a two-item list. Take the pen away; do not ask.

**A worker may act by writing code** (ADR-0161; `docs/harness.md` section 13): `worker_spec(..., code=CodeActing(mode=
"codeact" | "ptc"))` gives it `eval`, a QuickJS program that calls its own tools. Every call a program makes is still
the run's - recorded, budgeted, under the error policy - because the bridge would otherwise skip the tool middleware.
The model's profile gates the mode (`code_modes`). Measured: `codeact` 7 calls where `ptc`, holding both its tools and
`eval`, flailed to 23; give a worker whose work is a program only the program.

**Decide where large data is worked on before you write the tool.** A QuickJS program has no files, no network and no
Python: what it computes over is copied into it. Return the rows up to some 20,000 of 30 cells; past that, filter or
total in the tool's own database, or give the worker Python in a sandbox profile (`docs/harness.md` section 13 has the
table). **Time several programs at once, not one**: a hand-over that took 5 s alone took 164 s for five users, and
no test of one had shown it. A program past its `timeout_s` is told so and the worker writes a smaller one, so set the
limit for the program's own work: its waits for tools are not counted.

## Take the tool away. Do not ask the model not to use it.

**This is the single most repeated lesson in this harness**, and it has four faces:

- **A prompt saying "do not ask" is a suggestion; a tool the worker was never given is a fact.** Workers do
  not hold the escalation tool at all, so escalating is structurally the orchestrator's decision.
- **Remove the parameter rather than warn about it.** One warning repeated in four places was obeyed zero
  times in four runs; taking the parameter away fixed what a fifth instruction would not.
- **A bound is a count, not a request.** A tier that re-delegates the same work reads back *"complete,
  nothing further needed"* and delegates again: measured **3 times with reasoning on, 24 times with it off**.
  The right answer is 1, occasionally 2. Both numbers are the model's judgement, so choosing between
  reasoning settings only picks which failure you prefer. A dispatch past the bound never runs - no model
  call, no subagent, no second copy of a reply the tier already has. Twenty-three of those twenty-four were
  pure waste.
  **And a tier handed a report must have nothing to re-derive it with**: with the dispatch bound in place, a
  chat-manager handed a complete report re-derived it with its own direct tools, 6 metered calls becoming 35 for
  the same answer. That is one of the reasons the chat-manager now holds no product tool at all (ADR-0160).
  Measure it as the parent's tool calls after the dispatch's reply, never only by whether the route and the
  answer were right.
- **Withholding is a MIDDLEWARE concern, not a model-profile one.** A provider profile keys on the *model*,
  and every tier runs the same model - so excluding a tool there strips it from the tier that needs it. A
  middleware is attached to a tier, which is the only seam that can say "this agent cannot do X".

Two further details that look optional and are not. **Hide the schema AND refuse the call**: filtering this
turn's tool list does not cover a call arriving from replayed history or a resumed run. And **a refusal is a
signpost, not a wall**: a bare "not found" invited seven more wrong guesses in one run; hand the tier back
what the earlier attempt returned and tell it to answer from that. Return a tool message, never an
exception - an exception reaches the error middleware, finds nothing in the taxonomy, and kills a run that
had merely taken a wrong turn.

## When a step does not finish: a bound says STOP, a policy says WHAT INSTEAD

Four observed failures, and the sequence of getting them wrong is the lesson:

| observed | what bounded it | what is left afterwards |
|---|---|---|
| a worker re-dispatched after it had answered and stated its coverage: 2 dispatches, 325.9s | nothing; the run was working | **not a completion failure at all** - a wrong DECISION |
| the whole-turn deadline killed a run that had already produced correct results | our own clock | **the finished work is in the checkpoint** |
| the caller's ceiling fired at 555s of a 900s budget | the CALLER's clock | **the finished work is in the checkpoint** |
| the grading deadline burned re-asking a model that had just timed out | retries exhausted | **nothing at all** |

**First conclusion: "these are all one bug" was wrong.** Grouping a decision failure with three completion
failures made one policy look sufficient for all four. Drive each one with a fault injector (the engine's tier
ships one, `InjectFaults`) and inspect the aftermath separately.

**Second conclusion, and it saves you a component: the finished work is UNREAD, not LOST.** Two of the four
leave the worker's correct answer verbatim in the checkpoint as a tool message. So "proceed with what
returned, report the gap" is a **read-and-report over state you already persist**, not a progress store that
needs designing.

**Third: the row that leaves nothing needs its own answer.** A policy that assumed partial progress would
render an empty result as a partial answer, which is worse than failing. "Nothing came back" must be
reportable as exactly that.

**Error levels, by who fixes it.** Transient failures retry; tool failures reach the model as a message it
can act on; missing information interrupts for a human; anything unexpected reaches a developer. Runaway
loops are capped - cap model calls and tool calls per invocation of each tier, ending with what you have rather
than raising, so a partial answer still reaches the user. **And bound the run as a whole, with a reserve per tier
above**: per-invocation caps restart on every dispatch, so they never bound the bill, and a run-wide budget with no
reserve lets a worker spend what the tiers above need to compose.

**Composition order is load-bearing.** Retry middleware goes INNER, configured so exceptions reach the
error middleware. The other way round, a tool failure is converted to a message before the retry ever sees
it, and the transient level quietly never fires. Read your library's own note on ordering; it is usually
documented and usually ignored.

**Which failures are recoverable is product knowledge.** Keep the taxonomy in the product and the wrapping in
the harness.

## Human in the loop: the replay rule governs everything

**Interrupting suspends the run, and resuming REPLAYS THE NODE FROM THE START.** Pin it in a test: a node
that prints before and after its interrupt yields `["before", "before", "after"]`, on a fake tier and a live
one.

So a tool that spends money, writes a row or sends a message before its question does it **once on the way in
and again on the way back**, silently, because the second pass looks identical to the first.

**The rule: gather the arguments, interrupt, act only afterwards.** Take it to its conclusion - make the
asking tool do nothing but ask, so there is no "afterwards" to get wrong, and read the function body in a
test to keep it that way.

**A question is a tool, not a middleware gate.** Gating a tool the model already chose is right for "may I do
this?" and wrong for "which of these did you mean?". A clarification is something the model decides it needs,
so it must be something the model can reach for.

**Batch the questions one tier up.** Five workers each asking directly is *correct* and also terrible: five
interruptions arrive one at a time, each stopping everything, with no sign another is behind it. A worker
that would ask instead reports "blocked, I need X" through its structured result, and the orchestrator asks
once. The less obvious benefit is bigger: a need that reaches the orchestrator can often be answered *by* the
orchestrator, which already knows what the conversation settled on, and never troubles the user at all.

**Never bridge the asking tool into a code interpreter**, if you give a tier one (the engine gives none).
A question raised from inside a loop re-runs the whole program on resume - every tool call it had already made,
again, with nothing on screen to say so.

**And a changed subject is confirmed deterministically, never adopted silently.** The user runs one query,
navigates to another, types "what about this one?", and every word of the answer is fluent, cited, and about
the wrong object. **Asking the model to notice it is asking the failure to detect itself.** Compare the
incoming view against the one the thread last confirmed, before the model runs, with the last-confirmed value
in the checkpoint so it survives the process that started the thread.

**A continuation payload is a claim, not permission.** *"A sweep over documents A, B and C"* says what the
user was looking at; it does not authorise reading A, B and C. It arrives from a browser and is then read by
a model, so it is untrusted twice. Re-ask every identifier of the workspace through the choke point you
already have, keep what survives, and treat the rest as **absent rather than refused** - a stale bookmark is
not an error, and raising would put a foreign identifier on the model's path inside a recoverable error.

## Context management, four mechanisms

1. **One per-run record of what was already asked.** Across every recorded run - 194 tool calls - **25 were
   byte-identical repeats**: same tool, same arguments, a second real retrieval for an answer already in the
   transcript. Answer an identical call from the record so the operation never runs and the payload never
   re-enters the context. Three rules: **opt-IN only** (a job's status changes while the run watches it, and
   an asking tool must reach a person every time); key it on the **run**, not the dispatch (a worker
   re-dispatched asks the same question in different words, and a dispatch-scoped record matches nothing);
   and remember that what prevents a wrong answer is the **subject** check, not which brief did the asking.
   **Every tier carries it**: a tier holding tools and no one to hand down to cycled five identical calls until the
   run's call limit stopped it.
   **And the record stops the tool, not the model**: with every repeat served, one model still asked
   seventeen times. So once one call is served a second time to the same context, the next model call has no
   tools and the model must answer. A re-dispatched worker is a fresh context and counts afresh: counted
   run-wide, a third dispatch lost its tools on its first repeat and asked the person to give its tool back. Taking tools away is only half of it: langchain runs any call in the reply whose tool the tier holds, shown or not. So a reply that does nothing -- a call to a tool that model call was not offered, the same call back with the same result twice running, or no text and no call, a tool call written as text, or a call whose arguments did not parse -- is asked for once, told that what came back stands, and then ends the tier with what came back; a run that ended so, or on the run's budget, does not read back as `COMPLETE`. Count what ran by the served marker (`ToolMessage.artifact["served_from_record"]`), never by
   the calls a model emitted.
   **And a quote says what it is**: a served reply quoted the first 400 of 1,875 characters as "this
   is what it returned", and two runs reported a truncated tool result and asked the person, unable to tell a
   cut tool from a cut quote. A cut quote says it is the start, gives both lengths and says the tool did not
   cut it. A tool that returns a dict with a `result`, `detail`, `answer` or `note` sentence is quoted by that
   sentence instead of the start of its payload. **And a quote only saves what the context already holds**: the
   record is the run's but a context is the dispatch's, so a re-dispatched worker never saw the first result; it is
   served the whole of it (the tool still does not run), where 400 characters of it read as a broken tool 4/4.
   **And a resumed run keeps it only if you pass it**: the record lived in the agent object, so a resume on a
   rebuilt agent re-ran a call its paused half had made. Build both halves with the same
   `build_chat_agent(seen=WhatTheRunCalled())`, as you pass the same `ledger=` and `spent=`.
2. **Progressive disclosure for the rare procedure.** What a tier needs on every turn belongs in its prompt
   and must stay decisive at the margin. What it needs occasionally - how to batch a clarification, which
   arises only when a worker comes back blocked - belongs in a skill it sees as a name and one line until it
   applies. **The distinction is frequency, not importance.**
3. **Reference over value.** A surviving identifier is re-fetched by the agent, not snapshotted into the
   prompt: fresh, re-scoped on every fetch, and an id rather than a results array.
4. **Structural caps, labelled as such.** Size limits on a payload exist so an oversized one is refused
   visibly rather than trimmed silently. How big a summary *should* be is measured, not guessed - say which
   kind of number you have written down.

## Reasoning is a per-TIER decision, and the measurement is stark

Same question, same tools, same model, only the reasoning flag differing:

| | duration | output tokens | reasoning tokens | tool chosen |
|---|---|---|---|---|
| reasoning ON | **34.8s** | 1,812 | **1,905** | the same one |
| reasoning OFF | **4.3s** | 42 | 0 | the same one |

**Identical decision, 8x the wall clock, 43x the output.** With no cap the reasoning is unbounded, so one
turn can outlive its own attempt deadline - and the retry reasons just as long, so it fails again. That is
how one evaluation item burned three consecutive attempts and died, and why **68% of a run's wall clock** was
attempts abandoned before they returned. The cost was invisible until abandoned attempts appeared in the
trace at all.

**Again a middleware, not a profile**, for the same reason as withholding: the profile keys on the model and
every tier shares it. And **merge the model settings rather than replacing them**: binding replaces the whole
value, so writing the reasoning flag alone drops the endpoint pin and the usage reporting that came with it.
Nothing fails. The variance simply comes back wearing the pin's name.

**Do not over-claim from one arm.** One question, one sample, one tier justifies turning reasoning off for
*that* tier. The planning tier's job is decomposition and its decisions are the hardest; leave it thinking
until you have measured it.

## More than one model, or more than one attempt

The engine's tier does this for a worker (`pattern=`, `docs/harness.md` section 15). What it cannot decide for you:

**Which pattern, if any.** Start with one model and one attempt, and read your records first.

| what the records show | pattern |
|---|---|
| the cheap model is usually right, and code or a judge can tell when it is not | `Cascade`: cheapest first |
| slips now and then, never the same twice; the answer is a fact, a number or a label | `Vote`: the answer most attempts give |
| both of these | a `Vote` as the cascade's first member, with a check |
| the task itself tells you which model it needs | `Route` |
| writing that is sometimes good and sometimes not | `BestOf`: a judge marks each attempt |
| wrong in the same way each time | none: the prompt, a tool or the data is at fault |

**The check is the part that matters.**

- Without one a cascade notices only an attempt that failed, stopped or said it was blocked, and a vote returns a mistake
  that every attempt makes. Neither notices a confident wrong answer.
- **Code for what code can settle**: ids that exist, totals that add up, citations that are present, types and allowed
  values. It is exact, free and repeatable. `Judge(check=)` runs it first.
- **A `Judge` for what needs reading.** It is shown the task, the report and what the tools returned. Give it one plain
  statement for each thing that is true of a good report ("Every figure in the report is in a tool's result"), never "the
  answer is good". Prefer another model than the workers'.
- **Try the judge before you rely on it**, on reports you know are right as well as wrong (`judge.judge(Checked(...))`;
  the engine's example does this). One that is too lenient lets errors through. One that is too strict does more harm: when
  we measured one, 7 of the 16 answers it rejected were right, and most ended wrong afterwards, because the next attempt
  believed the judge. Its mistakes were mostly about form, which belongs in code.
- **Return the reason, in words the next attempt can use.** "The desk has no record of P-9" tells it what to redo, and
  "invalid" does not.
- **A failing check is visible.** With every attempt rejected the run reads `partial`. Many of those mean the check is
  wrong, or the task fails for a reason no model fixes: missing data, a broken tool or a bad prompt.
- **A judge that cannot be asked accepts nothing**, so an outage of the judge shows as `partial` runs too.

**A second try, `tries=`.** It is 1 by default. Set 2 on a cheap member once the judge has proved itself: on 80 short tasks
without tools a second try corrected 5 of 7 real mistakes for $0.0007, where the strong model corrected 6 for $0.024. Seven
is few and long tasks may differ, so read what your own attempts cost and why they were rejected. `max_tries` bounds them
all, and every later member keeps one.

**Temperature.** Leave it at 0. Raise it only where one model makes several attempts (`Vote` or `BestOf` with `times=`), since
at 0 they mostly repeat each other. 0.7 is a common start, not one we measured. It adds variety and not accuracy: different models are worth more than one
model at a higher setting. A judge stays at 0.

**The rest:**

- **Every attempt costs.** A task that moves up pays for both models, and a vote pays for at least two attempts.
- **Decide `repeat_safe` by reading the worker's tools.** Being able to repeat a write is not enough: the second attempt may
  write a different value, and the first one's stays, a losing vote's too. Let such a worker report, and write in a later step.
- **Hand over what was found, not only what failed.** Measured (25 of 25 handovers finished correctly): given a brief with
  no tool results, the stronger model read every document again and cost more than starting afresh; with them it did not.
- **Several cheap models?** Make the cascade's first member a `Route`: it chooses who tries, and the task then moves up
  past the route's other members. Worth it only when your measurements show the cheap models failing on different kinds of task.
- **Choosing by kind of task?** Declare a `RoutePolicy` rather than writing the function: the members each kind prefers,
  what it needs, your measured quality and a floor. Code keeps a task from a model that cannot read or hold it, and
  refuses when none can. It trusts the profile, so state `input_kinds` and `context_tokens` there.
- **Put a spend cap on the expensive member** (`AgentDoor(spend=SpendLimits(...))`): `RunBudget` counts one question's
  calls, and only a cap bounds the month's bill. A cascade then keeps the cheap answer's failure rather than moving up with
  no money left. Every model used needs a `price`, and several machines need a `SpendStore` in a database they share.
- **Measure on your own tasks before you choose the members.** Give each model the same tasks through your real worker,
  grade with something other than the model, and compare pass rate, cost and time. A handful of tasks finds the faults in
  your setup; it does not rank the models.
- **Read runs, not only the table.** Open a pass and a failure of each kind. In our own pilot a grader passed runs that had
  done nothing, and replies cut at a low output limit looked like a model giving up.
- **Give a thinking model room.** Its output limit covers its thoughts (8,000 tokens was too few for the cheap models we
  ran), and one call is abandoned after 60 seconds and made again, which the provider may still bill. When its calls
  need longer, register its profile with `agent_call_timeout_s`; the turn's own limit grows with it.
- **Let a tool ignore arguments it does not take.** Two cheap models invented one for a function without any, were told so by
  the error, and repeated it until they were stopped.
- **A cap needs the highest cost of a call before it is sent,** not its real cost after: price times the output limit, set
  aside, then replaced. Checking afterwards lets parallel runs pass the cap together.

## Durability and metering

**Checkpoint into the database you already run, in its own schema.** A suspended run must outlive the
process that started it, and a deploy is a reload the user did not ask for - so an in-memory saver loses
every run awaiting a human approval. The real cost is not the driver, it is **schema ownership**: a
checkpointer that creates unqualified tables where your migration autogenerator is looking will produce a
`drop_table` for them, and a routine migration deletes every suspended run. Their own schema makes them
unreflected.

**Zero is a measurement; absent is not.** Record a measured zero - an agent that answered from its own
context still spent planning tokens. Never record an **unmeasured** run as zero: a row of zeros asserts free
work. **Record wall-clock duration even when cost is unmeasurable**, because a self-hosted deployment bills
by the second and duration is the one input that makes the run apportionable later - and it cannot be
backfilled. **A ledger failure never fails the run.**

**One session identifier per run**, so usage can be correlated back by it. Without that the reader falls back
to summing a time window and attributes anything else running at that moment to this caller - unusable the
moment two people ask a question at once. Gate tracing on real **configuration**, never on a package being
importable, and make every telemetry touch degrade to a no-op.

**The event contract is yours, not the framework's.** Forwarding raw chunks makes your client depend on node
names, and every middleware change becomes a front-end change. Translate into a small named set of events.
Put no tenancy in them - a streamed frame is more exposed than a prompt.

## Decisions: enumerate them, and say what decides each one TODAY

**A wrong decision is a stop-the-line event, and rarity is not a defence.** A decision that is wrong once in
fifty runs is a decision you do not control, and it will be wrong in front of a customer on the run that
matters. Routing, classification, dispatch, escalation and guardrail verdicts are all decisions.

So keep a registry of decision points, and give each one **four distinguishable states**, because collapsing
them is how gaps get miscounted in both directions:

| state | meaning |
|---|---|
| recorded | something decides it and we can see what it chose |
| **a real recording gap** | something decides it and nothing records it |
| left out on purpose | recording it here would duplicate a fact owned elsewhere - say so, with the reason |
| **no decider yet** | nothing makes this decision at all; name what would have to exist first |

**The last state is the one worth the effort.** An observer for a decision nobody takes records the model's
implicit guess as though a guardrail had ruled on it. In this harness the content-safety point was attributed
to "a guardrail" that measurably did not exist: every mention of injection was prose in a system prompt, the
only typed exception was a boundary backstop whose own docstring said it should be unreachable, and the
behaviour was exercised only by a test outside the harness. **Build the decider first; the observation is
then trivial.**

**Say plainly what decides each point today, and resist the flattering answer.** In this harness, after a
full phase of work and before ADR-0146: no decision model anywhere in the loop, so most points are plain model
turns where *a 51% call and a 99% call are indistinguishable in the output*. Exactly one point returned a
real confidence, because a tool decided it. That asymmetry is the argument for a decision model, and it only becomes visible
if the registry is honest.

**Where a decision model pays, and where it must never go.** Points that are a model's implicit judgement
with a small fixed option space - delegate or answer, which workers, accept or re-dispatch, escalate or
proceed - are candidates, and the registry doubles as the labelled corpus for training one, provided the
decisions are recorded. **A point already decided by a typed allow-list stays deterministic: replacing a
deterministic check with a probabilistic one is a regression however fast it is.** Shadow-mode first, always.

**The engine's harness now routes three of these with a decision model** (ADR-0146): D1 (ask, delegate or reply, since
ADR-0160), B1 (whether a delegated message is handed over verbatim) and D2 (which workers), each below a
threshold left to the tier's model. Measured on the engine's routing gold sets against the model alone, when D1 still
had direct tools: D1 85.7% against 86.5% on four and 92.2% against 90.0% on twelve; D2 90.0% against 75.6% per worker. There is nothing to register: the harness calls its own decision model. Your
orchestrator's and workers' descriptions are what it reads, so write them to tell the options apart. `docs/harness.md` section 9;
asking any decision model well is the `decision-model` skill.

**Derive a decision from what the tier DID, never from what the model announces.** A model asked to report
its own decision reports an intention.

## Runs are recorded, judged, and become evals

With a trajectory store registered, every run leaves a full record (`docs/harness.md`). Three habits make it pay:

- **Say how each run turned out** (`record_verdict`), from a check in code or a person's complaint. A run nobody judged
  is unknown, not passed.
- **Turn the failures into cases** (`judged_turns`, `write_cases`, `load_cases`), run the agent on them (`agent_task`), and
  compare before and after the fix (`compare_evals`). The `creating-evals` skill, section 8, has the decisions.
- **Name your own kinds of secret once** (`register_secret_patterns`): they are taken out of records and Langfuse traces
  alike. A trace at `verbose` still holds customers' text, and an error's text can hold a key at any level, so never
  put a secret in a prompt and count on the cleaning.

## Grading your own runs

**If you consume the tier, the grader is built for you.** Declare your rules on `AgentDefinition.rules` and pass
`grading=Grading(on_evaluation=...)` to `build_chat_agent`: each tier with a rule of its own (`chat-manager`,
`orchestrator`, `worker`) is recorded and graded when it finishes, and its verdict arrives tagged with the tier.
What stays yours is the rules themselves, delivering each `instruction` into its tier's prompt, and a test that it is
there (`instructions_for`). A rule with a detector is settled in code; a judgement rule is asked of the decision model,
one yes/no per `;`-separated part of its criterion, with each sentence of the answer asked whether it breaks it, over the
tier's run as named fields with every call in order (a rule breaks once one part surely breaks), and
the LLM grader judges a tier only below `Grading(threshold=)` or without the decision model (the LLM grader had
only ever copied the detectors' answers, and a judgement rule is a yes/no). Each verdict says which did, `graded_by`:
`code`, `decision_model` or `llm`. **Write a judgement rule's criterion as short, literal `;`-separated parts**: the
decision model reads literally, and a negated clause ("rather than", "not about which tools") or a conditional one
("a question that did name a subject ... was not declined") is where it stays unsure and the LLM grader is paid for.
A rule code can count ("called no further tool after the dispatch") wants a detector instead. How a decision model is
asked, and what was measured, is the `decision-model` skill. The rest of this section is why the
grader is built the way it is.

**Grading checks how a run behaved, not whether its answer was the right kind.** A rule holds or breaks the same way
for every question. Whether a question should have been answered, refused or declined differs per question, so it
is a gold set scored with `arun_eval` and `score_classification`, not a rule.

**Keep each rule as ONE object holding both the sentence the model reads and the question the grader is
asked.** They are deliberately different sentences for different readers - the model is told what to do, the
grader is asked what happened - and keeping them on one object is what stops them drifting into two copies of
one decision. Record on the same object where the instruction is actually delivered, because it is not always
a prompt: one rule here is delivered as a signpost returned on the wrong call, and a registry assuming
"instruction equals prompt line" would have misrepresented that.

**The detectors are the grader's TOOLS.** A grader asked *"was the worker dispatched once per question?"* can
be wrong; one handed a function that counts cannot. Of six rules here, **five have a deterministic detector**
and the sixth - whether a dispatch restated the user's request faithfully - is the only genuine judgement.
Keep detector-less rules rare, and know which they are.

**Write your own grading middleware rather than subclassing a framework's.** Ours used about a quarter of the
library's and fought the rest: the rubric lived on a shared graph key that two parallel workers cannot both
write (a hard concurrent-update error that presented as a **hang** and cost three live runs to name), the
grader was built with a bare factory so none of our middleware reached it - no retry policy, no deadline, no
one-answer-per-turn, which is how one grader emitted **307 identical detector calls in a single response** -
and a quarter of its body was revision machinery we deliberately did not use.

**Grade on a bounded clock, and a failed grade abandons the GRADE, never the run.** Give the grading pass its
own wall clock *and* a per-attempt clock inside the retry: without the inner one a slow call is
unabandonable, eats the whole budget, and reports as "passed its deadline".

**Your transcripts are adversarial by origin**, because they quote documents somebody else wrote. Fence the
rules, the transcript and the verdict with a per-pass nonce and escape the closer: a rubric a document can
impersonate is worse than no rubric.

## Framework contract drift is silent, and behaviour is the only detector

Four observed, each with a green structural suite at the time:

- **structured output became an optional tool the model may decline.** A minor version change wrapped it in a
  strategy with no forcing; all three graders ended normally with no structured response, and the run scored
  zero on an answer that was correct. **Asking for a nonce-fenced block and parsing it yourself removes the
  failure by construction** - a model always emits text, there is no optional tool left to decline - and it
  drops a model call. Interpolate the shape into the prompt *from the same constant the parser reads*, so the
  instruction and the parser cannot become two copies of one decision.
- **a middleware left the base stack** and the planning tier silently lost its task-list tool.
- **a retry middleware returned its failure as message content**, indistinguishable to a parser from a badly
  formatted answer - which is how a measured "81% parse rate" was entirely an artefact, and how a grader
  re-asked a model that had just timed out. Configure retries to raise, and count "never answered"
  separately from "wrong shape".
- **every generation emitted had a duration of zero** for the project's whole life.

**So: pin the behaviour you depend on with a test that DRIVES it**, not one that asserts a symbol imports.
Importing fine was never the question. And where a framework decision can change under you, prefer a format
you own.

## Instruments lie, and they lie confidently

Four wrong calls in one phase, each stated with confidence: a stall blamed on the provider from a static
heartbeat; workers said to hold a shell by reading a compiled tool node; a parse rate that was entirely the
retry artefact above; and a time split attributed to the engine that was 767.7s ours against 318s theirs.

**A guard or a number that has not been made to fail is not evidence.** Plant the violation, watch it fire,
restore. And when you report a cause, label it: mechanism observed, consistent-with, or timing-only.

## Build order

0. **Check whether the engine ships the substrate** (the first section above). If it does, follow the
   consuming order in "If you consume the tier" instead of this list.
1. **The context object and the single entry point**, with the guard that nothing else may invoke an agent.
   **Give the context an opaque `scope: tuple[str, ...]` from the start**, not named tenancy ids -- it is
   the hardest thing to change later, because every agent is built with it.
2. **The import guard**: no harness module may import the retrieval primitives.
3. **The three-axis measurement as a committed SCRIPT**, not a one-off. Axis 3 (deployment, vendor,
   tenancy) is the one that finds what the others cannot, and declarations must match as well as calls.
4. **The second product**, ~200 lines, hermetic, strict xfails. Before the seams exist, so each seam is
   designed against an outside implementer rather than audited afterwards. **This is the step that was
   missing**, and the one that would have saved the most.
5. **The facade**, with its two guards -- when a tier needs it (see the caveat above).
6. **The derived tool surface**, with exact-equality against the operation registry.
7. **One tier, end to end**, holding the read surface directly. Three tiers before anything has run is a
   hierarchy designed against a prediction.
8. **Error levels and the caps**, in the documented composition order.
9. **Tracing and metering**, before you tune anything - the reasoning cost above was invisible until
   abandoned attempts appeared in the trace.
10. **The durable checkpointer**, in its own schema.
11. **The interrupt protocol**, with the replay test pinned first.
12. **The remaining tiers**, the roster, and the withholding middleware.
13. **The decision registry and the rule registry**, then grading.
14. **Then**, and only with runs recorded, consider a decision model on a point that has one (the engine's
    tier already routes D1, B1 and D2 with one).

## What goes in your project's own child skill

- your tier roster and which operations each tier holds, by name
- your prompts' locked rules, and where each is actually delivered
- the commands: how to run one agent locally, how to replay a recorded run, how to drive a fault
- your decision registry's current four-way split, and which gaps are open
- the defects that recurred in **your** harness, with the run that showed each one

## Verification checklist

**Written for BUILDING the substrate. If you are consuming the engine's tier (the first section), about a
third of these stop being yours** -- the import rule, the three-axis measurement, the vendor/driver/tenancy
rule, the derive-on-the-substrate-side rule, the entry point's context, the middleware order and the
namespace factory's refusal are all properties of code you no longer own. **Verify them rather than
building them, and treat a failure as a finding to raise, not a task.** Everything about your tools, your
prompts, your tenancy shape, your interrupts, your decisions and your grading stays yours in both worlds,
as does the last line.

- [ ] No harness module imports the retrieval primitives (tested)
- [ ] The three-axis measurement is a committed script, and axis 3 matches FIELD DECLARATIONS as well as
      calls -- a context type declaring `customer_id` is the case that hides
- [ ] A second product, in an unrelated domain, builds and runs an agent on the substrate (tested,
      hermetic). Its gaps are `xfail(strict=True)` so one that closes without its exemption being removed
      fails
- [ ] Every value the substrate could DERIVE is derived there, not passed in -- a derived value crossing the
      boundary becomes a convention the next product can break silently
- [ ] Nothing in the substrate names a vendor, a model, a driver or a tenancy key (tested, axis 3)
- [ ] When a seam changed, the second product was changed FIRST
- [ ] The tool manifest is derived from the operation set in exact equality (tested)
- [ ] No tool signature, prompt or streamed event carries a tenancy identifier (tested)
- [ ] The memory namespace factory RAISES without a run context; no fallback path is reachable
- [ ] An agent can only be invoked through the entry point, which cannot omit the context (tested)
- [ ] The replay behaviour of your interrupt is pinned by a test, fake and live
- [ ] Every tool that interrupts does nothing before its question
- [ ] A bound exists for model calls, tool calls and re-dispatch, and each is a count rather than a request
- [ ] Retry middleware is INNER of the error middleware, and failures raise rather than returning as content
- [ ] A worker with a `Cascade`, or a `Vote` first in one, has a check that returns a reason, and a decided `repeat_safe`
- [ ] A `Judge` was tried on reports known to be right and on ones known to be wrong; matters of form are checked in code
- [ ] A measured zero is recorded; an unmeasured run is not recorded as zero
- [ ] Each decision point is in exactly one of the four states, and a test asserts the partition
- [ ] Each graded rule carries both its instruction and its criterion on one object
- [ ] Every new guard was proved by planting its violation and watching it fail
