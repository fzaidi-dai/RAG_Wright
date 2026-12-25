# Worker patterns: plan and ledger

**Status:** approved 2026-12-23; WP-1, WP-1b, WP-1c, WP-2 and WP-3 done, and MR-1 and MR-2 of the model-routing plan, WP-4, WP-4b, WP-5, MR-6 and MR-7. Part 2 (several answers,
judged answers) redesigned and approved 2026-12-25; WP-6 to WP-11 done, COMPLETE 2026-12-25. Evidence: [research.md](research.md). Decision: ADR-0167.

## Goal

A worker can declare how its attempts are arranged: pick one model, start cheap and move up, take a vote. The engine
builds the graph for it. The orchestrator still sees one ordinary worker with one report. Model routing is the first
user, not a special case.

**Done means:** a product adds one argument to a worker and gets the pattern; a worker without it behaves exactly as
today; and budgets, records, questions to a person, and resume all work the same inside a pattern.

## What a product writes

Illustration from before the build. As built: `Cascade({name: member, name: member}, check=, repeat_safe=)`, two fixed
members, so the `first=Route(...)` below is **not** supported (ADR-0167).

```python
# One worker, on one of several models
worker_spec("lab_report_reader", ..., Findings,
            pattern=Route(members={"deepseek": "deepseek-flash", "qwen": "qwen4-35b"}, default="deepseek"))

# Cheap first, one move up
worker_spec("lab_report_reader", ..., Findings,
            pattern=Cascade(first=Route(...), then="gemini-4-neon", accept=check_findings, repeat_safe=True))
```

A member is a model id, meaning "this same worker on that model", or a full worker spec, for a specialist with its own
prompt and tools. All members of one pattern return the same report type.

## Design

1. **`pattern` sits beside `code` on the spec.** `code` says how one agent acts; `pattern` says how attempts are
   arranged. The spec stays a plain dictionary, as with `code_acting`, so everything that reads a worker's name, tools or
   description keeps working. It becomes a graph last, when the worker is built. This also avoids the `KeyError: 'tools'`
   found in the research.
2. **One builder for both entries.** A worker under the orchestrator and a worker that is the whole agent
   (`AgentDoor(entry="worker")`) go through the same function. Each member is a full engine worker: call record, views,
   grading, error policy, code mode checked against *its own* model, and budget.
3. **Members are counted as `worker/member`**, for example `lab_report_reader/gemini`. The worker's total is their sum.
4. **Budget calls are counted when they start, not when they finish.** Today three parallel calls can all pass a limit
   with one call left. Two ordinary workers dispatched together use the same code, so this fix helps them too. A pattern
   also checks before starting that enough remains for its members to finish. If not, it runs fewer, and says so.
5. **Repeating an attempt is the product's call.** Cascade, vote and best-of can run a task twice, and only the product
   knows whether its writes tolerate that. The build is never refused. `repeat_safe=True` says it is safe; without it, a
   worker with tools gets one warning when it is built. The warning says what idempotence does not cover: two models may
   write *different* values, so a rejected attempt's write can remain, and in a parallel vote the last writer wins
   rather than the winning answer. A worker that must write once should report, and leave the write to a later step.
   Route runs one attempt and needs nothing.
6. **Every dispatch leaves a record:** the members considered and tried, why each was chosen or rejected, its cost and
   the outcome. Model routing builds its long-term record from this.
7. **Reports travel between steps as plain data**, not as the product's class, so a saved run can always be read back.

### How each pattern decides

- **Route.** A function of the product's or the engine's picks a member. The default asks `Decider`, using a written
  description of each member. If it is unavailable or unsure, `default` runs. Model routing supplies its own function
  based on past results and budgets.
- **Cascade.** After the first attempt, `accept` looks at the report. By default a report is accepted when its status is
  `done` and no limit or stall stopped it. A product can add its own check. If rejected, the next member gets a brief
  written by code: the task, the first report, why it was rejected, and the attempt's tool calls with what they returned,
  up to a size limit (MR-2: without the results the next member reads everything again). One move at most.
- **A blocked report moves up before it asks a person.** A cheap model can be wrongly blocked: DeepSeek Flash was, in 2 of
  3 runs of one of our tests (PS-99). If the stronger member is blocked too, its question goes to the person. When the
  answer comes back, the pattern starts at the member that asked, not at the beginning.
- **A failure moves up like a rejection.** If every member fails, the worker reports a failure as it does today.
- **A report the second member's check rejects is never handed up as good** (WP-4): the worker ends as a stopped one does,
  so the run reads `partial`, with the reason and what was reported. A check that itself fails accepts nothing.
- **A move up needs three model calls left in the run's budget**: to read, act and report. Otherwise it is not made, and the
  record says so.
- **The person's answer is matched by count, not by content**: each question the second member asked is owed one dispatch
  that starts there. In another process that is forgotten, and the dispatch starts cheap.

## Tasks

One at a time, each with an approval gate. Every code task ends with a live test, a review and a simplification pass.

