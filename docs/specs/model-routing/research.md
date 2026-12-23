# Route each task, not each call, and let code hold the budget

Model routing is worth building into the engine, in a specific form. Deterministic code should decide which models are *allowed* (capability, context size, health, spend caps). A decision model should judge only *what the task needs*. The choice should then stay fixed for that task.

No library we found combines these pieces. The engine already has most of them.

**Do first:** spend caps, and an offline test of whether routing beats one well-chosen model per worker on our own gold sets. The published evidence says it often does not.

RAG_Wright engine research, 23 December 2026

| Candidate | Can do it? | In budget? | Good enough? | Est. cost |
| --- | --- | --- | --- | --- |
| Frontier A | yes | $9.96 of $10 | not reached | $0.090 |
| Mid B | yes | yes | yes | $0.021 |
| Mid C | yes | yes | yes | $0.034 |
| Small D | yes | yes | below floor | $0.004 |
| Self-hosted E | context too small | not reached | not reached | GPU time |

One worker dispatch, with invented models and figures. The cheapest candidate that passes every gate wins. Only the "good enough" column involves a decision model.

## Our own traces argue against asking before every call

- **98%** of traced spend is agent turns ($28.71 of $29.32)
- **17 : 1** input to output tokens on agent turns
- **5%** what a decision call costs relative to an average agent turn
- **0.68 s** median decision call, against 1.90 s for an agent turn

These figures cover 22 November to 23 December in the local Langfuse project, about 15,900 calls. It holds development, evaluation and probably product runs, so read it as our workload's shape, not as production traffic.

- **The money is in the harness.** Routing should start there, not in the retrieval pipeline.
- **A decision before every turn is not free.** It would add about a third to median turn time. Against our cheapest agent model (about $0.0006 a turn), it would add about 20% to cost.
- **Input dominates, so prompt caching matters most.** Providers cache a prompt per model, so each switch in mid-task makes the new model read the whole history again at full price.
- **We cannot see cache hits today.** The engine does not record cached input tokens anywhere. Fix that before judging any routing policy.

## Published routers often lose to a simple baseline

One October 2026 audit compared commercial routers with a coin flip between two well-chosen models at the same total cost. Accuracy difference, in percentage points:

| Router | Difference |
| --- | --- |
| Orca | -10.5 |
| Not Diamond (cost) | -8.8 |
| Azure (balanced) | -8.4 |
| OpenRouter Auto (med) | -5.5 |
| Nadir (2-tier) | -1.4 |
| vLLM Semantic Router | -1.0 |

**What "random" means here.** It is not a blind pick among all models. The authors first chose the two best-value models of 26, then weighted the coin so its average cost equals the router's. The budget is met by construction, and the skill is in choosing the pair. Their cheap model was 96% cheaper and only 1.6 points less accurate than the expensive one, which leaves a router little to gain. A random pick across an arbitrary pool of cheap and expensive models would do badly, and a coin cannot enforce a hard cap or check capabilities.

