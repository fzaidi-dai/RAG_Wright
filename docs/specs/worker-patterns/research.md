# Worker patterns: what DeepAgents gives us, and where model routing fits

**Status:** research, 2026-12-23. Nothing is built. No model was called: every test used scripted models.

**The question.** Can a worker declare an agentic pattern (route, vote, best of N, merge), with the pattern deciding
how its graph is built? Does DeepAgents already provide this? Is model routing then one kind of worker?

## 1. Answer

1. **Yes, a worker can be a pattern.** DeepAgents accepts any LangGraph graph as a subagent (`CompiledSubAgent`), and the
   orchestrator sees one ordinary worker. We built a vote and a cascade from our own workers this way. Both ran, were
   counted in the run's tally, and could pause for a person and resume.
2. **DeepAgents has no voting, best-of-N or routing component.** Its dynamic subagents page shows them as *examples of
   code the model may write*. In its words, the patterns "emerge from how it writes interpreter code, not from
   configuration". Nothing guarantees that three votes are taken or that a limit is respected.
3. **So there are two mechanisms, for two needs:**
   - **Fixed patterns**, a graph the engine builds: for anything with a rule that must hold, such as cost limits, "cheap
     first", or "2 of 3 must agree". Model routing belongs here.
   - **Dynamic patterns**, code the model writes: for work whose shape is unknown until the model looks at it.
4. **LangChain now ships a model router** (`ModelRouterMiddleware`, beta, `langchain>=1.5.0`; we have 1.4.2). It does the
   simplest part of what we want and none of the budget, escalation or learning. See section 4.

**Recommendation:** add fixed patterns to workers, with model routing as the first. Consider dynamic patterns later.

## 2. What exists

Installed: `deepagents` 0.7.15, `langchain-quickjs` 0.3.2, `langchain` 1.4.2, `langgraph` 1.2.11. The docs describe newer
versions, so each claim was checked in the installed source or by a test.

| Piece | What it does | In our version |
|---|---|---|
| `SubAgent` with its own `model` and `response_format` | One worker, its own model and typed report. The model is fixed when the agent is built | Yes, used today |
| `CompiledSubAgent` | Any graph with a `messages` key as a subagent; its `structured_response` becomes the result | Yes, used for our orchestrator |
| Dynamic subagents, `task()` in code | The model's JavaScript starts subagents in loops and in parallel, at most 32 at once | Yes, **we turned it off** (`subagents=False` in `harness/code.py`) |
| `RubricMiddleware` | A grader checks the finished work and sends it back until it passes or a limit is reached | Yes, not used |
| Forked subagents | A subagent that starts with its parent's conversation. Experimental | Yes, not used |
| Async subagents | Background work on a separate Agent Protocol server | Yes, not relevant here |
| `ModelFallbackMiddleware` | Another model when a call **errors**, not when an answer is wrong | Yes |
| `ModelRouterMiddleware` | A decision model picks one model per run | No, needs `langchain>=1.5.0` |
| LangGraph `Send` and conditional edges | Parallel branches, choices and loops fixed in our code | Yes |

LangGraph's own guide builds routing, parallel voting, orchestrator and workers, and evaluate-and-improve from that last
row. That is the documented way to get a pattern that always runs the same way.

"Semantic routing" exists only as the main model choosing a subagent from its description, or the decision-model router
above. We found no router based on embeddings.

## 3. What the tests showed