### Part 1: route and cheap-first

| Id | Task | Accepted when |
|---|---|---|
| WP-1 (done 2026-12-23) | **Count budget calls at the start.** `SpendTheRunBudget` claims a call before making it, and gives it back if the call fails. The sub-model calls of `rlm` use the same rule | With one call left, three parallel members make one call between them, and so do two ordinary workers; tokens and totals are otherwise unchanged |
| WP-1b (done 2026-12-23) | **An agent used as a tool counts as it goes.** Its calls count against the calling worker's share when they are made, not when it finishes | Two inner agents running together, or one beside another worker, never pass the share; a finished inner agent's spend is counted once; a pause and resume does not count it twice |
| WP-1c (done 2026-12-23) | **A run stopped by a per-invocation cap is not `complete`.** The 25-model-call and 40-tool-call caps end a tier with a message that reads as its answer | A tier stopped by either cap reads back as `partial`, or `nothing_came_back`, as a budget stop does, at every entry; a real answer is still `complete` |
| WP-2 (done 2026-12-24) | **Pattern support, with Route.** The `pattern` setting, the shared builder, members, tallies, the dispatch record | A routed worker works under the orchestrator and as the whole agent; only the chosen member runs; a tool's question pauses and resumes inside it; a worker with no pattern builds the same graph as before; live on two models |
| WP-3 (done 2026-12-24) | **See it.** Members nested correctly in Langfuse, and named in the run events a product receives; each dispatch's record told as an event, because the door drops a finished run's tally | A live trace shows worker, member and calls in order, with each member's cost; a client can tell which member is working |
| WP-4 (done 2026-12-24) | **Cascade.** The check, the brief, one move up, `repeat_safe` | An accepted first attempt never calls the second; a rejection, a failure and a blocked report each move up once; both blocked asks the person once and resumes at the right member; live, a rejected answer is redone |
| WP-5 (done 2026-12-24) | **Documents.** ADR-0167, `docs/harness.md`, the harness skill, a runnable example | The documentation checks pass; the example runs live |
| WP-4b (done 2026-12-24) | **A cascade that first chooses.** Its first member may be a `Route`, so one of several cheap models tries before the move up. In the plan's sketch and left out of WP-4; approved 2026-12-24, before MR-6 | The route's choice and both attempts are in one record; the stronger member still runs at most once; a person's answer returns to the member that asked |

### Part 2: several answers, and answers that are checked

Redesigned and approved 2026-12-25. It no longer waits for MR-5.

| Id | Task | Accepted when |
|---|---|---|
| WP-6 (done 2026-12-25) | **`Same` and `Judge`**, the two parts the rest is built on. `Judge` also works at once as a `Cascade`'s `check` | On a gold set of pairs, no two answers that differ in a fact are called the same; on planted mistakes, no wrong answer is passed; a judge that fails, or cannot tell, accepts nothing; a judge's calls count against the run's budget and are not read as the agent's words |
| WP-7 (done 2026-12-25) | **The temperature setting, and `Vote`.** `worker_spec(temperature=)` and `Vote(temperature=)`; 0 stays the default | Votes are counted in code; one failed member does not fail the rest; a settled vote starts no more attempts; no majority reads `partial` with the answers that competed; a restart does not rerun finished members; the budget holds |
| WP-8 (done 2026-12-25) | **`BestOf`.** The `Judge` marks each answer by itself, and code takes the one that meets the most criteria | An answer that misses a required criterion is never returned as good; the order of the answers does not change the winner |
| WP-9 (done 2026-12-25) | **`Cascade` with more models, `tries` and `max_tries`**, generate and check being its one-model case | Today's cascades run unchanged; a retry gets the judge's reasons; the last model always has a try left; an answer that never passes reads `partial` |
| WP-10 (done 2026-12-25) | **`Vote` as a cascade's first step** | Cheap models that disagree move up once to the next model; so does a majority answer the cascade's check or `Judge` rejects, with the reasons; a majority it accepts, or one with no check, does not |
| WP-10b (done 2026-12-25: [second-try.md](second-try.md)) | **Measure whether a second try on a cheap model pays**, on a small set of tasks and never the full public benchmarks. The exact number of calls and the cost are approved before anything runs | For answers the check rejected: how often the second try fixes one, what it costs with its judgement, and what going straight to the stronger model costs and how often that is right. WP-11 writes its advice on `tries` from this |
| WP-10c (done 2026-12-25) | **A second try gives a whole report**: the words a member tries again with say that its new report replaces the old one | A test of the words; the tasks of WP-10b whose second try lost calls, live, keep them |
| WP-11 (done 2026-12-25) | **Skill and docs**: when to use which, temperature, choosing a judge | The documentation checks pass; the example runs live |

**`Same`: are two answers the same?** It never says which is right. The product names the report's fields that matter.
Exact fields (numbers, dates, ids, labels, yes or no) are compared in code, and a difference there settles it. For
fields compared by meaning, the decision model is given the task and both texts and asked whether they differ in a fact
that matters. Unsure, or unavailable, counts as different, so no majority is invented. An answer joins a group only when
it matches every answer in it.

