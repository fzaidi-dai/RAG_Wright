---
name: deploying-on-modal-for-engine-products
description: Deploy what a product on the RAG_Wright engine runs on Modal, with an optional GPU of your choice - a model server (an LLM on vLLM), a web app (a FastAPI backend and its built front end, with or without its stores in the same container), or a job that runs to completion and exits (training, bulk labelling, a backfill, an eval). The rules all three share - which Modal account a command reaches, the base image, installing dependencies where the container's interpreter looks, image layering, settings and secrets, Volume semantics, processes you start and stop, grounding the modal SDK, and guarding a deploy script with AST tests. Load before writing or changing any Modal deploy or run script, or when a deployed container cannot import its own code, cannot see files on its Volume, reaches the wrong account, or loses data when it scales down.
---

# Deploying on Modal

Three shapes, one set of rules. **Every rule here is here because a deploy failed on it.** The sources are
TexWright's deployment of its product (its ledger T-9.4 to T-9.19, quoted as "TexWright measured") and the engine's
own self-hosted model server (ADR-0110, ADR-0132). Every number is from that work, a direction and not a target.

The failures share one shape: **Modal's runtime is not the environment your project tooling built**, and the gap is
invisible until a container starts. Rules marked **(any host)** are about containers and lockfiles, not Modal, and
hold wherever you deploy.

## 0. Pick the shape

| Shape | On Modal | Scales | Typical GPU | Where its recipe is |
|---|---|---|---|---|
| **model server** | an `@app.cls` with a `@modal.web_server` method and `@modal.concurrent`; vLLM in the container; one container, batching inside it | to zero when idle; GPU snapshot for a fast cold start | A100 for a 27B, L4 for a 4-8B | [resources/model-server.md](resources/model-server.md), template [templates/model_server.py](templates/model_server.py) with its gate [templates/rw_gate.py](templates/rw_gate.py), deployed by `adeploy_model_server` on `rag_wright.api`; the locked Qwen setup is the `qwen-vllm-modal` skill |
| **web app** | `@modal.asgi_app()` returning your FastAPI app, the built front end served by it | to zero, or kept warm with `min_containers` | usually none | [resources/web-app.md](resources/web-app.md), template [templates/web_app.py](templates/web_app.py) |
| **job** | `@app.function` started with `modal run --detach` (or `.spawn` / `.map`), returns or writes its result and exits | inputs spread over containers, up to the account's cap | your choice per function, or none | [resources/job.md](resources/job.md), template [templates/job.py](templates/job.py) |

A web app and a job register nothing in the engine: they are your product's infrastructure. A model server registers
a **model profile**, so your code uses it through `model=` like any model.

**One container or several (web app).** Modal gives containers a private network only through `modal.clustered`,
which needs GPUs; `modal.forward` exposes a port on the public Internet. So a CPU-only stack runs **every store on
loopback in one container**. Keep your code addressing each store over the network (`host`, `port`, `user`,
`password`) so another host can run them apart with no code change, and record the colocation as a decision with its
reason (TexWright measured and chose this).

## 1. Which account a command reaches

Modal reads its token from `MODAL_TOKEN_ID` / `MODAL_TOKEN_SECRET` first, then from the active profile in
`~/.modal.toml` (`MODAL_PROFILE` picks another). A shell that has loaded a project's `.env` and one that has not
deploy to **different workspaces** with the same command.

- **Check before every deploy**: `modal token info` prints the workspace the token in use belongs to.
- **Never write a workspace into a script.** A URL like `https://<workspace>--<app>-<fn>.modal.run` breaks on the
  next account; ask Modal for it (`modal.Function.from_name(app, fn).get_web_url()`, or the class form
  `modal.Cls.from_name(app, cls)().<method>.get_web_url()`).
- **A Volume and a Secret belong to a workspace.** Moving accounts carries neither: copy the Volumes you need (model
  weights included, or the first request on the new account downloads them) and create the Secrets again.
- **Container caps are per account.** A fan-out larger than the cap runs in waves; size it to the cap or count the
  waves honestly.

## 2. The base image

- **(any host) Do not base the image on a database's official image.** They are minimal and often Alpine, which is
  musl: `torch` publishes no musl wheel, so the install builds from source. The surface error,
  `apt-get: exit status: 127`, invites swapping in `apk` and deploying something that still cannot work. Start from
  a pinned glibc base (`ubuntu:24.04`, never `:latest`) and bring a database in as its published archive
  (`--strip-components=1`, then `test -x` on its launcher, so a wrong path fails the BUILD).
- **A model server bases on `vllm/vllm-openai`** instead: vLLM, torch and its kernels prebuilt, nothing compiles.
  Building vLLM with pip on a fresh account failed three ways (the `qwen-vllm-modal` skill).
