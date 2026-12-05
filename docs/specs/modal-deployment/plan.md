# Deploying on Modal: plan and ledger (MD)

Status: plan agreed 2026-12-05 (the three questions answered); MD-1 to MD-8 done (the plan is complete). MD-7's Granite weights removed from `rw-hf-cache` at the user's request; RuleWright's status-command change is in `rulewright-note-status-healthy.md`, for the user to relay. Scope: what a product (or the engine's own work) needs to deploy three
kinds of app on Modal, each with an optional GPU of its choice:

1. **a model server**: an LLM on vLLM, as the engine deploys Qwen today and deployed Gemma before;
2. **a web app**: a product's FastAPI backend and built front end, with or without its stores in the same container;
3. **a job**: a function and its dependencies that runs to completion and exits (training, bulk labelling, a
   backfill, an eval).

## Where we are

| | Recipe (skill) | Template script | Engine API | Live record |
|---|---|---|---|---|
| model server | `qwen-vllm-modal`, Qwen only | `qwen-vllm-modal/scripts/modal_qwen3_vllm_server.py`, mostly model-neutral already (everything comes from env) | `ModelServerSpec`, `adeploy_model_server`, `amodel_server_status`, `astop_model_server` on `rag_wright.api` (PS-19, PS-20); registers a model profile | ADR-0110, ADR-0132 |
| web app | none in the engine; TexWright's project-scoped `deploying-on-modal` (528 lines) | none; one-off `scripts/modal_query_app.py`, `modal_stack_a100.py`, `modal_arcadedb.py` (ADR-0039 era, workspace URLs hardcoded) | none | TexWright T-9.4 to T-9.19 |
| job | scattered: `setfit` "Operational notes", `laya` Modal harness | none; one-off `scripts/train_legalbert_modal.py`, `modal_backfill.py`, `modal_exception_linking.py` | none | `clause-classifier-ab` (private) |

What makes the model server Qwen-only: the server class is `QwenServer`, and `_register` copies every server's call
settings from the `qwen3.8-27b-modal` profile (Qwen's `enable_thinking` switches). A Gemma server deployed through it
today would serve Gemma's weights and be called with Qwen's settings. Gemma has only the old scripts
`scripts/modal_gemma4_vllm.py` and `modal_gemma4_vllm_snapshot.py`, outside the API.

TexWright's request (`docs/engine-requests/2026-12-05-no-skill-covers-deploying-a-products-web-app.md` in its repo,
read, not edited) asks for the web-app skill, offers its own skill as the draft, and leaves two scope questions to
us: whether the skill is Modal-specific, and whether the stores belong in it.

## Decisions proposed (one ADR, MD-1)

- **Deployment is not a capability kind.** A capability says WHAT runs (`function`, `model`, `subgraph`,
  `agent_skill`, `mcp_tool`); where it runs is infrastructure. A deployed model server keeps registering a **model
  profile**, so it is used through `model=` like any model, as today. A web app and a job are the product's
  infrastructure and register nothing in the engine.
