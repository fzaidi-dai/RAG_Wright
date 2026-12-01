# PS-96: large results passed by reference (design)

Status: built, unreleased; design revised 2026-12-02 after TexWright's review
(`TexWright/docs/engine-requests/2026-12-01-ps-96-review-results-by-reference.md`) and approved by the user. Nothing
here is released.

## The problem

In a multi-step plan, nothing passes one worker's result to the next except the models themselves.

1. A worker's tool returns its data (say 30 stock lots) into the worker's context.
2. The worker writes all of it out again in its report, as output tokens.
3. DeepAgents' `task` hands that report back to the orchestrator as a tool result. It stays in the orchestrator's
   context for every call after it, for the rest of the run.
4. The orchestrator writes whatever the next worker needs into that worker's brief, and the next worker reads it
   again.
5. If the next worker passes the values to a tool, it writes them out once more.

So the same data goes through the model context three or four times, and the orchestrator's context grows with every
step of the plan. Every value is also copied by a model, and a model can change what it copies. This holds for every
product on the harness, whatever the data and whatever the model.

TexWright measured it: one traced run over eight cases took 23 model calls and 445,317 input tokens against 47,111
output, and 63% of all input was the same four case dossiers carried across four later turns. A worker also copied a
case list into a later call in a different order, so the same question read as a new one.

## The design

Large data stays where it was produced. Models pass around a short reference to it and read only the part they need.

1. **A large tool result is held where the tool runs**, on every tier. When a tool returns more than the threshold
   (as JSON), the harness holds the whole result and shows the model a reference with a summary instead:

   ```json
   {"$ref": "@h3f9a2c41d0", "holds": "22 records match, of 39 that record the fields filtered on"}
   ```

   Small results are shown as they are, exactly as today.

2. **`holds` is the result's own summary when it has one.** A result that carries `result`, `detail`, `answer` or
   `note` (the keys `seen.Call.quoted()` already prefers, defined in one place for both) uses it. Only a result with
   none of them gets a description of its shape ("30 items, each with lot_id, gsm, composition"). The product's
   words about its own data say more than a shape, and a product keeps one summary, not two.

3. **Workers return their report objects as they do now.** A report field can carry a reference instead of the data
   (`"lots": "@h3f9a2c41d0.lots"`): the report is read with the value the reference names, and validated against the
   worker's report schema with it, so a field typed as a list takes a reference. If a report field is still large (the worker wrote the data out itself), the harness
   holds that field too and shows the orchestrator a reference to it. `status`, `need` and other small fields are
   shown as they are, so everything that reads a report today still reads it.

4. **A reference names a whole result or part of it.**

   | Reference | Names |
   |---|---|
   | `@h3f9a2c41d0` | the whole result |
   | `@h3f9a2c41d0.lots` | one field |
   | `@h3f9a2c41d0.lots[2]` | one item of a list |
   | `@h3f9a2c41d0.lots[].lot_id` | one field of every item |

   The id is random (ten hex characters), drawn per held result and checked against what the run already holds. It
   is not derived from the tool-call id, because not every provider makes those unique, and the harness works with
   every provider. So two workers dispatched side by side can never hold under the same reference.

