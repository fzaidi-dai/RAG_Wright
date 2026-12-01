# PS-96: large results passed by reference (proposed design)

Status: proposal, for review by TexWright before it is built. Nothing here is released.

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

## The proposal

Large data stays where it was produced, in the run's LangGraph state. Models pass around a short reference to it and
read only the part they need.

1. **A large tool result is held where the tool runs.** When a worker's tool returns more than a threshold (proposed:
   400 characters as JSON), the harness stores the whole result and shows the worker a reference with a short
   summary instead:

   ```json
   {"$ref": "@r1a2b3c", "holds": "30 items, each with lot_id, gsm, composition"}
   ```

   Small results are shown as they are, exactly as today.

2. **Workers return their report objects as they do now.** A report field can carry a reference instead of the data
   (`"lots": "@r1a2b3c"`). If a report field is still large (the worker wrote the data out itself), the harness holds
   that field too and shows the orchestrator a reference to it. `status`, `need` and other small fields are shown as
   they are, so everything that reads a report today still reads it.

3. **A reference names a whole result or part of it.**

   | Reference | Names |
   |---|---|
   | `@r1a2b3c` | the whole result |
   | `@r1a2b3c.lots` | one field |
   | `@r1a2b3c.lots[2]` | one item of a list |
   | `@r1a2b3c.lots[].lot_id` | one field of every item |

4. **References travel in briefs and tool arguments.** The orchestrator writes a reference into a brief ("price every
   lot in `@r1a2b3c.lots[].lot_id`"). The worker passes it to a tool as the argument, exactly as written. Before the tool
   runs, the harness replaces the reference with the value, in code. The tool receives the exact values and no model
   wrote them out.

5. **`read_result` shows a model the part it names**, for a model that has to reason over the content (for example,
   to choose the best of 30 lots). It returns only what the reference selects.

6. **A reference that names nothing gets a signpost**: what is held and how a reference is written. The tool does not
   run.

7. **A model is told how references work** with one paragraph added to its system prompt, but only on calls where a
   reference is in its context.

### Where the data is stored

It goes in the run's LangGraph state, under one harness key that every tier declares.

- The product's own checkpointer saves it, so a durable checkpointer (for example `PostgresSaver`) makes it durable
  too. It resumes with the run, and a follow-up message in the same run can use a reference from an earlier turn. It
  is removed along with the thread.
- DeepAgents passes a declared state key down to each worker and takes it back up. Two workers dispatched side by side
  both write to it, so the key merges writes rather than replacing them.
- It does not use the LangGraph store (`BaseStore`). That is cross-run memory, where per-run data would leak between
  runs and need its own cleanup.
- It does not use DeepAgents' `files`, because those are written and read by the model.
- It does not use a new engine database.

### What a product does

Nothing, to get the default behaviour. Workers, reports and tools stay as they are.

## What it changes for a product

- **The orchestrator's context stays small** however many workers a plan dispatches, and so does each worker's.
- **Values handed between workers arrive exactly**, because code copies them, not a model.
- **A model can still see the data** when it needs to reason over it, through `read_result`, by asking for that part.

## Open questions for TexWright

1. **What the person sees.** The final answer has to contain real values, not references. Today the orchestrator's
   report is text that the chat-manager answers from. Should the orchestrator read what it needs (`read_result`)
   before it writes its report, or should the harness replace any reference left in the final answer with its value?
2. **Rules and grading.** Your detectors and the grader read the recorded transcript. With references in it, a rule
   such as `answer-from-the-record` would see `@r1a2b3c` where it now sees data. Should the recording keep references
   (what the model was actually shown) and give the grader the held data beside it?
3. **Workers that must read everything.** Some of your workers may need the whole of a large result to do their job
   (comparing all attempts, for example). Is a threshold per tool useful, or a way for a tool to be marked "always
   shown in full"?
4. **The threshold.** Is 400 characters a sensible default for your tool results, or would you set it per product?
5. **Size in your checkpointer.** Held results are saved at each step. Are any of your tool results large enough
   (whole documents, long tables) that this matters for your storage? The rule would be: hold facts and identifiers,
   and point to documents by id.
6. **Your eval tooling.** Does anything of yours parse `task` results or tool results from the transcript in a way that
   would break if a large field became a `{"$ref": ...}` object?
7. **Anything we have not thought of** from running real multi-step plans.

## What has been built so far

Unreleased and uncommitted: holding a worker's report on the orchestrator, reference selection, resolution in tool
arguments, `read_result` and the signpost, with tests. Holding large tool results where the tool runs (point 1) is
not built yet. It waits on this review.
