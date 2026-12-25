# Model routing benchmarks

Runs tasks from four public benchmarks through one of our harness's workers, on several models, and grades each with the
benchmark's own grader. For evaluation only: nothing here ships in the wheel. Plan: `docs/specs/model-routing/plan.md`.

```bash
uv run python -m eval.model_routing.run plan   pilot --take 3                                   # what would run
uv run python -m eval.model_routing.run run    pilot --take 3 --limit-usd 3 --run-limit-usd 0.25
uv run python -m eval.model_routing.run grade  pilot                                            # mtRAG's answers
uv run python -m eval.model_routing.run report pilot
```

`run` does only what is missing, so a campaign can start small and be widened later (`--bench`, `--model`, `--half`,
`--take`, `--repeats`). Broken runs (a provider error, a container that did not start) are run again and never counted as
failures.

**The limit holds.** Before a model call, a container or a judge's batch, its highest possible cost is set aside in the
campaign's ledger, in one SQLite transaction that every process shares; what does not fit is not sent. The real cost
replaces it afterwards. A cost that never becomes known stays set aside. Because of this a campaign can stop a little
before its limit; `run` again once the others have settled.

| Benchmark | Where it runs | Graded by |
|---|---|---|
| `bfcl`: BFCL v4, multi-turn | this process | its checker replays the calls and compares the services' state |
| `mtrag`: mtRAG with the passages given | this process | a judge model, in one OpenRouter batch, with the benchmark's prompts |
| `terminal`: Terminal-Bench 2.0 | Harbor on Modal | the task's own tests |
| `sheets`: SpreadsheetBench 2 Verified, no chart tasks | Harbor in local Docker | its cell comparison, in a container without a network |

`second_try.py` is a measurement of its own on BFCL's single requests: whether a cheap model whose answer a judge rejected
should try again (`docs/specs/worker-patterns/second-try.md`).

## Setting up

Everything downloaded goes in `data/model_routing/` (not in git), at these versions:

| Folder | From | Version |
|---|---|---|
| `bfcl` | `github.com/ShishirPatil/gorilla` | `6ea57973c7a6097fd7c5915698c54c17c5b1b6c8` |
| `mtrag` | `github.com/IBM/mt-rag-benchmark` | `e0970de1b1207c2a9506adf238e6e1a22037e38a` |
| `tb2` | `github.com/harbor-framework/terminal-bench-2` | `2fd12b88aafdd04a52c298e3940bcb189f9766d6` |
| `ssb2_code` | `github.com/RUCKBReasoning/SpreadsheetBench-2` | `3f71185636520f659f1edf303bd1b4d5451bb46b` |
| `ssb2_data/verified.zip` | the Verified release linked from that repository | sha256 `217f7317...d06d1c` |

SpreadsheetBench 2's code has no licence: run it unmodified and never copy it here.

1. `cd eval/model_routing/harbor_env && uv sync`. Harbor needs a `fastmcp` the engine cannot use, so it has its own
   environment. Our worker stays in the engine's, as a separate process on this machine, and sends its commands through
   Harbor. No key enters a container.
2. Unzip the spreadsheets and link them as `ssb2_code/INPUT_DATA/spreadsheetbench-2-verified`. In `ssb2_code`, build the
   image with `harbor/build_local_images.sh --xlsx`, then pack the tasks, one command for each of `Debugging`, `Template`
   and `Financial_Model`, side by side (about 15 minutes, once):
   `PYTHONPATH=harbor UV_PROJECT=<this repo>/eval/model_routing/harbor_env uv run --no-sync python harbor/make_tasks.py --out tasks --category Template`
3. `.env` holds `OPENROUTER_API_KEY`, `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET`.

Each Harbor trial keeps what our worker did in `agent/trajectories/`, an ATIF v2.0 record with the grader's verdict on it
(`verdicts_on`), and a v1.8 copy in `agent/trajectory.json` for Harbor's own tools.

`HARBOR_TELEMETRY=0` is set for every run made here. Set it yourself when calling `harbor` by hand, and never use `--upload`.
