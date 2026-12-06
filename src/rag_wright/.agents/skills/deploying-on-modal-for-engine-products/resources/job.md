# Recipe: a job that runs to completion on Modal

Work that starts, processes a list of items and exits: bulk labelling, an eval, a backfill, an embedding pass,
training. Optionally on a GPU of your choice. Read the skill's `SKILL.md` first: this recipe applies its rules to
this shape and does not repeat them.

The template is [`templates/job.py`](../templates/job.py); its guards are
[`templates/modal_guards.py`](../templates/modal_guards.py). The lessons are the engine's own, from its classifier
and fine-tuning runs (the `setfit` and `laya` skills' operational notes) and its one-off job scripts.

## Use the template

1. Copy `templates/job.py` into your repository (for example `deploy/modal_job.py`) and set `ROOT`, `PACKAGE`,
   `ITEMS` (`"module:function"` returning the item keys) and `PROCESS` (`"module:function"` taking one key and
   returning a JSON-able result). Item keys become file names: ASCII letters, digits, `_`, `.` and `-`. If the work
   loads a model, set `PREPARE` to a function that fetches its weights into `HF_HOME` (below).
2. If the work calls a model provider, put the container's keys in a file and make it a named secret
   (`modal secret create <name> --from-dotenv <file>`), then pass `SECRET_NAME=<name>`.
3. `modal token info`, then `MODAL_IMAGE_BUILDER_VERSION=2025.06 GPU=L4 modal run --detach deploy/modal_job.py
   --run-id <id>` (no `GPU` for CPU).
4. Read progress and the result from the Volume (below). The app stops by itself when the run returns.
5. Copy `templates/modal_guards.py` beside your tests and assert `violations(source) == []` on your copy.

## The shape

- **Your machine triggers ONE function; the orchestration runs in the cloud.** The local entrypoint calls
  `run.remote(run_id)` once; `run` lists the items and fans them out to `work` with `.map`. In detached mode Modal
  "only keeps the last triggered Modal function alive after the parent process has been killed or disconnected"
  (its own warning, printed by `modal run --detach`), so an entrypoint that loops over calls, or spawns them and
  returns, loses the rest when your laptop sleeps. A `.spawn` that the entrypoint does not wait on is cancelled the
  moment it returns, with no error: the `setfit` runs once trained nothing that way.
- **The GPU is on the worker only.** `run` waits for the whole run; on a GPU it would bill the GPU for every
  minute of it. `GPU` picks the type (`L4`, `A10G`, `A100-80GB`, ...) for `work` alone.
- **Fan-out sized to the account's container cap** (`max_containers=MAX_CONTAINERS` on `work`). Containers are
  capped per account; items beyond the cap wait for a free container, so the run takes waves. `run` holds one
  container for the whole run, so set `MAX_CONTAINERS` to your cap **minus one** (the default, 9, is for a cap of
  10, the engine authors' first account, where the `laya` runs once spawned 29 and took 3 waves) and count the
  waves.
- **Every function's timeout is set.** Modal's default is 300 s (`App.function(timeout=300)` in modal 1.5.3), which
  ends a long item, and the orchestrator that waits for all of them, mid-way. `work` gets one item's worth
  (`ITEM_TIMEOUT`), `run` the whole run's (`RUN_TIMEOUT`).
- **A failing item does not end the run.** `work` catches its item's exception and returns it with the key; a
  container that dies or times out comes back as an exception with no key (`.map(..., return_exceptions=True)`),
  and its item is named failed once the map is over. Without `return_exceptions` the first such exception ends the
  map and the run.
- **Load a model once per container, not per item, and fetch its weights once per run.** A worker container
  processes many items: cache the model in your `PROCESS` module (`functools.cache` on its loader). Its weights go
  under `HF_HOME` on the Volume (`container_env()` points it there), fetched by `PREPARE` in `run` and committed
  before the first worker starts. Without it, every container of the first wave downloads the same weights and
  commits the same files at once (gigabytes uploaded once per container, last write wins). `snapshot_download(repo)`
  fetches every file in the repository (30 for BGE-M3, other formats included): pass `allow_patterns` for the files
  your loader reads.
- **Prove the GPU in your code.** A GPU container with a CPU build of `torch` runs, slowly, without complaint; on
  Linux, PyPI's `torch` wheel brings its own CUDA libraries and Modal provides the driver. Fail the item when
  `torch.cuda.is_available()` is false and a GPU was asked for.

## Progress and results live on the Volume

`runs/<run_id>/` on the Volume holds the run:

| file | written by | when |
|---|---|---|
| `items/<key>.json` | the worker | the moment its item is done, then `volume.commit()` |
| `progress.log` | `run` | `[start] N items: D already done, T to run`, then `[job] i/T <key> ok` or `FAILED <error>` per item, then `[end]`; committed at most every 15 s |
| `result.json` | `run` | at the end: the summary and every item's result |

- **Read the result from `result.json`, never from stdout.** Scraped output truncates and drops rows (the `setfit`
  runs found it); the artifact is whole. `modal volume get <volume> runs/<id>/result.json result.json` (`--force` over an earlier copy).
- **Watch progress from the Volume**: `modal volume get <volume> runs/<id>/progress.log -`, for reading; the CLI
  adds its own `✓ Finished downloading files to local!` line to stdout, so a program reads a downloaded file
  instead (`... progress.log progress.log --force`), as it does `result.json`. The log is the
  committed state, up to 15 s behind. Outputs arrive as items finish (`order_outputs=False`), so a slow item does
  not hold back the lines of the others.
- **A writer's files are not seen by others until it commits** (`SKILL.md`, section 6): the worker commits after
  each item, so a run killed later keeps it. Each file is written to a temporary name and renamed, so a kill
  mid-write leaves no half file that would count as done.
- **Each item has its own file**: two workers never write the same file (the weights are fetched once, by
  `PREPARE`).

## Resume, and never overwrite

- **The run id names the run.** Running again with the same id skips every item whose file exists and processes the
  rest, the failed ones included; `progress.log` keeps the earlier attempts' lines. A new run is a new id.
- **One item, one result, written once.** For training, where one item is a whole model, the model is its own
  checkpoint: save it under a new tagged path on the Volume, keep a registry of runs, adopt a model only if it
  beats the one in use, never write over a good one (the engine's ADR-0030). Resume mid-item
  from the item's own checkpoints, written to the Volume and committed as it trains.

## Stop and clean up

- The app stops when `run` returns. To kill a run: `modal app list`, then `modal app stop <app id> --yes`
  (scripted: `modal app list --json`, whose rows carry `app_id`, `description` and `state`); resume it with the
  same run id. Measured on the template: stopped after 4 of 12 items, the 4 item files were on the Volume; the items in
  flight came back to `run` as keyless `RemoteError('')`, and `run` still wrote `result.json` with them failed
  before it went. The rerun logged `12 items: 4 already done, 8 to run`, did those 8, and its results matched an
  uninterrupted run's.
- `modal volume rm <volume> runs/<id> -r` removes one run. Deleting the Volume also deletes the cached model
  weights: make it a separate, typed-out command (`SKILL.md`, section 6).

## Measured (the template with BGE-M3 embedding 256 sentences per item, 12 items)

One run each; directions, not targets.

| | CPU (Modal's default share) | L4 |
|---|---|---|
| first image build (torch with its CUDA libraries from the lock) | ~1 min; the dependency layer 36 s | the `GPU` env layer only |
| `PREPARE` (weights to the Volume) | 132.7 s the first time | 0.2 s (already on the Volume) |
| model load per worker container, from the Volume | 4-7 s | 4-7 s |
| encode one item | 18-42 s | 0.4-1.2 s |
| the run, 9 containers | 94 s | 28.7 s |

Every L4 result reported `cuda:0` on an `NVIDIA L4`, and its embeddings matched the CPU run's (checksums within
1e-4). The `RUN_TIMEOUT` of 24 h was accepted.

## Checklist (on top of `SKILL.md`'s)

```
[ ] the local entrypoint triggers one function, once; no spawn from it
[ ] the GPU on the worker only; the orchestrator has none
[ ] max_containers on the worker, set to the account's cap minus one; the waves counted
[ ] timeout set on the worker (one item) and on the orchestrator (the whole run)
[ ] .map(..., order_outputs=False, return_exceptions=True); failures recorded by key and retried by a rerun
[ ] each item's result on the Volume, written whole, committed before the worker returns
[ ] X/N progress in a log on the Volume; the result read from its artifact, never stdout
[ ] a rerun with the same run id skips what is done; a model never written over
[ ] the GPU proved by your code; the model loaded once per container, its weights fetched once by PREPARE
[ ] modal_guards.violations(source) == [] in your tests
```