- **Modal's own bootstrap runs `python` right after `FROM`.** An image with only `python3` exits 127 there. Put the
  symlink in `setup_dockerfile_commands`, which runs before the bootstrap; a later layer is too late:

  ```python
  image = (
      modal.Image.from_registry(
          "ubuntu:24.04", add_python="3.12",
          setup_dockerfile_commands=["RUN ln -sf $(command -v python3) /usr/local/bin/python"])
      .entrypoint([])   # an image whose ENTRYPOINT starts a server would hijack Modal's runtime
  )
  ```
- **Use the newest image builder** (`MODAL_IMAGE_BUILDER_VERSION`, or the workspace setting). The legacy builder
  installs its own old client libraries over your image: on the vLLM image it downgraded pydantic to v1 and fastapi,
  and vLLM crashed at start-up.

## 3. Install into the container's interpreter, never a venv

**The rule that costs the most time (TexWright measured it twice).** Modal imports your module with the container's
own Python. `uv sync` builds `/app/.venv`, which that interpreter never reads: every dependency present, every import
`ModuleNotFoundError`.

**Putting the venv on the path does not fix it.** Editable installs are `.pth` files, processed only in site
directories, never from `PYTHONPATH`; `site.addsitedir()` processes them but appends, behind Modal's own
`/__modal/deps`, whose `typing_extensions` is imported before your module loads and stays cached. The container starts
its stores, says it is serving, and dies on `cannot import name 'sentinel' from 'typing_extensions'
(/__modal/deps/...)`.

**(any host) Install where the interpreter looks, from the lock, and prove it at build time:**

```python
    .run_commands(
        "cd /app && uv export --frozen --no-dev --no-emit-project --no-hashes -o /tmp/requirements.txt",
        "uv pip install --system -r /tmp/requirements.txt",
        "uv pip install --system --no-deps --no-sources -e /app",
        'python -c "import yourproduct, rag_wright; from typing_extensions import sentinel"',  # fail the BUILD
    )
```

`uv export --frozen` keeps the lock as the authority; `uv pip install` adds without pruning, so `uv` survives.
`--no-sources` on the editable install: uv reads the project's `[tool.uv.sources]` even with `--no-deps`, and
refuses a relative source path that climbs above `/` in the image (`cannot normalize a relative path beyond the base
directory`; measured on the web-app template). Each package is installed on its own, so the sources are not needed.

**(any host) A path dependency in the lock travels too.** A product that installs the engine editable from a
checkout (`source = { editable = "../RAG_Wright" }`) fails the build with `Distribution not found`. Either:

| | when it is right |
|---|---|
| `uv sync --no-sources` (the published release) | only when the published release is what you tested; TexWright's was three commits behind, missing two fixes it had measured |
| a git `rev` pin | needs a credential in the build for a private repository, and rules out `--frozen` |
| carry the checkout into the image, at the path the lock resolves | what TexWright did: only what the build backend reads (`src/`, `pyproject.toml`, the files its metadata names), 7 MB of a 24.8 GB checkout |

## 4. Layer the image least-changing first

**TexWright's most expensive single mistake:** its source was added before the dependency install, so a two-file
change reinstalled 282 packages, 103.6 s of build every deploy. Reordered: 9.6 s, one package.

1. The manifest and lock, then the dependency install, then the source, then a `--no-deps` editable install.
2. **Copy into the image only what a build step reads** (`add_local_dir(..., copy=True)`). Anything read at run time
   (a built front end, migrations, configuration) is `copy=False`: added to the container at start, not built into
   the image, so changing it costs no image build.
3. **Every `copy=False` add goes last.** Modal refuses a build step after one.
4. **Never reach a deployed app with `modal run module::function`**: it re-evaluates the module and rebuilds the
   image (TexWright measured 2 min 18 s). Call the deployed function instead:
   `modal.Function.from_name(app, "fn").remote()` (7 s, no build).

A deploy is three separable costs; know which one you are paying (TexWright measured):

| what changed | cost |
|---|---|
| code only | ~16 s (`modal deploy`, layers cached) |
| a dependency | ~8 min (the image rebuilds) |
| data carried to the Volume | its upload, every time it is carried |

## 5. Settings and secrets

- **`modal.Secret.from_dotenv` carries the VALUE of each name.** A value that is a path is a path on the machine
  that deployed: in the container it points at nothing, and the client raises three frames deep in a vendor library.
  Carry a file's CONTENT as its own named secret (`modal secret create <name> --from-json <file>`, through a file,
  never argv, which other users can read), and have your code prefer the content over the path.
- **A secret and the function's `env` can disagree, and no precedence is documented.** TexWright measured 3 of 6
  keys colliding, including the database port (`.env` held the local Docker port). Apply the container's settings
  yourself, first thing, before anything reads one:

  ```python
  @modal.asgi_app()
  def web():
      import os
      os.environ.update(container_env())   # yours win, deterministically
      ...
  ```
- **No secret in a script, an image layer or a default.** An API key with a default is public; the engine's model
  server refuses to deploy without `VLLM_API_KEY` set. Rotating a named secret is one `--force`, with no
  rebuild.