Selected settings, single-turn questions. vLLM Semantic Router is within noise of zero. The authors also propose a router of their own, which scored -0.2. [Wang et al.](https://arxiv.org/html/2610.02762v1)

- **A good single model is hard to beat.** [LLMRouterBench](https://arxiv.org/pdf/2601.07206) (400,000 results, 33 models) found the best routers gain up to 4% accuracy, or save up to 31.7% at equal accuracy. Several others, OpenRouter's included, did not beat the best single model.
- **A small, chosen pool is enough.** The same study found quickly diminishing returns from adding models. The audit found two models came within 1 point of any larger pool.
- **Difficulty prediction travels badly.** In the audit, the score for how well difficulty was predicted fell from 0.59 on familiar data to between 0.12 and 0.23 on new data.
- **Passing one test is weak evidence.** In [another study](https://arxiv.org/pdf/2611.20417), the cheapest router that passed its audit broke its quality promise on new data in 32% of deployments. Requiring a safety margin cut that to under 1%, at a higher serving cost.

### Inside agents, when you switch matters as much as what you pick

[Whose Turn Is It?](https://arxiv.org/html/2610.19292v1) priced the lost cache. At its August prices, moving up to the expensive model in mid-conversation cost about $4.90 per million tokens of context, against $0.50 for moving down. On its spreadsheet tasks, routing did not save money: the cheap model alone matched or beat the router in two of three pairs.

[Relay-Router](https://arxiv.org/html/2612.10269v1) shows the version that works. It makes at most one switch, early, from strong to weak. It reports 13% to 62% lower cost (about 42% on average), with overall pass rates between 2.1 points lower and 0.6 higher. Against the same kind of cost-matched coin flip it won in all nine settings, by 3.0 points on average. Two routers trained on the benchmark's own training split also won on average (+2.4 and +2.3), while RouteLLM, trained on generic preference data, almost never did. Two cautions: the authors tuned their thresholds on the same 56 complex tasks they report, and we have not reproduced it.

### What this means for building it

The evidence is against one part only: a generic component that guesses the best model from the prompt. It is not against budgets, capability checks, fallback or fixed preferences per kind of task, which make no accuracy claim. For agents, choosing per task can pay when it rests on measured results for the specific models. So the first group is worth building now, and the decision step has to earn its place on our own tasks.

[Autobench](https://autobench.org/reports/do-llm-routers-pay-for-themselves.pdf) shows both sides. None of 17 router configurations beat always using one cheap model on both quality and cost (85.3% best-answer rate at $0.0043 a question). Yet perfect hindsight would reach 100% at $0.0018. The gain exists; the routers tested did not capture it.

## LangChain has the hook and a basic router, but no budget

LangChain's [ModelRouterMiddleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in) is close to the original idea: a decision model picks from named models using a written description of what each suits. DeepAgents accepts the same middleware. The gaps are in what surrounds that choice.

| Option | What it gives | What is missing for us | Verdict |
| --- | --- | --- | --- |
| **LangChain ModelRouterMiddleware** | One choice per agent run, held for the run. Any decision model, Jev included. | Reads only the latest human message. No cost, budget or capability checks. A decision-model failure ends the run. Beta; needs langchain 1.5 and core 1.8 (we have 1.4.2 and 1.6.3). | Copy the pattern, not the class |
| **LangChain `wrap_model_call`** | Swaps the model for one call. Works on our installed version; the harness already uses this hook. | It is only a hook. | **Build on this** |
| **LangSmith LLM Gateway** | Hourly to monthly spend caps, fallbacks, load balancing. | Caps by provider, not by model. Beta. All traffic goes through LangSmith. Counts cost after the call, so it can overshoot. | No |
| **[LiteLLM](https://docs.litellm.ai/docs/proxy/provider_budget_routing)** | The closest match: budgets per model and provider over a period, plus a complexity router that can use Jev. | Its docs do not say the router considers remaining budget. Shared spend needs Redis. It would replace our model seam. Its PyPI releases were [compromised in March 2026](https://blog.pypi.org/posts/2026-04-02-incident-report-litellm-telnyx-supply-chain-attack/). | Borrow ideas |
| **[vLLM Semantic Router](https://github.com/vllm-project/semantic-router)** | Active, Apache-2.0, routes on many signals. | A separate server. No spend caps found in its docs. | Watch |
| **[OpenRouter Auto](https://openrouter.ai/docs/guides/routing/routers/auto-router)** | A decision model rates eleven aspects of a request; a policy then weighs price, cache and benchmarks. | Hosted. Its docs do not cover self-hosted models. Weak in both audits above. | Copy the two-step idea |
| **[RouteLLM](https://github.com/lm-sys/RouteLLM), [LLMRouter](https://github.com/ulab-uiuc/LLMRouter)** | Open-source trained routers. | Need labelled results from every model. No budgets. RouteLLM handles only two models. | Research use |

## Ask what the task needs, then let code choose the model

We suggest one change to the original idea. Do not ask the decision model "which model is best?" It cannot know our prices, remaining budget or measured results. Ask literal questions about the task, and match the answers to each profile in code. A new model then needs a profile and a measurement, not a rewritten prompt.

- **1. Filter, in code.** Remove profiles that cannot do the job: images, context size, forced tool choice, code modes, data rules, recent failures, no budget left. Runs before every call and costs nothing.
- **2. Use what is already known.** A worker, a model role or a grader already tells us the kind of task. If the product declared a preference for it, use that and skip the decision model.
- **3. Ask, only when unclear.** One decision-model call per task: does it need several reasoning steps, code, strict rule-following, a long synthesis? If the model is unavailable or unsure, use the declared default. A routing failure never fails the run.
- **4. Pick the cheapest that qualifies.** Among profiles measured at or above the quality floor for that kind of task, take the lowest expected cost, with latency as a limit or a tie-breaker.
- **5. Hold it.** Keep that model until the task ends. Change only when the model fails, its budget runs out, or the harness detects a stall.

### Where a choice is made

The harness has natural boundaries where context starts fresh: each worker dispatch, each orchestrator run and each grading. Switching there loses little or no cache. The chat-manager holds the conversation, so it should normally keep one model.

### What the engine already has

- Profiles that hide each model's provider, flags and abilities.
- A decision-model client with caching, fallback and an "unavailable" answer.
- Per-call cost, tokens and latency by model.
- A credit ledger with `hold`, `settle` and `release`, the pattern spend caps need.
- Tier grading, run outcomes and stall detection, as evidence of success.
- `worker_spec(model_id=)`, so static routing per worker works today.

### What is missing

- Prices, context size, image support and measured quality on a profile.
- A named pool of profiles with preferences and floors.
- A durable spend record over days, weeks and months. `RunBudget` counts calls within one question, not dollars.
- Cached-token counts.
- Some choices are fixed when an agent is built, such as forced tool choice and code mode. They must follow the model actually chosen.
- A check that one provider accepts history containing another provider's reasoning blocks.

### How a product might declare it

```python
# proposed; none of these names exist yet
ModelPolicy(
    pool=("small-profile", "mid-profile", "frontier-profile"),   # any registered profiles
    prefer={"code": "mid-profile", "judge_simple": "small-profile"},
    floor={"judge_complex": 0.90},                # measured quality, by kind of task
    caps=(SpendCap(usd=10, per="month", model="frontier-profile"),
          SpendCap(usd=5,  per="day"),
          SpendCap(usd=60, per="month")),
    default="mid-profile",
)
```

The engine would supply generic task kinds and a product could add its own. Profiles and policy name no vendor.

## A cap must reserve money before the call

In the example of $9 spent from a $10 cap, a gateway that counts cost afterwards still lets the next call through, and several parallel calls with it. Our workers run in parallel, so this would happen.

1. **Estimate.** Input tokens are known, and the output limit bounds the rest. Price both from the profile.
2. **Hold** that amount against every cap that applies, in one step.
3. **Call**, then **settle** at the provider's reported cost and free the remainder.
4. **If the hold is refused**, that profile is out, and the next one that qualifies is used.

### Rules to agree up front

- **Nothing qualifies within budget.** By default, refuse clearly instead of quietly dropping below the quality floor. A product may choose to degrade.
- **Running low.** Keep a reserve for the tasks that need the expensive model, or early easy work will use it up. A [published pacing formula](https://arxiv.org/html/2604.00136) can come later.
- **Self-hosted models** report no cost per call. Give them an hourly rate or cap them by time.
- **A second safety net.** OpenRouter keys can carry their own spending limit. A separate key for an expensive model, set through its profile, would cap it even if our code is wrong.

## Our traces record what happened, not what would have happened

Good logging does not fully solve the success-record question. A trace shows how the chosen model did. It cannot show whether a cheaper one would also have passed. Success also belongs to a task, not a call: a turn can return cleanly and still be useless.

### Record for every choice

Kind of task, candidates and why each was removed, the decision model's answers, the chosen profile and the dated release that served it, estimated and actual cost, cached tokens and latency. Then the outcome: the tier's grade, run outcome, retries and stalls.

### Learn from replays

Run the same gold tasks on each candidate, several times, and store quality by kind of task. That table sets the floors. Learning from live traffic is a later option. It needs volume, and it means trying weaker models on real users' work.

## Build the caps first and earn the router

- **1. See the costs.** Record cached tokens. Add price, context size and image support to profiles. Useful even if we stop here.
- **2. Measure the gap.** Replay agent gold tasks on three or four candidate profiles. Compare the best single model, the best fixed model per worker, and a perfect per-task choice. This is a paid run, so we would bring you a count and cost first.
- **3. Caps and fixed preferences.** The spend record, holds, caps per model and overall, filtering, fallback and the choice log. No decision model yet.
- **4. The decision step.** Only if step 2 shows a perfect per-task choice clearly beats a fixed model per worker. Run it in shadow first: log its choice without acting on it.
- **5. The rest of the engine.** Extend caps and preferences to the model roles used by ingestion and retrieval. Consider pacing or live learning if volume justifies it.

**When to stop:** if a fixed model per worker comes within noise of the perfect choice, finish at step 3. We would still have the budget control and flexibility, without a component that adds cost, delay and errors.

## Which benchmarks the papers use

| Paper | Tasks | Agent tasks? |
| --- | --- | --- |
| Router audit (2610.02762) | 800 evaluation items from 17 benchmarks: coding, maths, knowledge, QA, instruction following, office, tool use, Humanity's Last Exam | Mostly single-turn |
| Relay-Router (2612.10269) | 466: QMSum summaries (145), mtRAG retrieval QA (165), BFCL function calling (100), terminal tasks from SETA, Terminal-Bench 2.0, Terminal-Bench Pro and OpenThoughts-TBLite (56) | Yes |
| Whose Turn Is It? (2610.19292) | SheetCopilot (112) and SpreadsheetBench 2 (221), as multi-turn conversations | Yes |
| WISERouter (2607.23765) | RouterBench (36,497), SWE-Bench Verified (500) | Partly |
| Pathwise-Budgeted (2611.05835) | RouterBench, LiveCodeBench (844 test), others | No |
| ParetoBandit (2604.00136) | 1,824 prompts from nine sets, including MMLU, GSM8K, HellaSwag, MBPP, TruthfulQA; LLM-judged | No |
| Autobench | Long open-ended questions, scored by a ten-model jury | No |

### Proposed gold tasks

Our own tasks decide; public ones check that the result is not peculiar to one product.

- **Ours, 98 questions:** TexWright's behaviour set (53) and multi-step set (21, of which 9 held out), and the engine's plate inspection desk (24, public data). All are agent runs with known answers. TexWright's sets stay in its repo, and sending its data to a provider it does not already use needs approval first.
- **Public, a small sample:** BFCL for tool calling, mtRAG for cited answers over documents, SpreadsheetBench 2 for long multi-step work, LiveCodeBench for code. Licences and set-up are not checked yet.
- **Gap:** neither group tests a model as a judge against a rubric. That needs a small set of our own.
- **Precision:** around 100 tasks gives roughly 8 points either way on a pass rate near 80%. It can show a large difference between models, not a 2-point one.

The harness decision sets in `tests/harness/gold/` (140 items) test the deciders, not the workers, so they do not belong in this comparison.

## Decisions

1. **Route per task, not before every call.** Agreed 2026-12-23. Budget and capability checks still run before every call.
2. **Refuse by default when no model qualifies within budget.** Agreed 2026-12-23. Degrading is a product's choice.
3. **Caps cover both the deployment and each tenant.** Agreed 2026-12-23.
4. **Profiles and gold tasks for the step 2 measurement.** Open; proposal above.

## Sources and how far to trust them

Most of the papers are recent preprints, and none tested our models or tasks. We read some long papers in part or through extracted summaries. The router audit's main sections, Relay-Router's results and Whose Turn's method and results were read directly; the budget papers only in part. Tool gaps mean "not found in the pages we read".

- [Dynamic LLM Routers are Often Misguided](https://arxiv.org/html/2610.02762v1), the commercial router audit
- [LLMRouterBench](https://arxiv.org/pdf/2601.07206) and [RouterArena](https://proceedings.iclr.cc/paper_files/paper/2026/file/4987bb24bc53c198785922d1bd9e18cf-Paper-Conference.pdf) (ICLR 2026), benchmarks
- [Dynamic Model Routing and Cascading](https://arxiv.org/abs/2603.04445), a survey
- [When the Cheapest Feasible Router Fails](https://arxiv.org/pdf/2611.20417)
- [Whose Turn Is It?](https://arxiv.org/html/2610.19292v1) and [Relay-Router](https://arxiv.org/html/2612.10269v1), routing inside agents
- Budgeted routing: [PILOT](https://arxiv.org/pdf/2508.21141), [WISERouter](https://arxiv.org/html/2607.23765v1), [ParetoBandit](https://arxiv.org/html/2604.00136), [Pathwise-Budgeted Routing](https://arxiv.org/html/2611.05835v1)
- [Routing Should Pay for Itself](https://arxiv.org/pdf/2609.37402), on the cost of collecting training results
- LangChain: [decision models](https://docs.langchain.com/oss/python/langchain/decision-models), [gateway spend policies](https://docs.langchain.com/langsmith/llm-gateway-spend-policies), [router source](https://github.com/langchain-ai/langchain/blob/master/libs/langchain_v1/langchain/agents/middleware/model_router.py)
