---
name: running-model-routing-benchmarks
description: How to measure models as workers of our agent harness on four public benchmarks (BFCL, mtRAG, Terminal-Bench, SpreadsheetBench 2) with `eval/model_routing`, under a spending limit that holds, whole or in part. Use it before running or widening a routing campaign (the pilot, MR-5 and later), before adding a model or a benchmark to it, when reading its results, or when a run fails, breaks or passes for a reason you did not expect. For this repository only.
---

# Running model routing benchmarks

`eval/model_routing` gives the same tasks to one of our harness's workers on several models and has each benchmark's own
grader mark the result. Setting up is in `eval/model_routing/README.md`; why it exists is in
`docs/specs/model-routing/plan.md`; what the pilot measured is in `docs/specs/model-routing/pilot.md`.

## Before spending

1. **Ask first.** State how many runs, on which models, the expected cost from the last measured campaign, and the limit.
   More than about 50 paid calls needs the user's yes, and any campaign makes more than that.
2. **Check the services:** local Langfuse answers on port 3000, Docker is up for `sheets`, `.env` holds the keys.
3. **See what would run:** `uv run python -m eval.model_routing.run plan <name> --take 3`.

## Running

```bash
uv run python -m eval.model_routing.run run <name> --take 1 --limit-usd <all> --run-limit-usd <one run>
```

- **Start with `--take 1`** on every benchmark and model, read the results as below, then widen the same campaign. `run`
  does only what is missing, so `--take`, `--bench`, `--model`, `--half` and `--repeats` add to it. The pilot's saved
  results have the profiles' old names (`mr_test-...`), so running it again would pay for them again: start a new campaign.
- **Cheap models first, then the expensive one, a benchmark or two at a time.** Every call sets its highest possible cost
  aside while it runs (24,000 output tokens: $0.36 on Gemini, about a cent on the cheap ones). Many expensive calls at once
  can reach the limit while little is spent. If that happens, run the same command again with fewer at once.
- **A call that times out keeps its money set aside,** because the provider may bill it. The harness gives up on one call
  after 60 seconds, or its profile's `agent_call_timeout_s` (180 for `deepseek-v4.1-flash`, since the pilot had $0.80
  set aside this way). Allow for it in the limit.
- **The limit is the campaign's for good.** It cannot be raised: a new limit is a new campaign, and the user's decision.
- **`--run-limit-usd` cuts a run short, it does not price it.** A run it ended says `stopped: it had spent ...`. Report
  those apart: the model did not fail, and its real cost is higher than the figure.
- **Keep the held-out half unseen** until a router is finished. Everything before that uses `--half tuning`, the default.
- Run it in the background with its output in a file, and watch that file: each finished run prints a line.

Then judge mtRAG (one batch, minutes to a day; safe to stop and repeat) and report:

```bash
uv run python -m eval.model_routing.run grade <name>
uv run python -m eval.model_routing.run report <name>
```

## Reading the results: check before believing

**Read one passing and one failing run of each benchmark before widening.** The pilot found these faults of ours only that
way, and each would have spoiled a full campaign:

| What showed | What it was |
|---|---|
| a run marked passed whose worker said it was `blocked` | the grader compared two sides that had both failed. A pass is evidence only if a wrong answer fails *in the same process, with the same ids* |
| a run `stopped without a report` with money and steps left | replies cut at an output limit of 8,000 tokens, in the middle of a thought |
| a run stopped by its own limit after one cheap call | a call that timed out was counted at its highest cost. A run's limit now counts known costs only |
| two 19-minute runs lost at once | one dropped connection. A call is now made again after a passing trouble |

| Outcome | Means |
|---|---|
| `done`, `blocked` | the worker reported; only the grader says whether it was right. `blocked` can be the right answer |
| `stopped without a report` | out of steps, or stopped for repeating a call. With "cut at the output limit", the setting is to blame: redo it |
| `stopped: ...` | the run's money or the task's time ran out |
| `error: ...` | broken: never a failure of the model, and run again next time |

- Each run is one Langfuse session, named by the run's id (`run` in `rows.jsonl`), one trace for each turn.
- A terminal or spreadsheet run's commands and their output are in
  `jobs/<run>/<task>/agent/worker.log`, and the grader's words in `verifier/` beside it.
- To redo runs a fault of ours spoiled, append their rows again with `passed` and `score` empty and an `outcome` starting
  `error: ` and the reason, as `Campaign.keep` does. Never edit or delete lines.

## Changing it

- **A new model:** give it a profile with a price ceiling (a model without a price is refused, since its cost has no
  bound), add it to `MODELS` in `run.py`, and start with `--take 1`.
- **A new benchmark:** a module with `source(task)` and `async run(row, ledger, ...) -> Row`, its tasks in `sample.py` in two
  halves that share no source, and a test in which its own grader passes a known-good answer and fails a known-bad one.
  Then make a model fail a task live, and see it fail.
- **Never let a call out without the ledger.** Models go through `Worker`, which adds the guard; anything else that costs
  money calls `Ledger.hold` first and `settle` after.
- Changing `sample.json`, the output limit, the step limits or a prompt makes earlier campaigns incomparable: say so, and
  start a new one.