| Test | Dynamic (model's code) | Fixed (our graph) |
|---|---|---|
| Vote over three members, each with its own model | Works | Works |
| Our workers' calls and tokens in the run's tally | Not run with our workers | Works: each member counted under its name |
| The parent's own checks see each start | **No.** They see one `eval` call, so our limit on dispatches would not count them | They see one worker start |
| A member stops to ask a person | **Broken.** The pause became an error in the program and the question never reached the person | Works: after the answer only the waiting member continued; the finished ones did not run again |
| Paused inside our real chat-manager and orchestrator | Not run | Works: a cascade's "blocked" report became the person's question, and the run resumed |
| Cheap model accepted | Not run | The strong model was never called |
| Cheap model rejected | Not run | The strong model ran once and its report was returned |
| A slow subagent (3 s) in a program limited to 1 s | Works in our version: waiting did not trip the limit | Not applicable |

Also found:

- **Our budget can be overshot by parallel members.** With one model call left, three parallel members each made one,
  three in total. Each checks the budget before its call and is counted after it. Parallel patterns must reserve first.
- **A definition cannot hold a graph as a worker today.** `build_orchestrator` fails with `KeyError: 'tools'`, because it
  expects every worker to be a plain spec. This is the main gap to fill.
- **Repeated samples are independent.** Three runs of one worker each got the tool's real result, not a "you already
  asked" reminder. This was tested without the product listing the tool as `repeatable`.
- **`RubricMiddleware` works on a typed report.** A rejected report was redone and replaced. Its grader is a separate
  agent, so its calls need adding to our tally.
- **`responseSchema` does not work on a graph subagent**; the graph's own report type is used.

The pause problem in dynamic patterns is narrower than it looks. A worker that returns a `blocked` report returns data,
which a program can read. What breaks is a tool that pauses mid-work, such as a confirmation or a nested agent's question.

## 4. LangChain's model router against what we need

| We need | `ModelRouterMiddleware` |
|---|---|
| Pick a model per task, not per call | Yes: once per run, kept for every call |
| Any registered model | Yes, as named choices with a written description of what each suits |
| Budgets per model, tenant and deployment | No |
| Refuse when nothing qualifies | No |
| Learn from past successes and late verdicts | No: it reads the latest message and the written descriptions |
| Move up when the cheap answer fails | No |
| Survive the decision model being down | No: the error ends the run |

It is a fixed prompt-based guess, the kind of router the evidence in `../model-routing/research.md` is weakest for. We
already have the parts it uses: `Decider` for the decision, `model_id` per worker. **Do not upgrade LangChain for it.**
Its named choices are a good shape to copy.

## 5. The patterns, and which mechanism suits each

"Fixed" means a graph of ours. A member is an ordinary worker with its own model, tools and way of acting.

| Pattern | What it does | Mechanism | Main caution |
|---|---|---|---|
| Route / triage | Picks one member (a model or a specialist) | Fixed | Only as good as the evidence behind the choice |
| Cascade | Cheap first; moves up when a check fails | Fixed | Needs a check that can detect a wrong answer |
| Vote | N answers, the most common wins | Fixed | Needs comparable answers; members can share a mistake |
| Best of N | N answers, a judge or test picks one | Fixed | The judge can be wrong; a test in code is better |
| Generate and check | Redo with feedback until it passes | Fixed, or `RubricMiddleware` | Limit the rounds |
| Split and merge, known parts | Same work on each part, then combine | Fixed | Decide what a failed part means |
| Split and merge, unknown parts | The model finds the parts first | Dynamic | No pause; needs its own limit on starts |
| Verify each finding | Independent check of every finding | Fixed when the findings are typed | Cost grows with the findings |
| Search until nothing new | Repeats rounds until one adds nothing | Dynamic, or fixed with a round limit | Can run away |
| Tournament, debate | Rounds of judging or argument | Possible either way | Expensive; no need for it yet |

**Two rules for every pattern with more than one attempt:**

- **Attempts must not repeat side effects.** Three voters must not send three emails. Members get read-only tools, and any
  write happens once, after the merge.
- **The cost multiplies.** Three attempts cost about three times one, so the whole pattern is budgeted before it starts.

## 6. Proposed shape

A worker has two independent settings:

- **How it acts**: `react`, `ptc`, `codeact`, `rlm`. This exists (`CodeActing`).
- **How attempts are arranged**: `single` by default, or `route`, `cascade`, `vote`, `best_of` and so on. This is new.

They combine: a cascade can have a `codeact` cheap member. `rlm` stays a way of acting.

```python
# Illustration only. None of these pattern names exist.
worker_spec("lab_report_reader", ..., report=Findings,
            pattern=Cascade(members=["deepseek-flash", "qwen4-35b"], strong="gemini-4-neon", accept=check))
```

- **The orchestrator is unchanged.** It still sees one worker, one description and one report type.
- **Members are built by `build_worker`**, so each keeps our budget, call record, error policy and tracing hooks.
- **The engine owns** the graph, the budget reservation, the record of what was tried, and pause and resume.
- **The product supplies** the members, the check or merge rule for its report, and which patterns it uses.
- **Few building blocks:** choose, run in parallel, check, combine, move up. Each named pattern is a small arrangement of
  them. Products get the named patterns, not a graph language.

## 7. Model routing as a worker pattern

It fits, as **route plus cascade** with the same worker on several models:

1. **Choose** using filters, budgets and past results: one cheap model, both cheap models, or the frontier model.
2. **Run** the choice. With both cheap models, compare their reports.
3. **Check** the report.
4. **Move up** with a short brief if the check fails and the budget allows; otherwise refuse.
5. **Record** the choice, cost and outcome, so a later verdict can correct it.

**What stays outside the pattern**, because it spans runs: spend limits per tenant and deployment, the record of past
tasks, late verdicts, and the tuning of thresholds. The pattern reads and writes these; it does not own them.

**Effect on `../model-routing/plan.md`:** the measurements (Parts A and B) and the learning loop (Part D) stand. The policy
work in Part C should be built on the pattern support rather than as a special case. That adds one task before it.

A wrong answer that looks right is still not caught by a pattern alone. Comparing two models catches some; the rest needs
the late verdicts in the plan.

## 8. Suggested order

1. Pattern support on workers: a graph as a worker, budget reservation, record, pause and resume, the worker as an entry.
2. Route and cascade, used by model routing.
3. Vote and best of N, sharing the parallel part with "both cheap models compared".
4. Generate and check; decide then between `RubricMiddleware` and our own `Grading`.
5. Dynamic patterns, only if a product has work whose parts cannot be known in advance.

## 9. Not tested

- Real models. Whether any pattern improves answers is a question for the benchmarks.
- Whether members appear correctly nested in Langfuse, and their progress in the run events a product receives.
- Handing one provider's conversation to another. The plan already has a task for this.
- The newest library versions. The tests describe the installed ones only.

## Sources

- LangChain docs, read 2026-12-23: [dynamic subagents](https://docs.langchain.com/oss/python/deepagents/dynamic-subagents),
  [interpreters](https://docs.langchain.com/oss/python/deepagents/interpreters),
  [subagents](https://docs.langchain.com/oss/python/deepagents/subagents),
  [rubric](https://docs.langchain.com/oss/python/deepagents/rubric),
  [workflows and agents](https://docs.langchain.com/oss/python/langgraph/workflows-agents),
  [router](https://docs.langchain.com/oss/python/langchain/multi-agent/router),
  [model router](https://docs.langchain.com/oss/python/langchain/middleware/built-in#model-router).
- Installed source: `deepagents/middleware/subagents.py` and `rubric.py`; `langchain_quickjs/_repl.py`, `_subagent.py`
  and `middleware.py`.
- Ours: `src/rag_wright/harness/workers.py`, `code.py`, `tiers.py`, `budget.py`; ADR-0161.
