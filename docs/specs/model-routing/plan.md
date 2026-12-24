# Model routing: plan and ledger

**Status:** proposed 2026-12-23, awaiting approval; MR-1 (done 2026-12-24), MR-2 (done 2026-12-24) were approved on their own, and so were MR-3 (done 2026-12-24) and MR-4 (done 2026-12-24; [the pilot](pilot.md)). MR-6 (done 2026-12-24) was approved on its own too, and so was MR-7 (done 2026-12-24); MR-5 is parked. Nothing else is approved. Evidence and sources: [research.md](research.md).

**Built on worker patterns** ([plan](../worker-patterns/plan.md), 2026-12-23): a routed worker is an ordinary worker with a
route and a cascade. That plan builds how attempts are arranged. This one supplies the policy behind the choice, the
spending caps, and the learning, all of which span many runs. The order across both plans is in the worker-patterns plan.

## Goal

An agent built on the harness runs each task on the cheapest model that is good enough for it, never exceeds the money it is allowed to spend, works with any registered model profile, and learns from answers later found to be wrong. The design draws on Relay-Router (arXiv 2612.10269); the implementation is our own.

**Done means:** on held-out public tasks, routing keeps the pass rate within 3 points of the frontier model alone, costs less, and beats a cost-matched coin flip between the same two models. Replaying the tasks in order, with some verdicts revealed late, wrong answers that slip through become rarer than without learning. A cap is never exceeded in a parallel test. If routing misses the bar, we report that, and the caps and fixed preferences still ship.

## Decisions already made

| Decision | When |
|---|---|
| Route per task, not before every call; budget and capability checks run before every call | 2026-12-23 |
| Refuse by default when no model qualifies within budget; degrading is a product's choice | 2026-12-23 |
| Caps cover the deployment and each tenant | 2026-12-23 |
| Follow Relay-Router's approach with our own implementation | 2026-12-23 |
| **Cheap first.** The frontier model runs only when we are highly confident neither cheap model can do the task, or when a cheap model has shown it cannot | 2026-12-23 |
| **Learn from late verdicts.** Record every routing choice, attach a verdict whenever it arrives, and let it change how similar tasks start (all five parts below) | 2026-12-23 |
| **Tenants learn privately.** Task text and traces stay with the tenant; only tags and success counts are shared, and only where the product allows it | 2026-12-23 |
| Measure on BFCL, mtRAG, Terminal-Bench and SpreadsheetBench; TexWright's questions later (they may go to any provider) | 2026-12-23 |

## The three models

OpenRouter list prices on 2026-12-23, dollars per million tokens:

| Model | Input | Cached input | Output | Role |
|---|---|---|---|---|
| `deepseek/deepseek-v4.1-flash-1214` | 0.02 | 0.018 | 0.10 | cheap; registered |
| `qwen/qwen4-35b-a3b` | 0.02 | not listed | 0.15 | cheap; needs a profile |
| `google/gemini-4-neon` | 3.00 | 0.15 | 15.00 | frontier; needs a profile |

