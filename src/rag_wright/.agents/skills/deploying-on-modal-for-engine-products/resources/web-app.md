# Recipe: a product's web app on Modal

A product's FastAPI app and its built front end in one container, optionally with its stores (ArcadeDB, and
PostgreSQL if it keeps its own tables) on loopback, with their data on a Volume that survives scaledown. Read the
skill's `SKILL.md` first: this recipe applies its rules to this shape and does not repeat them.

The template is [`templates/web_app.py`](../templates/web_app.py); its guards are
[`templates/modal_guards.py`](../templates/modal_guards.py). The figures are TexWright's, from deploying its product
this way (its ledger T-9.4 to T-9.19).

## Use the template

1. Copy `templates/web_app.py` into your repository (for example `deploy/modal_app.py`) and set its four product
   constants: `ROOT`, `PACKAGE`, `APP_FACTORY` (`"module:function"` returning your FastAPI app) and
   `FRONTEND_DIST`.
2. Write the container's settings to a file (the database password, the model keys your product calls with), and
   make it a named secret: `modal secret create <APP_NAME>-env --from-dotenv <file>`. Not your development `.env`:
   that carries every key you have, including ones the container must not hold, and values that are paths or ports
   on your machine.
3. `modal token info`, then `MODAL_IMAGE_BUILDER_VERSION=2025.06 modal deploy deploy/modal_app.py`.
4. Walk the deployment (below). `modal app stop <APP_NAME>` stops the compute and keeps the Volume.
5. Copy `templates/modal_guards.py` beside your tests and assert
   `violations(source, stores_in_container=True) == []` on your copy (`False` without stores).

A staging app is `APP_NAME=<name>-staging` on the same commands: the app, its Volume and its secret are then all
separate from production's.

## The shape

- **One container, `max_containers=1`, and `@modal.concurrent`.** One container is what the stores require (one
  writer per data directory); without `@modal.concurrent` Modal hands that one container ONE request at a time and
  the next waits behind it (the engine's model server hit the same, `qwen-vllm-modal`).
- **A redeploy was a gap, not an overlap, in the one redeploy measured (MD-3).** With `max_containers=1` Modal
  stopped the old container (its ArcadeDB logged `Server is down`) before the new one started, so the store had one
  writer throughout, and a request sent in between waited 28.2 s. That is observed, not documented by Modal: read
  your own logs after a redeploy (the old store's `[stop]` before the new one's `[start]`), and deploy outside the
  hours people use the app or accept the wait.
- **The front end is served by the app**, after the app's own routes so the API wins, from a directory added at
  container start (`copy=False`): rebuilding the front end costs no image build. A path that is not a file gets
  `index.html`, so a deep link the front end routes itself (`/cases/123`) loads instead of answering 404 (the URL
  is the state of record, `building-a-product-frontend`); a path outside the directory is never served.
- **The image, least-changing first**: the base and the JRE, the lock, the third-party dependencies, the engine
  checkout (if the lock points to one) with its own editable install, your source with its editable install and the
  import check, the settings, then the front end. Measured once each on the template (MD-3): with both editable
  installs in one layer after your source, a code-only deploy took 104 s; with the engine's in its own layer
  before it, 48 s. Your README and LICENSE are copied just before your own install, so editing them costs no
  dependency install. The template exports the lock **without** its path dependencies
  (`--no-emit-package`), so an engine change rebuilds only the cheap layers after the third-party install;
  TexWright carried the engine before the install, so each engine change reinstalled everything. Each editable
  install is `--no-deps --no-sources`, so a source path in `[tool.uv.sources]` that climbs more than one level
  above your project (`../../RAG_Wright`) cannot fail the build.
- **Settings**: `container_env()` holds what differs in the container (the stores on loopback, the model cache on
  the Volume) and is applied in process before anything reads a setting.

## The stores (`WITH_ARCADEDB = False` with a managed database)

**ArcadeDB**, as the template runs it:

- from its published archive (`--strip-components=1`, then `test -x` on the launcher), at the version the engine is
  tested on;
- its databases directory under the Volume; its log BESIDE that directory, never inside it (one subdirectory per
  database: a loose file there is a file the server may try to read);
- **a bounded heap** (`ARCADEDB_OPTS_MEMORY`; the template's reads `MAXRAM=2.00GB` in ArcadeDB's start line). Modal's
  `cpu` and `memory` are requests, not limits: TexWright's unbounded JVM read `MAXRAM=29.97GB` on a 4 GB request, and one query took 100 s, the next 60 s, the next 20 s as
  the host filled;
- the stop registered the moment the process exists, before the wait (a wait that can take two minutes is two
  minutes in which nothing would stop it); `SIGTERM` runs ArcadeDB's shutdown hook, so `terminate()` then a bounded
  `wait()`, and no kill;
- ready when the authenticated databases endpoint answers, not when the port opens.

**Add to your start-up** (product code, so the template leaves it to you): `warm_vector_indexes(ws)`
(`rag_wright.api`) once the store answers, so the first query does not load the indexes; and after moving a database
to a new ArcadeDB version, `rebuild_vector_indexes(ws)` once, recorded by a marker file on the Volume (TexWright's
search went from 0.94 s to 0.01 s), never on every start.

**PostgreSQL**, if your product keeps its own tables:

- **its data directory on the Volume too.** Migrations rebuild empty tables, not rows: anything a person recorded
  dies at the first scaledown, with nothing failing;
- `initdb` gated only on whether the cluster exists; the role and the database created on EVERY start, accepting
  "already exists" (gating them on the `initdb` flag left TexWright a cluster with neither after a start died
  between the two);
- the binaries found with `glob("/usr/lib/postgresql/*/bin")`, failing unless there is exactly one, so the version
  is written in one place (the base image);
- stopped with `pg_ctl -D <dir> -m fast -t 10 -w stop` from `atexit`: `-w` waits, which is the point; `-W` returns at
  once and the container's exit kills the shutdown checkpoint. TexWright measured 30 of 32 starts in crash
  recovery before this (2.29 s to accept connections against 1.21 s clean). The proof is the NEXT start's log:
  `database system was shut down at ...`, after both a redeploy and an idle scaledown.

## Start-up cost and the warm window

`scaledown_window` is the cost control and the wait a person feels, in one number. Measure both on the deployment:
`modal app logs <APP_NAME> --timestamps`, where a request's `duration` minus its `execution` is the cold start, and
print your own start-up phases (the template prints when the store answered and when it is serving).

- The template with a minimal app (MD-3, one cold start): ArcadeDB answered 6.7 s after the container started, the app served
  after 11.3 s, and the first request took 15.6 s against ~140 ms warm. TexWright measured **31.1 s cold against
  109-152 ms warm**; ~11 s of it was a schema migration with nothing to do.
  Run migrations from the deploy script, not on every container start.
- Work cached per process is redone per container: TexWright's first similarity query paid 21 s loading the
  embedder and 100 s embedding its case profiles. Do it at start-up so the first click does not, and read the
  start-up's own breakdown before naming a cause (TexWright mis-diagnosed a 150 s cold start twice as a model
  download; the log showed a cache hit).
