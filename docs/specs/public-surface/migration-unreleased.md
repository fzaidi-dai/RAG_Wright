# Migrating to the next release: the harness changes since 0.20.1

For a product building on `rag_wright.harness` (TexWright, RuleWright). Everything here is on the engine's `main` and
not yet released (PS-74 to PS-97, the release hold of 2026-11-22). **A product that installs the engine editable from
a checkout already runs all of it**, so the breaking changes below apply from its next run, not from the release. At
the release this note becomes that version's guide.

The design behind each change is in [`docs/harness.md`](../../harness.md) and the `building-an-agent-harness` skill;
the plan row for each PS id is in [`plan.md`](plan.md).

## 1. Breaking: what you must change

| Change | What to do | PS |
|---|---|---|
| **A durable checkpointer needs a store.** Large tool results are held in the LangGraph store (ADR-0148). With a durable checkpointer (`PostgresSaver`) and no `store=`, `build_chat_agent` refuses to build. | Pass a durable store beside it: `build_chat_agent(..., checkpointer=saver, store=PostgresStore(...))`. Passing `store=` also turns on the agent's durable memory, as it always did. Or set `AgentDefinition.hold_over=None` to turn holding off. | PS-96 |
| **Held results are not removed with the thread.** | Call `forget_held(store, thread_id)` (`aforget_held` on an async store) wherever you remove a thread. | PS-96 |
| **The orchestrator plans and dispatches; it calls no operation itself.** It binds `ask_the_user` and no product operation. The `eval` interpreter is gone, and with it `orchestrator_direct`, `bridged_tools` and `js_name`. | Every operation in `AgentDefinition.planning` that your surface exposes must be held by a worker, or the build raises `ValueError: no worker holds [...]`. A direct operation the chat-manager holds is out of reach once a message is delegated, so give it to a worker too if a delegated question needs it. Remove any import of the three names. | PS-84 |
| **`profile_for` is on `rag_wright.api` only.** | Import it from `rag_wright.api`, not `rag_wright.pack_sdk`. | PS-85 |
| **The per-invocation caps are renamed** to say what they bound: `MODEL_CALLS_PER_RUN` / `TOOL_CALLS_PER_RUN` are `MODEL_CALLS_PER_INVOCATION` / `TOOL_CALLS_PER_INVOCATION` (`rag_wright.harness.errors`). They count per agent invocation: each tier, each dispatch, each resume. | Rename any import. A run's own bound is `AgentDefinition.budget` (section 3). | PS-80 |
| **A resumed run on a fresh agent needs the run's call record.** The record of what the run already asked is held in-process, like the decision ledger and the spend tally. | If you build a new agent to resume a paused run (to find the thread through a durable checkpointer), pass the same `seen=WhatTheRunCalled()` you started with, beside `ledger=` and `spent=`, or calls the paused half made run again. | PS-91 |

## 2. Behaviour you will see, with no code change

**Repeats and replies**
- A repeat served from the run's record carries `ToolMessage.artifact={"served_from_record": n, "serves": ...}`, so you
  can count served repeats apart from real runs. Once one call is served a second time to the same context, the next
  model call has no tools and is told to answer from what it has (PS-74, PS-92).
- A served repeat says what it quotes: a quote that is cut says so and gives both lengths; a context that never saw
  the earlier result (a re-dispatched worker) gets all of it (PS-90).
- A reply that does nothing is re-asked once: no text and no call, a call to a tool the model was not offered, the
  same call returning the same result a third time, or a tool call written as text (`<tool_call>`, bare JSON calls and
  similar). Markup is never taken as the person's answer; a second such reply ends the tier with what came back
  (PS-93, PS-94).
- **A stopped run reads back `RunOutcome.PARTIAL`**, the run budget's stops included, so one rule covers every stop.
  A stop on the budget carries the tool results the tier gathered and says they stand (PS-88, PS-94).

**Routing and dispatch**
- Once the chat-manager has a report back since the person's last message, its next call keeps `ask_the_user` and
  none of your direct tools: it answers from the report. The person's next message, or their answer to a question,
  restores them (PS-76).
- D1 offers your direct tools by the names the model calls them, so a product whose operation and tool names differ
  is routed to them (PS-77). It offers `answer` only when the chat-manager holds a direct tool (PS-87).
- A person's answer to `ask_the_user` is routed as an opening is, and each new message of the person's is a new
  thing asked, so a follow-up in the same run can be delegated (PS-80, PS-87).
- The orchestrator's dispatches are bounded per thing asked, `RunBudget.dispatches` (default 6). A call past it never
  runs and the orchestrator is told to report from what its workers returned (PS-86).
- The chat-manager no longer has `grep` and `glob` (`WITHHELD_FROM_CHAT`); workers keep them (PS-80).
- A plan paused by a worker's question continues where it stopped after the answer, on the same agent or a fresh
  one, nothing re-planned (PS-92, pinned by tests).

**Decision model and grading**
- The default decision model is `jev-1.14`, which falls back to `pplx-decider-v1.2` once when it fails. The run's
  decision ledger (`WhatTheRunDecided`, passed as `ledger=`) records `decision_model` (which answered) and `decision_model_unavailable` (none could) (PS-89).
- A graded verdict gains `graded_by`: `code` (a detector rule, no model call), `decision_model` (a judgement rule,
  one yes/no per `;`-separated part of the criterion and per sentence of the answer) or `llm` (below
  `Grading(threshold=)`, default 0.8, or the decision model unavailable). Its other fields are unchanged (PS-79).
- The decision model grading a tier reads the run as named fields (the tier, the request, its tools, every call in order
  with its arguments and result, the answer), and a rule breaks once one part is surely broken. Measured on 32 cases,
  it settles about 85% of gradings without the LLM grader, up from about a half, with none wrong (PS-95). A verdict's
  gap names only the parts surely broken.

**Large results**
- A tool result over `AgentDefinition.hold_over` (default 4,000 characters as JSON) is shown to the model as
  `{"$ref": "@h…", "holds": ...}`, `holds` being the result's own `result`/`detail`/`answer`/`note` (so fill one).
  Your tool receives real values; a worker's report fields take references; a reference left in the chat-manager's
  answer is replaced with its value. `read_result` is offered on every tier. The recording carries `received`
  beside each call's `args` (PS-96).

## 3. New, for you to opt into

| What | How | PS |
|---|---|---|
| One worker on its own model | `worker_spec(..., model_id="<a registered profile's key>")`; metered under its id, named on its verdicts | PS-78 |
| A budget per question | `AgentDefinition.budget=RunBudget(model_calls=60, tool_calls=100, reserve=2, dispatches=6)` (the defaults) | PS-80, PS-86, PS-88 |
| One worker's caps per dispatch | `worker_spec(..., model_calls=, tool_calls=)` | PS-80 |
| What each tier spent | `build_chat_agent(..., spent=WhatTheRunSpent())`, read as `spent.of(thread_for(context, run_id)).of("<tier or worker>")`, a `TierSpend` | PS-80 |
| What a paused run is waiting on | `RunResult.waiting_on`, a `Pending` (`kind`, `question`, `needs`), and a `waiting` stream event | PS-83 |
| A decision model's fallback | `DecisionModelProfile.fallback` on a profile you register | PS-89 |
| The holding threshold, and tools always shown whole | `AgentDefinition.hold_over`, `shown_in_full` | PS-96 |
| Two calls written differently as one question | `AgentDefinition.same_question={"<tool>": SameQuestion(unordered=frozenset({...}))}`, or `SameQuestion(page_size="<arg>", complete=<your test>)`; the tool must be in `repeatable` | PS-97 |