**`Judge`: is this answer good enough?** Each criterion is met, not met, or cannot be told, with a reason. The product's
own check in code runs first, then the decision model, then an LLM for what is unsettled or needs a written reason. It is
shown the task, the report and what the tools returned, and never the worker's own reasoning. A judge that fails or
cannot tell accepts nothing.

**`Vote`.** One agent N times and several agents once are the same pattern: no attempt sees another. It starts just
enough attempts for a majority, and more only when they disagree. A majority is more than half of the N asked for, so
failed attempts do not lower the bar. It returns one of the winning reports as it was written, never a blend. With no
majority the worker reads `partial`, unless the product asked for a `Judge` to choose. A blocked attempt does not vote; a
person is asked once, and only when there is no majority without them.

**`Cascade` with a judge.** The cheapest model answers and the judge checks it. A rejected model tries again in its own
conversation, with the judge's reasons, up to `tries` (1 unless set). The next model gets a brief: the task, the last
report, what the tools returned, and the judge's reasons from every attempt so far. It ends when an answer passes or
`max_tries` is used, and then reads `partial` with the best attempt and why it failed. One try is always kept for every
model still to come. It moves up early when a model fails, is blocked, or a retry changes nothing; it stops when the judge cannot be
asked, or two models in turn leave it unable to tell (changed in WP-9: the first may only not have looked). When every model misses the same criterion, the record says the
criterion or the judge may be wrong. The product gives the order: price per token misleads, because models write very
different amounts.

**`Vote` as a cascade's first step.** Agreement is not correctness: a mistake every attempt makes wins its vote. So the
cascade's check or `Judge` also reads the majority answer, and one it rejects goes to the next model with the reasons.
That is one more judgement for each settled vote, and only when the product gave a judge.

**Temperature.** 0 everywhere unless the product sets it, and the engine never raises it by itself. `Same` and `Judge` are
always at 0. One agent voting with itself at 0 gives a warning, since its attempts will mostly repeat. 0 is the most
repeatable setting, not a guarantee.

**Why not `RubricMiddleware`.** When its grader fails, the answer nobody checked stands as the result
(`grader_error`), and it shows its grader at most 30 messages of 4,000 characters. Its rubric is also one state key, which
two workers running together cannot both write (`harness/grading.py`).

**To measure (WP-10b):** whether a second try on a cheap model is worth its cost, before recommending `tries=2`.

### Not planned

- **Patterns the model writes itself** (dynamic subagents). A tool's question to a person is lost there, and starts
  bypass our limit. Reopen when a product has work whose parts cannot be known in advance.
- **Tournaments and debate.** No need yet.
- **A graph language for products.** They get named patterns.
- **A LangChain upgrade.** Nothing here needs it.

## Order with model routing

WP-1 → WP-1b → WP-1c → WP-2 → WP-3 → MR-1 (profiles for the two new models) → MR-2 (can Gemini work from a brief) → WP-4 → WP-5 → MR-3 to
MR-4 (MR-5 parked 2026-12-24) → WP-4b → MR-6 onward. Then WP-6 → WP-7 → WP-8 → WP-9 → WP-10 → WP-10b → WP-10c → WP-11.

MR-1 and MR-2 come before the cascade because its brief depends on what MR-2 finds. WP-2 can be tested live on models
that are already registered.

## Risks

| Risk | What we do |
|---|---|
| Changing the budget count alters existing runs | WP-1 is its own task; the existing budget tests must pass unchanged |
| Code that looks up a worker by name misses `worker/member` | WP-2 lists every reader first (tally, decisions, grading, events) and tests each |
| A check accepts a wrong answer that looks right | Expected. Late verdicts in the model-routing plan deal with it |
| Moving up on a blocked report wastes a strong run when the person really is needed | At most one run per question; the record shows how often. A product's check can send it straight to the person |
| The way we take a compiled worker out of DeepAgents breaks on an upgrade | It already fails loudly (`_compiled_subagent`); patterns add no second copy of it |

## Cost

Live tests are a few calls per task. Any step that needs more than about 50 paid calls is priced and brought for approval
first. The benchmark spending stays in the model-routing plan.

## Decisions

| Decision | When |
|---|---|
| The design and the order above | 2026-12-23 |
| A blocked report moves up before asking the person | 2026-12-23 |
| Declaring a worker safe to repeat is optional, because its writes may be idempotent and only the product knows; undeclared is a warning, not a refusal | 2026-12-23 |
| Part 2 as above. With no majority, `partial`, and a judge chooses only when asked to; the judge is by default another model than the worker's; a retry continues the worker's own conversation; the temperature stays 0 unless the product sets it; a judge works across a cascade of models with a total number of tries | 2026-12-25 |
| In a cascade, a majority answer is judged too before it is accepted (WP-10); before, a settled vote never moved up | 2026-12-25 |