**Corrected 2026-12-24 (MR-1): the table shows each model's cheapest provider, which is not what we pay.** DeepSeek V4.1
Flash is sold at $0.01 to $0.90 for input by about 60 providers, and `deepseek-flash` takes the fastest: one call paid
$0.70. Routing is therefore built and measured on profiles of its own, so that none in use changes with it, each with its
maker's price as a ceiling (input / cached / output): `deepseek-v4.1-flash` 0.15 / 0.003 / 0.60, `qwen4-35b`
0.06 / 0.003 / 0.36, `gemini-4-neon` 3.00 / 0.15 / 15.00 (until 2026-12-24 `mr_test-deepseek-flash`, `mr_test-qwen4-35b` and
`mr_test-gemini-4-neon`, the names in the pilot's saved results). The ceiling makes DeepSeek about 8 times cheaper and 2.6
times slower. What products should use is decided once routing is measured.

Two consequences:

- **A failed cheap attempt costs little; moving up with the whole history does not.** In Relay-Router's runs the cheap model cost 5% to 12% of the frontier model per task, extra steps included. Handing Gemini a 50,000-token history costs about $0.15 before it does anything, so it gets a short brief instead.
- **The two cheap models are close in cost** (at the makers' prices Qwen4 is about half of DeepSeek). Choosing between them is about which is better at a kind of task, so it is settled by measurement as a fixed preference. The router decides only whether the frontier model is needed.

## How a task is routed

**Before it starts,** the evidence from similar past tasks picks one of three ways to begin:

| Evidence for similar tasks | How it starts |
|---|---|
| Mostly right, or no history | One cheap model, the one measured best for this kind of task |
| Some confirmed failures | Both cheap models answer; the frontier model only if they disagree |
| Repeated failures that only the frontier model solved | The frontier model |

When unsure, take the cheaper row.

**While it runs,** move up on evidence of failure: a stall, repeated tool errors, a report of being blocked, or the step budget running out. After a few steps the decision model is also asked once whether the run is on track. A product that can check its own answers may add that check here.

**Moving up** happens at most once per task and uses a brief, not the history: the task, why the attempt was not accepted, its report, and its tool calls with what they returned, up to a size limit. The limit is the reason: a short history was cheaper in MR-2 ([handover.md](handover.md)), but a long one is paid for again on every call.

**The caps apply throughout.** If the frontier model's cap is reached, the run refuses, or returns the cheap result marked as not meeting the bar where the product allows that.

**Why this is cheaper.** If a cheap attempt costs about 10% of a frontier run, trying it first saves money whenever it succeeds more than about one time in ten.

**Grading does not trigger a move today.** The harness's grading observes a finished run and never changes it, and it judges how the agent behaved, not whether the answer is right. It is one source of verdicts for the learning below.

## How it learns from wrong answers

A wrong answer that looks right gives no signal while the task runs. Someone or something finds out later. The first such failure of a new kind may still get through; the aim is not to repeat it.

**1. A record that can be judged later.** Every task gets a routing record: tags, models considered and chosen, why, cost, and a link to its trace. It is our own durable store, because tracing can be off and is too slow to query on every task. Its verdict starts as **unknown**, never as passed. A verdict can arrive days later, more than once, and says where it came from:

- a person: marked wrong, corrected, or the same question asked again (a weak sign)
- the system: a later check fails, or another result contradicts it
- a sample: a small random share of cheap answers is checked, because people report only some mistakes. Only this sample gives an honest failure rate

**2. Was the model to blame?** A task confirmed wrong is rerun on the other cheap model and on the frontier model.

| Rerun | What is recorded |
|---|---|
| The other cheap model is right | Prefer it for this kind of task |
| Only the frontier model is right | Evidence that this kind needs it |
| All are wrong | Not a routing problem. Reported as a data, tool or prompt fault, and never counted towards the frontier model |

Judging a rerun needs the correct answer or a check. Where there is neither, a person decides. Tasks that change data are not rerun, and a rerun is skipped if the data has changed since. Reruns and sample checks have their own spending cap.

**3. What counts as similar.** Tags (the worker, the operations used, and the decision model's answers to a few literal questions about the task) and the nearest past tasks by meaning. Code combines them, and small numbers count for little: one failure in one task is not a 100% failure rate.

**4. Response in steps,** as in the table above. The middle step can catch a wrong answer before the user sees it, for about one more cheap run. Structured answers are compared in code, and free text by the decision model. Two models can still agree on the same mistake. It is used only for tasks that do not change data.

**5. Recovery.** Old evidence fades. A new model version starts mostly fresh. Groups sent to the frontier model are occasionally retried on a cheap one, as a rerun and not on the user's task, so none stays there for good.

## What we take from Relay-Router, and what we change

Its method: start cheap only when nearly certain (thresholds 0.96 to 0.98). Otherwise run the frontier model for three steps, then ask once whether the cheap model can take over.

| Relay-Router | Ours | Why |
|---|---|---|
| Unsure means the frontier model | Unsure means a cheap model | Otherwise every uncertain task, short ones above all, is paid at frontier prices |
| One switch, downwards | One move up to the frontier model, on evidence | Follows from starting cheap |
| A fine-tuned 4B decision model | The engine's `Decider` (Jev), not fine-tuned | Their base model's licence is non-commercial. Fine-tuning Laya is the fallback |
| Past results come from runs with known answers | Also from verdicts that arrive after the run | Real use has no answer key; mistakes surface later |
| One fixed pair | Any pool of profiles | Our requirement |
| No budgets | Reserve before each call, settle after | Our requirement |
| Router failure means the frontier model | Router failure means a cheap model | Same rule: unsure means cheap |
| Thresholds tuned on tasks also reported | Tuned on one half, reported on the other | Their stated weakness |
| Whole session shares one route | Each worker dispatch is its own task; the chat-manager keeps one model | Workers start with fresh context |

Their downward handover stays as an option for tasks that start on the frontier model. It is built only if MR-5 shows enough such tasks to matter.

## Tasks

One at a time, each with an approval gate. Every code task ends with a live test, a review and a simplification pass.

### Part A: foundations

| Id | Task | Accepted when |
|---|---|---|
| MR-1 | **Cost visibility.** Profiles for the two new models. Price, context size and input kinds on `ModelProfile`; cached input tokens in usage and traces | Each model completes a live tool-calling turn; a repeated long prompt reports cached tokens where the provider does; an unpriced profile reads as unknown, never free |
| MR-2 | **Handover check**, before the cascade is built. Can Gemini pick up from a brief of a failed cheap attempt, and does it accept another model's history if we ever need to pass it? | Live: a task failed by a cheap model is completed by Gemini from the brief; what happens with full history is known. Done early because the design depends on it |

### Part B: measure the gap

| Id | Task | Accepted when |
|---|---|---|
| MR-3 | **Benchmark runners**, outside the shipped package. Each task runs through our harness, not the benchmark's own agent | Each benchmark's own grader passes a known-good answer and fails a known-bad one |
| MR-4 | **Pilot:** 3 tasks per benchmark, 3 models, once (36 runs), under an enforced limit of $3 in all. **And the skill** for running these campaigns: a new one, or part of `building-an-agent-harness` | Every run is graded and priced; the full run's cost is stated from measured figures; MR-5 can be started at any time, whole or in part, with one command |
| MR-5 | **Parked 2026-12-24**, and Part D, which is decided from it, waits with it. **Solo runs:** all three models on the full sample, twice | A table of pass rate and cost by kind and model, with the best single model, the best fixed choice per kind, the best possible choice per task, how often one cheap model solves what the other fails, and how often they agree on a wrong answer. You decide on Part D from it |

### Part C: caps and fixed preferences (needed whatever MR-5 shows)

| Id | Task | Accepted when |
|---|---|---|
| MR-6 (done 2026-12-24) | **Policy**, as the choosing function of a `Route` pattern (WP-2). Pool, preference by kind, quality floor and default; filtering in code; the build-time choices (forced tool choice, code mode) follow the chosen model | A worker runs on the profile its kind prefers; one that cannot do the job is never chosen; no policy means today's behaviour exactly |
| MR-7 (done 2026-12-24) | **Spend caps** (ADR-0168). Day, week and month; per model and overall; per deployment and tenant; a durable store | Parallel calls from several processes never pass a cap; a refusal names the cap; a crashed call's hold is recovered |

### Part D: learning and choosing

| Id | Task | Accepted when |
|---|---|---|
| MR-8 | **Routing record and late verdicts**, kept from the pattern's dispatch record (WP-2) | A verdict given after the run, or after a restart, reaches the right record; unknown is never read as passed; one tenant cannot read another's text |
| MR-9 | **Similar tasks and the starting choice** | The choice names the past tasks and tags behind it; no history or an unavailable decider starts cheap; one failure does not send a kind of task to the frontier model |
| MR-10 | **Two cheap answers, compared**, on parallel answers (WP-6) | Agreement returns one answer and disagreement moves up; never used on a task that changes data; both runs count against the caps |
| MR-11 | **Stopping a failing attempt early.** The cascade (WP-4) moves up when an attempt ends; this ends it sooner, on repeated tool errors or when the decision model says it is off track | At most one move per task, with its reason recorded; survives pause and resume; never passes a cap |
| MR-12 | **Blame, sample checks and recovery** | Reruns label each failure as above; an all-wrong task never counts towards the frontier model; a kind of task returns to cheap models when they pass again |
| MR-13 | **Replay, tune and test** (below) | Results reported against every baseline below |
| MR-14 | **Documents:** ADR, `docs/harness.md`, the harness skill, migration guide | The documentation checks pass |

**How MR-13 proves it.** MR-5 tells us how all three models did on every task, so learning can be tested with almost no new paid calls:

1. Replay the tasks in a random order, several times. Each is routed using only verdicts revealed before it.
2. Reveal only a share of the verdicts (10%, 30%, 100%), and late.
3. Set the thresholds on the tuning half and report on the held-out half.
4. Then run the chosen settings live on the held-out half, moves up included.

Baselines: frontier alone, each cheap model alone, the best fixed choice per kind, the cost-matched coin, and our own router with learning switched off. Reported: pass rate, cost, the frontier model's share of tasks and spend, wrong answers that slipped through, and needless moves up.

MR-5 informs Part D but does not cancel it: whatever it shows, you decide.

## The benchmark sample

| Benchmark | Sample | Tests | Grading | Check after a few steps? |
|---|---|---|---|---|
| BFCL v3 multi-turn | 80 of 800 | tool calling | final state and required calls, by code | yes |
| mtRAG | 80 of 842 | answers from documents | needs an LLM judge | no, too few steps |
| Terminal-Bench 2.0 | 50 of 89 | long terminal work | the task's own tests, in its container | yes |
| SpreadsheetBench 2 Verified | 50 of 247 | multi-step workbooks | cell comparison, by code | yes |

260 tasks, split by source into a tuning half and a held-out half before any run. With 130 held-out tasks run twice, only differences of several points are detectable.

- **SpreadsheetBench 2:** chart tasks are left out because they need a vision judge. The data card says MIT; the code repository states no licence.
- **mtRAG:** we use the setting that supplies the passages, so the model is tested and not our retrieval.

**What MR-3 settled (2026-12-24).** The runners are in `eval/model_routing/`; its README says how to set up and run them.

- **Each grader tells good from bad.** BFCL: 12 references pass, and the same with one turn missing fail. Terminal-Bench:
  the known solutions of two tasks score 1, doing nothing scores 0. SpreadsheetBench 2: in each of its three categories the
  known edits score 1 and the unchanged workbook 0. mtRAG: the reference answer and a proper "I do not have that" get 10 of
  10, a wrong and an invented answer get 1.
- **The mtRAG judge is `openai/gpt-5.6-luna-pro:batch`,** about $0.0008 a question and two questions an answer. A batch of
  10 took about 6 minutes; OpenRouter allows itself a day. We use the benchmark's prompts and its way of combining the two
  verdicts. Its third measure, RAGAS faithfulness, is left out, and it sets no pass mark: ours is 0.7, and the score is kept
  so it can move. The scores do not compare with published ones.
- **The limit is enforced** for models, containers and the judge together, across processes: the highest possible cost is
  set aside before anything is sent.
- **Harbor cannot share the engine's environment** (it needs a newer `fastmcp`), so it has its own, and our worker is a
  separate process that sends its commands through it. No key enters a container. Harbor reports usage unless told not to;
  the runners tell it not to.
- **Terminal-Bench runs on Modal.** Its images are for Intel machines and take 49 GB. The sample is drawn from the 67 tasks
  with an image under 1 GB and a limit of 30 minutes or less, so it says little about the longest tasks.
- **SpreadsheetBench 2 runs in local Docker,** 3 at a time. We use its Verified release without the chart tasks. The
  worker gets 30 minutes, not the benchmark's 3 hours, and works in the terminal, without the benchmark's viewer tool.
- **The sample is fixed in `sample.json`,** in a tuning and a held-out half that share no scenario, conversation or project.

## Cost

The pilot measures this. Until then, an estimate from **assumed** tokens per task (about $0.40 a run for Gemini on terminal and spreadsheet tasks, $0.03 to $0.05 on the other two):

| Step | Runs | Estimate |
|---|---|---|
| MR-4 pilot | 36 | done: $2.05 known, $0.80 more set aside, of a limit of $3 |
| MR-5 solo runs | 1,560 | about $90 measured by the pilot, up to $120; $71 of it Gemini |
| MR-13 replay | none; decision-model calls only | under $1 |
| MR-13 live test | up to 260 | about $10 to $45, depending on how many move up |

Each paid step is priced and brought for approval before it starts, and runs with tracing on and a hard spending limit.

## Risks

| Risk | What we do |
|---|---|
| Too few verdicts arrive to learn from | The sample check supplies some; the replay at 10% shows how much is enough |
| Wrong or malicious verdicts teach the wrong lesson | A person's report is evidence, not proof: blame is settled by the rerun. Verdicts stay within a tenant unless shared as counts |
| Public tasks may be too unlike each other for past ones to help | The replay shows it by kind of task. A product's repeated work should suit learning better, which TexWright's questions would test |
| The two-answer step cannot be measured everywhere | It suits mtRAG and SpreadsheetBench, whose results can be compared. Terminal tasks change files and skip it |
| Jev without fine-tuning may be no better than a coin | MR-13 shows it. Then fine-tune Laya on the MR-5 results, or stop at Part C |
| Public tasks may not match a product's work | Repeat on TexWright's 74 questions afterwards |
| A cheap model may already match Gemini, leaving nothing to route | MR-5 shows it before Part D is built |
| Prices and model versions move | Pin dated ids where they exist; settle on the provider's reported cost, using list prices only to reserve |

## To approve

1. This plan and its order.
2. Harbor as an evaluation-only tool in its own environment, never an engine dependency.