5. **References travel in briefs and tool arguments.** The orchestrator writes a reference into a brief ("price every
   lot in `@h3f9a2c41d0.lots[].lot_id`"). The worker passes it to a tool as the argument, exactly as written. Before
   the tool runs, the harness replaces the reference with the value, in code. The tool receives the exact values and
   no model wrote them out. **Resolution happens before the product's tool function runs**, so whatever a product
   records inside its tool (its own parameters, its own identifier extraction) sees the real values.

6. **Repeat suppression compares resolved arguments.** The record of what the run has asked (`seen.py`) keys each
   call on the values the tool received, not on the text the model wrote. Two calls that ask the same thing through
   different references, or through a reference and the values it names, are the same call.

7. **`read_result` shows a model the part it names**, for a model that has to reason over the content (for example,
   to choose the best of 30 lots). It returns only what the reference selects.

8. **A reference that names nothing gets a signpost**: what is held and how a reference is written. The tool does not
   run.

9. **A model is told how references work** with one paragraph added to its system prompt, only on calls where a
   reference is in its context. The paragraph says **a reference counts as given**: a product's rules commonly say
   "use only identifiers you were given or a tool returned", and a reference is neither as written, so without that
   sentence the rule and the mechanism contradict each other in the model's own instructions.

10. **The person sees real values.** A reference left in the chat-manager's final answer is replaced with what it
    names before the answer leaves the harness: a scalar in place, a list as one item per line, an object as one
    `field: value` per line. The orchestrator's report keeps its references, so the chat-manager's context stays small
    too. The alternative (the orchestrator reading everything back before it reports) would pull the data back into
    its context, which is the cost this design removes, and a chat-manager with no tools could not read at all.

### What is held, and when

- **The threshold is set per product**, on the `AgentDefinition`, with a higher default than first proposed (400
  characters would hold almost every table result a product returns). Proposed default: 4,000 characters as JSON.
- **A tool can be marked "always shown in full"**, for a worker whose job is to reason over the whole of a result (a
  comparison across cases, for example). The better answer for such a tool is still a smaller projection at the
  source, which is the product's to choose; the marker is for what remains.
- Holding can be turned off for a product, which is today's behaviour.

### Where the data is stored

**Each held result is its own item in the LangGraph store** (`BaseStore`), under `("rag_wright", "held", <thread
id>)`, written once, holding the value and its summary. Nothing is added to the run's state: the signpost lists what
is held from the store.

- **Why not one key in the run state.** LangGraph saves a state key in full at every version it changes. A key that
  accumulates held results would rewrite every earlier result each time a new one is held, as `messages` does today.
  TexWright's checkpointer holds 293 MB with no held results at all, two thirds of it `messages`, and one run reached
  1,687 checkpoints. LangGraph cannot add a state key per result at run time, so a per-result entry means the store.
- Workers reach the same store: a tool sees it as `ToolRuntime.store`, and a nested graph uses its parent's store.
- **A product passes a durable store** (for example `PostgresStore`) to `build_chat_agent`, as it already may for
  memory. With holding on, a durable checkpointer and no store, the harness refuses to build and names the two
  choices: pass a store, or turn holding off. It does not fall back silently to an in-memory store that a resumed run
  would not find. A run on the in-memory checkpointer, which a restart loses anyway, holds in an in-memory store.
- A follow-up message in the same thread can use a reference from an earlier turn, because the item outlives the
  turn.
- **Held results are not removed with the thread**, since the store is not the checkpointer. The harness ships one
  call that removes a thread's held results, for a product to run wherever it removes a thread.
- **Retention.** A held result is the product's data at rest in the product's store. A product whose data must not
  leave an approved place must give the harness a store in that place. The rule for tools stays: hold facts and
  identifiers, and point to documents by id.
- It does not use DeepAgents' `files`, because those are written and read by the model, and it does not use a new
  engine database.

### Rules, grading and recording

- **The recording keeps both halves.** Beside each tool call's arguments as the model wrote them (with references),
  it carries the arguments as the tool received them (resolved). A grader needs what the model was shown; a detector
  that checks values needs what the tool received.
- **`guessed_identifiers` counts a reference that resolved as supplied.** Today it reads the arguments as written and
  checks them against the briefs and the system prompt, so a worker that narrows a reference
  (`@h3f9a2c41d0.lots[0].lot_id` when the brief said `@h3f9a2c41d0.lots`) would be reported as inventing an
  identifier that code supplied exactly. A reference that names nothing never runs a tool, so it cannot reach the
  detector as a call.

### What a product does

Nothing more than pass a durable store, to get the default behaviour. Workers, reports and tools stay as they are.
Optional: set the threshold, and mark the tools whose results are always shown in full.

## What it changes for a product

- **The orchestrator's context stays small** however many workers a plan dispatches, and so does each worker's.
- **Values handed between workers arrive exactly**, because code copies them, not a model.
- **A model can still see the data** when it needs to reason over it, through `read_result`, by asking for that part.
- **Each held result is stored once**, not rewritten with every later step.

## Not in PS-96

Two repeats TexWright paid for are not caused by references: a call differing only in page size, and the same list
of identifiers in a different order. Whether those are the same question is a question for repeat suppression as a
whole, and is carded on its own.

## What has been built

All of the above, unreleased: `harness/handover.py` (`PassByReference` on every tier, `read_result`, `forget_held`),
`AgentDefinition.hold_over` and `shown_in_full`, the recording's `received`, and `guessed_identifiers` reading it.
ADR-0148; `docs/harness.md` section 11.