- **One shipped skill, `deploying-on-modal-for-engine-products`, with three recipes.** (Not `deploying-on-modal`:
  that is TexWright's own skill's name, and it stays as it is.) Its `SKILL.md` holds what all three share; each
  shape is a document under its `resources/`, linked from the skill, with a template script under `templates/`:
  - shared (SKILL.md): choose the shape; the base image (glibc, pinned, `python` symlink in
    `setup_dockerfile_commands`, entrypoint cleared, newest image builder); dependencies installed into the
    container's own interpreter from the lock (`uv export --frozen` then `uv pip install --system`), never a venv; a
    path dependency travels where the lock names it; image layers least-changing first, `add_local_*` last;
    secrets (a value that is a path is not the file; `.env` and the function's `env` collide, so apply settings in
    process); Volumes (mount once, mount-time view, `put_directory` does not mirror, stopping an app is not deleting
    its Volume); which Modal account (tokens from `.env`, never a workspace name in a script); ground `modal` in the
    framework graph; guards that parse the AST and are proved to fail;
  - `resources/model-server.md`: vLLM on a GPU of your choice, through `ModelServerSpec`; the Qwen locked setup
    stays in `qwen-vllm-modal`, which this links;
  - `resources/web-app.md`: one container for the app and its built front end; the stores (a graph store and a
    relational one on loopback, start-up idempotency, wait for an answer, shut down what you started) as **one
    separable section**, so a product on managed databases skips it (TexWright's scope question 2); the cold-start
    budget and the warm window; the verification walk;
  - `resources/job.md`: run detached, X/N progress to a log on a Volume, results read from an artifact on the
    Volume and never from stdout, an ephemeral app cancels what it spawned, fan-out against the account's container
    cap, resumable per item, checkpoints never overwritten, stop and clean up.
- **Modal-specific, with the host-neutral rules marked.** The rules about containers and locks (glibc vs musl,
  install where the interpreter looks, idempotency keys, wait for an answer, shut down cleanly, derived paths) are
  marked as applying on any host, so a product elsewhere can still use them, without a second skill until a second
  host exists (TexWright's scope question 1).
- **No engine API for web apps or jobs.** A product deploys those from its own scripts with Modal's CLI; an API
  wrapping `modal deploy` / `modal run` would only hide Modal's own interface. Revisit if a second product needs to
  start jobs from code.

## Method

- **Every live gate runs on the separate Modal account** (tokens in `.env`, `MODAL_TOKEN_ID` /
  `MODAL_TOKEN_SECRET`), never the account in `~/.modal.toml`. Apps and Volumes are named `rw-md-*`; each gate stops
  its apps and deletes its own test Volumes at the end, and says so.
- **The templates are executed, not just read**: each one is deployed or run on that account at its gate, and the
  engine's tests parse each template's AST for the rules the skill states (each guard planted and seen to fail).
- **The source is TexWright's measured skill**, generalised: TexWright's product, stores and scripts named only as
  the example they are. Its figures are cited as TexWright's, with its ledger ids.
- Cost: CPU apps and an L4 are pennies an hour on free credits; anything on an A100 is asked first.

## Ledger

| Id | Task | Acceptance (verify) | Status |
|---|---|---|---|
| MD-1 | The skill's shared base: `deploying-on-modal-for-engine-products/SKILL.md` (the shape decision, image, dependency install, layering, secrets and settings, Volumes, account selection, grounding, AST guards); the ADR for the decisions above; the skill registered in `SHIPPED`, linked from `.claude/skills/`, named in CLAUDE.md's skill list | shipped-skills and doc-reference tests pass with the skill and its links; `uv build` carries it; no product or client named except as a cited source | done (2026-12-05: the skill, 227 lines, sections 0-10 and a checklist; modal 1.5.3 grounded; ADR-0149; shipped-skills and doc-reference tests 10 passed) |
| MD-2 | The web-app recipe and template: `resources/web-app.md` and `templates/web_app.py` (FastAPI + a built front end; the stores section and its code separable); an AST guard test over the template (glibc base, Volume mounted once, `max_containers=1` with stores, `--system` install, `add_local_*` last, a shutdown registered for each store started, no secret literals) | guards pass on the template and each fails when its rule is planted broken | done (2026-12-05: `resources/web-app.md`, `templates/web_app.py` (`WITH_ARCADEDB` switch, lock path dependencies carried after the third-party layer, deep links answered with the index), `templates/modal_guards.py`; `tests/arch/test_modal_templates.py` 23 tests, 20 planted rules each bite; an independent review's critical (the product's README not carried) and four important findings fixed; `fastapi` added to the dev group for the deep-link test) |
| MD-3 | Live: deploy the web-app template with a minimal app over the engine (an ArcadeDB store on the Volume) on the separate account; walk it (root, the store, a cold start timed, a write); scale to zero and read the NEXT start's log for a clean shutdown; redeploy while it serves and read the logs for the old and new containers holding the store at once (the template assumes `max_containers=1` prevents it); stop | the walk passes; cold and warm times recorded; a clean-shutdown line after an idle scaledown; apps stopped, test Volume deleted | done (2026-12-05, account `farhan-zaidi`: a minimal product over the engine with the engine as an editable path dependency; 6 walks passed (root title, asset, deep link, store read, write, read-back); cold start ArcadeDB 6.7 s, serving 11.3 s, first request 15.6 s, warm ~140 ms; `MAXRAM=2.00GB`; idle scaledown after 343 s logged `ArcadeDB Server is down`, the next start no recovery, rows kept; one redeploy stopped the old container before starting the new (no overlap, a 28.2 s wait); two template bugs found live and fixed: `--no-sources` on the editable installs (uv refused a source path above `/`), the path dependency's install in its own layer (code-only deploy 104 s to 48 s; a README edit no longer reinstalls dependencies); reviewed; app stopped, test Volume and secret deleted) |
| MD-4 | The job recipe and template: `resources/job.md` and `templates/job.py` (optional `gpu=`, a Volume for progress and results, per-item resume, detached run, fan-out sized to the container cap); AST guard test | guards pass and each fails when broken | done (2026-12-05: `resources/job.md`, `templates/job.py` (one remote `run` maps `work` over the items, unordered with keyed outputs; per-item results committed by the worker; resume by run id; X/N `progress.log` and `result.json` on the Volume; GPU on workers only; `PREPARE` fetches weights once; `MAX_CONTAINERS` cap minus one), seven job rules in `modal_guards.py`, 14 job plants each bite, `_run` resume tested from the template's AST, image helpers kept identical across templates; an independent review's five important findings fixed) |
| MD-5 | Live: run the job template detached on the separate account, once on CPU and once on an L4 (a small batch that uses the GPU), X/N progress read from the Volume while it runs, the result read from its artifact; kill one run part way and resume it | both runs complete; the resumed run skips finished items; apps stopped, test Volume deleted | done (2026-12-05, account `farhan-zaidi`, the template copied into a demo product with BGE-M3 (the user's choice) embedding 256 sentences per item, 12 items: CPU run 94 s, L4 run 28.7 s (encode 18-42 s vs 0.4-1.2 s per item; every L4 item on `cuda:0`, embeddings equal to CPU within 1e-4); `PREPARE` 132.7 s then 0.2 s cached, workers load from the Volume in 4-7 s; a CPU run stopped after 4 of 12 kept those 4, recorded the 8 in flight as failed, and its rerun did only the 8; findings in `resources/job.md`: `volume get ... -` adds a line to stdout, `snapshot_download` fetches the whole repository; apps stopped, test Volume deleted) |
| MD-6 | The model server, model-neutral: `ModelServerSpec` gains the profile its server's call settings are copied from (default the Qwen one, so today's behaviour is unchanged), the server class gets a neutral name, the script moves to `deploying-on-modal-for-engine-products/templates/` with the old path still working; `resources/model-server.md`; `qwen-vllm-modal` points to it | hermetic: the default spec produces the identical deploy settings and profile as before; a spec with another model registers that model's profile settings; `test_the_qwen_skill_bundles_its_deploy_script` still passes; consumers checked before any public name moves | done (2026-12-05: `ModelServerSpec.profile` (default `_TEMPLATE_PROFILE`, kept for RuleWright's mirror test) and `host_memory_mb` (default 65536, now a deploy setting); `_profile` refuses an unregistered profile before deploying; server class `VllmServer`, a server deployed as `QwenServer` still found; the script and gate moved to `templates/` (old paths symlinked, carried in the wheel as identical copies); vLLM image pinned to `v0.34.0` (== `:latest` on 2026-12-05); `resources/model-server.md`; model-server template clean under the guards, 5 plants bite; RuleWright's model-server tests pass against the tree; an independent review's critical (`_TEMPLATE_PROFILE` removed) and two important (an FP8 claim, the sizing example) fixed) |
| MD-7 | Live: deploy a small open model on an L4 through `adeploy_model_server` on the separate account, call it through `model=` (one structured call, one text call), status without waking it, stop | the calls answer through the registered profile; status reads correctly after scaledown; stopped | done (2026-12-05, account `farhan-zaidi`, `ibm-granite/granite-4.2-8b-fp8` on one L4 (the user's choice), profile `granite-4.2-8b-modal` registered first: build 149 s, first boot ready 281 s, snapshot cold start 22.5 s, structured 4.6 s, async text 3.35 s, tag-parsed 2-2.7 s, all correct; `nvidia-smi` an L4 at 19.8 GB; status read twice while scaled down without waking it; stopped. Two engine defects found live and fixed, at the user's request: the sync tag-parsed path now sends the profile's `text_extra_body` (it ran with thinking on, 25.5 s); `amodel_server_status` no longer asks `/health` unless `check_health=True` (`healthy` is `None` for an unchecked running server: a behaviour change for the next release's migration notes), since each ask restarted the idle window and a per-minute poll held the L4 up past 1,100 s; with the fix it scaled down 655-679 s after the last request. RuleWright's `scripts/model_server.py` status line prints `healthy` and should pass `check_health=True` or print `unknown` for `None` (RuleWright's to change). Measured in `resources/model-server.md`) |
| MD-8 | Clean-up: (a) the dev ArcadeDB root password written into `scripts/modal_backfill.py` and `scripts/modal_exception_linking.py` (and wherever else a Modal script holds a secret) moved to a Modal Secret; (b) the one-off Modal scripts the templates replace retired, so they stop cluttering searches and grounding: the candidates are `modal_query_app.py`, `modal_stack_a100.py`, `modal_arcadedb.py`, `modal_backfill.py`, `modal_exception_linking.py`, `modal_gemma4_vllm.py`, `modal_gemma4_vllm_snapshot.py`, `modal_granite_server.py`, `modal_granite_vllm_server.py`, `modal_granite_throughput.py`, `modal_qwen3_27b_bench.py`, `modal_qwen3_27b_snapshot.py`, `train_legalbert_modal.py`; each checked first through the graph for a caller, a test, a live doc or a consumer repo, and the final list shown before deleting; the project graph rebuilt after | no secret literal in any remaining Modal script (the MD-2 guard run over `scripts/modal_*.py`); the retired scripts gone and nothing live names them (doc-reference test); ADRs and archive keep their history; the graph rebuilt | done (2026-12-05: all 13 candidates checked first: no code caller in the project graph; with all 13 moved out the doc-reference test passed and the suite collected; no mention in RuleWright or TexWright; 6 ADR/spec/archive files keep their history; the list shown to the user and approved, then deleted. The three `ROOT_PW` literals were in retired scripts, so no Modal script holds a secret now (the guards over `scripts/*modal*.py`: the one left, the model-server template's symlink, is clean); nothing deploys ArcadeDB from them, so there was nothing to move to a Modal Secret. Full suite 3130 passed; project graph rebuilt, 0 nodes left from the retired scripts) |

Order: MD-1 first (all three recipes build on it); then the web app (MD-2, MD-3), which has a waiting consumer and
the most material; then the job (MD-4, MD-5); then the model server (MD-6, MD-7); MD-8 after MD-7, once every template that replaces a script exists.

## Questions

Decided (user, 2026-12-05):

1. **The live model for MD-7**: a small 4B or 8B instruct model that fits an L4. Qwen's locked A100 setup is
   proven by MD-6's identical-settings test; a live A100 run is not part of the plan.
2. **The skill's name**: `deploying-on-modal-for-engine-products`. TexWright's own `deploying-on-modal` is not
   renamed or trimmed because of ours.
3. **MD-8**: move the password AND retire the one-off scripts, so they stop cluttering searches and grounding.