- **Keeping it warm**: `MIN_CONTAINERS=1` at deploy keeps one container up across deploys (and billing). A warm
  window opened at run time (`modal.Function.from_name(app, "web").update_autoscaler(min_containers=1)`, for
  working hours) is closed by every deploy; reopen it in the deploy script, before the walk.
- Price it: at CPU rates of thousandths of a cent per second a week of a pilot is single-digit dollars either way.
  Record the choice with its numbers.

## Carrying data to the Volume

- `modal volume put` overwrites and never deletes: remove a database's old copy before sending it again, or carry
  only what is new. Keep documents in a bucket the app reads, and carry only the store (TexWright: 238 MB down to
  76 MB, then 162 MB of caches proved unnecessary by deleting them and walking again).
- A running container sees the Volume as of its mount: redeploy (or `volume.reload()`) after a carry.
- Moving to another Modal account carries no Volume: copy the store and the model cache, or the first request on the
  new account downloads the weights.

## A one-off command in the container

`modal shell <script>::web --cmd "<command>"` runs in the deployed image with its Volume (TexWright found three
traps): quotes in `--cmd` do not survive, so put a script on the Volume (`modal volume put`) and run it by path
with no quotes or spaces, then `modal volume rm` it; the image holds only the paths it names, so a script in your
repository is not there; and **stop the app first** if the command touches a store (`max_containers=1` is what keeps
one writer, and a request arriving meanwhile starts a second container).

## Walk the deployment

After every deploy, in this order, stopping at the first failure; a script that exits non-zero, run by the deploy
script, is the gate:

1. the root serves your real built front end (its `<title>`, not just a 200);
2. one read route per store, so a failure names the store;
3. a route that opens a stored file, its bytes' hash checked against what the store recorded (paths, the Volume and
   integrity at once);
4. a route that loads a model, timed, on a fresh container;
5. the write path, if it leaves nothing a customer will see.

Open the pages in a browser too: TexWright's API answered every probe while a page named four documents it could
open none of. A deploy does not run your test suites; the walk is what says the deployment serves.

## Checklist (on top of `SKILL.md`'s)

```
[ ] one container, max_containers=1, @modal.concurrent on the endpoint
[ ] the front end added at start (copy=False), after the API routes, deep links answered with index.html
[ ] the lock exported without its path dependencies; each carried to where the lock resolves it
[ ] a named secret from a file of the container's settings; container_env() applied in process
[ ] stores: data and logs on the Volume, heap bounded, stop registered at once, readiness by an answer
[ ] PostgreSQL: initdb flag guards only the cluster; pg_ctl -w stop; clean shutdown proved from the next start
[ ] migrations and index rebuilds run once, not per container; warm what the first click would pay for
[ ] walked: root, each store, a stored file, a model route cold, the write path
[ ] modal_guards.violations(..., stores_in_container=True) == [] in your tests
```