- **(any host) A root derived from `__file__` is wrong in a container.** `Path(__file__).parents[N]` is `/app`
  while the data is on the Volume. Make each such root answerable by an environment variable (defaulting to today's
  behaviour), and make a not-found error **name the roots it searched**: "not found" is equally true of a wrong root,
  of bytes that never travelled and of a real mismatch (TexWright lost two deploy cycles to it).

## 6. Volumes

- **Mount a Volume once.** The same Volume at two paths puts `/store/<db>` at `/store/store/<db>`, and the server
  opens an empty database in silence.
- **A running container sees the Volume as of mount time.** After writing from elsewhere, `volume.reload()` in the
  container, or restart it (a redeploy does); otherwise your fix looks like it did not work. A writer's changes
  are committed in the background and when its container exits; call `volume.commit()` when another container
  must see them now.
- **`modal volume put` overwrites, it does not mirror.** A file the source no longer has stays. For a database that
  is corruption: TexWright measured the same database at 231 MB and, compacted, 75 MB, so a plain re-upload mixes two
  generations of its files. Remove the old copy first, or carry only what is new.
- **Stopping an app is not deleting its Volume**, and only the first saves compute. Deleting a Volume throws away
  what makes the next deploy fast (the model weights, the carried stores), and
  `modal.Volume.from_name(name, create_if_missing=True)` then makes an empty one with no error. Make deleting a
  Volume a separate, typed-out command.
- **Cache model weights on a Volume** (`HF_HOME` under the mount). TexWright measured a fresh container's first
  request at 157.0 s downloading against 0.9 s cached. Set `HF_HUB_DISABLE_XET=1`: Xet holds a log open under the
  cache, and the Volume commit after a fresh download fails.

## 7. (any host) Processes you start, you stop

A model server starts vLLM; a web app may start its stores. Three rules, each from a failure:

- **Wait for it to ANSWER, not for its port to open.** A port accepts before the server can serve; a start-up looks
  fine and the first request fails.
- **Idempotency keys match what they guard.** Gating a database's role and creation on the same flag as `initdb`
  skips them forever once a container dies between the two (TexWright had exactly this). Create each thing on every
  start, accepting "already exists".
- **Shut down what you started.** Scale-to-zero takes the container away; nothing stops your processes first.
  TexWright measured 30 of 32 PostgreSQL starts arriving to crash recovery. Register the stop where you started it
  (`atexit`, in the deploy script, not the application), wait for it with a bound (`pg_ctl ... -w`, not `-W`), and
  never follow a timeout with a kill. Give each process a log on the Volume beside its data, never `DEVNULL`: a
  process with no log cannot even be asked whether it shut down cleanly. Prove it from the NEXT start's log.
- **No memory snapshot while a database runs** in the container: the restored process re-enters write-ahead state
  against a Volume that has moved on. The model server's GPU snapshot is taken with vLLM
  asleep and no database in the container (ADR-0132).

## 8. Ground the modal SDK like any library

`modal` changes between minor versions. Confirm each symbol and signature in the framework graph and the installed
`inspect.signature` before writing a call; TexWright wrote its first deploy rules from intuition while its grounding
lane held zero `modal` nodes, and three were wrong.

## 9. Guard the deploy script with tests that parse its AST

A deploy script is read by nobody until it breaks. Guard each decision whose wrong answer only a deployment shows: a
glibc base, a Volume mounted once, `max_containers=1` while stores share a Volume, dependencies installed with
`--system`, `copy=False` adds last, no secret literal. [templates/modal_guards.py](templates/modal_guards.py)
checks each of these; copy it beside your tests. **Parse the AST; never search the text**: two of TexWright's
first three guards passed with the setting deleted (one matched a docstring, one read the wrong line). **Break each
guard and watch it fail** before trusting it.

## 10. Verify the deployment, not the test suite

A green suite says nothing about the container someone is served from. After every deploy, exercise the deployed
thing itself and stop at the first failure: a model server answers a real call through its profile; a web app's root
serves the real front end (its `<title>`, not just a 200) and a route reaches each store separately; a job's result
artifact exists and holds what it should. Time a cold start once. A deploy script does not run the test suites:
that is the walk's job, against the real thing.

## Checklist

```
[ ] `modal token info` names the workspace you meant; no workspace in any script
[ ] pinned glibc base (or vllm/vllm-openai); python symlink in setup_dockerfile_commands; entrypoint cleared
[ ] newest image builder
[ ] dependencies from the lock with `uv pip install --system`; a build-time import assertion
[ ] any editable path dependency carried to the path the lock names
[ ] layers least-changing first; copy=True only for what a build step reads; copy=False adds last
[ ] settings applied in process; file contents as named secrets; no secret literal anywhere
[ ] every __file__-derived root overridable by env; not-found errors name the roots searched
[ ] each Volume mounted once; weights cached on one; deleting a Volume is a separate command
[ ] each process started is waited for until it answers, and stopped with a bounded wait
[ ] modal symbols grounded; AST guards, each proved to fail
[ ] the deployment exercised after the deploy; the app stopped when done
```
