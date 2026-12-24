# tasks.md: RAG_Wright live ledger

The short, live view of the engine's work. Each workstream keeps its own plan and ledger under `docs/specs/<name>/`;
this file lists where the work is now and what is still open. The full task history from July to December 2026
(T1-T59, the CU, CLS, DEON, ING, PS, EV and other series) is archived at
`docs/archive/misc/tasks-ledger-2026-07-to-2026-12.md`, and the original phased plan at
`docs/archive/misc/plan-v0.1.md`.

## Now

- **Active workstream:** none; agree the next one first.
- **Last:** evals from failed runs, `docs/specs/agent-run-evals/plan.md`, COMPLETE 2026-12-25: an answer judged wrong
  becomes a test case. EF-1 (collect them from the runs' records), EF-2 (turn them into cases), EF-3 (run the agent on
  them), EF-4 (compare before and after a fix) and EF-5 (live proof and docs) done. Then PS-113, PS-114 and PS-115, below.
  For the migration notes: secrets are taken out of Langfuse traces, and a step that fails sends its error's text without
  its stack; a worker's interpreter or sandbox closes when its run pauses, so variables do not outlive a pause.
- **Before it:** ATIF trajectories, `docs/specs/atif/plan.md` (ADR-0169), approved 2026-12-24: every agent run
  leaves a full standard record for later work (faults, improving the harness, evals). AT-1 (the recorder, off until
  `RAG_TRAJECTORY_DIR` names a folder) done 2026-12-24; AT-2 (one linked file for a
  run, however often it is resumed) done 2026-12-24; AT-3a (redaction, tenant and consent, the storage interface)
  done 2026-12-24; AT-3b (the PostgreSQL store) done 2026-12-24; AT-4
  (verdicts, Harbor) done 2026-12-24. Workstream COMPLETE. For the migration notes: the
  engine now needs Pydantic 2.14 or later, a streamed run closes a model call cancelled at its very end in Langfuse, and
  Langfuse shows the model calls an RLM worker's programs make.
- **Before it:** worker patterns, `docs/specs/worker-patterns/plan.md`, approved 2026-12-23: a worker declares how
  its attempts are arranged (route, cheap-first, later votes). Model routing builds on it. WP-1 (budget calls counted when they start) WP-1b (the same for an agent used
  as a tool) and WP-1c (a run stopped by a per-invocation cap is `partial`, not `complete`: for the next release's
  migration notes) done 2026-12-23; WP-2 (the `pattern` setting, with Route) done 2026-12-24; WP-3 (members in Langfuse and in the run events, with each dispatch's record) done 2026-12-24; for the migration
  notes: an agent run is now one Langfuse trace, not one per model call, and a nested agent's calls are no longer
  recorded twice. MR-1 (model profiles with prices, context and input kinds; cached tokens) done 2026-12-24, on
  profiles of its own (`deepseek-v4.1-flash`, `qwen4-35b`, `gemini-4-neon`; renamed from their `mr_test-` names
  2026-12-24) so that none in use changes. For the
  migration notes: cached input is counted, and in Langfuse `input` leaves it out (`input_cached_tokens`). MR-2 (can
  Gemini finish from a brief: yes, `docs/specs/model-routing/handover.md`) done 2026-12-24. WP-4 (Cascade: a cheap member first, one move up) done 2026-12-24. WP-5 (ADR-0167, `docs/harness.md`, the harness skill, `examples/worker_patterns.py`) done 2026-12-24. WP-4b (a cascade whose first member is a `Route`) done 2026-12-24. MR-6 (`RoutePolicy`: a route's choice by kind of task, checked in code; and a `Route` worker's answer from a person goes to the member that asked) done 2026-12-24. MR-7 (spend caps for the deployment and each tenant, ADR-0168) done 2026-12-24. MR-5 (the full benchmark runs) is parked 2026-12-24. MR-3 (benchmark runners, `eval/model_routing/`) done 2026-12-24; MR-4 (the pilot, `docs/specs/model-routing/pilot.md`, and its skill `running-model-routing-benchmarks`) done 2026-12-24; PS-109 and PS-110 done 2026-12-24. Each was approved on its own; the rest of `docs/specs/model-routing/plan.md` is still proposed.
- **Last workstream:** chat views, `docs/specs/chat-views/plan.md` (ADR-0166), CV-1 to CV-7 COMPLETE 2026-12-18:
  MCP App views in a product's own chat, MCP servers as worker tools, every capability kind served over MCP. Live on
  deepseek-flash and in Chrome. TexWright's note: `docs/specs/public-surface/texwright-chat-views.md`.
- **Earlier workstream:** MCP Apps, `docs/specs/mcp-apps/plan.md` (ADR-0164): views on the tools a product serves over
  MCP (`HtmlView`, `PrefabView` with the `rag-wright[apps]` extra, `add_views`, `views=` on the builders), the engine's
  run view for the agent (`build_agent_mcp(view=True)`), the `building-an-mcp-app` skill and `examples/mcp_app.py`.
  MA-0 to MA-5 COMPLETE 2026-12-17, live in MCPJam and in claude.ai behind OAuth.
- **Earlier workstream:** MCP credits, `docs/specs/mcp-credits/plan.md` (ADR-0162): metered capabilities over MCP,
  charged from prepaid credits the tenant buys on the product's portal. CR-1 to CR-9 (metering, tenancy, prices, ledger, paywall, Stripe purchases, long runs on the direct server, an MCP front for a remote backend, the paid desk example) COMPLETE 2026-12-09; 0.23.0 waits for TexWright to migrate.
- **Last release:** `rag-wright` 0.24.0 (2026-12-17, PR #33; migration guide `docs/specs/public-surface/migration-0.24.0.md`); TexWright adopts and tests against it. Release only when asked (`docs/releasing.md`).
- **Earlier workstream:** harness over MCP, `docs/specs/harness-mcp/plan.md`, COMPLETE 2026-12-07 (ADR-0159): one door
  with the entry tier by configuration, the agent served over MCP (questions inline or returned; long runs as
  progress, MCP tasks or background runs with liveness on Valkey) the product's operations as typed MCP tools,
  and OAuth 2.1 by configuration for Claude and ChatGPT (MCP-5).
- **Earlier workstream:** agent capabilities (PS-33), `docs/specs/agent-capabilities/plan.md`, COMPLETE 2026-12-07
  (ADR-0160, ADR-0161): the chat-manager made chat-only (CM-1); code-acting modes (`react`, `ptc`, `codeact`, `rlm`)
  in QuickJS and in sandbox profiles on Modal and Daytona with a Python tool bridge (AG-C1 to AG-C5); the `agent`
  capability kind, invoked by name, nested, published to ARD and served over MCP (AG-1 to AG-4); the worked example
  on public data and its eval (AG-5).
- **Before it:** engine slimming, `docs/specs/engine-slimming/plan.md`, COMPLETE 2026-12-06 (findings in its
  `grounding-ledger.md`).

## Open items

| Id | What | Owner | Where it is tracked |
|---|---|---|---|
| CV-1..7 | Chat views: MCP App views inside a product's own chat (views on the agent's tools, a `view` run event, the host's server calls on `AgentDoor`, a reference host), MCP servers as a tool surface, and every capability kind servable over MCP | engine | done 2026-12-18 (`docs/specs/chat-views/plan.md`; TexWright note `docs/specs/public-surface/texwright-chat-views.md`) |
| PS-99 | The engine-wide default becomes `deepseek-flash` (OpenRouter's `~deepseek/deepseek-flash-latest`, ADR-0165); each call records the release that served it (`served_models`); every model-call path traces (harness runs started without settings, tool-call turns, decisions, OCR); the fabric test product's contradictory wording fixed (live: CM-1 3 of 3, two levels passing; `rlm` 5 of 7; plate desk eval passed, $0.26) | engine | done 2026-12-18 |
| PS-100 | TexWright's request `2026-12-19-a-recording-cannot-tell-a-refusal-from-a-result` (A): the recording keeps a tool result's `status` when not `success`, and `reached_elsewhere_after_a_refusal(asking=)` detects a run that called other tools after a refusal (live on deepseek-flash: the thrash reproduced, 17 calls flagged, $0.021) | engine | done 2026-12-19 |
| PS-101 | TexWright's request (B): `guessed_identifiers` checks a list argument element by element, so an honest bulk call is no longer reported (live on deepseek-flash: a model's `['3015','3016']` call clean) | engine | done 2026-12-19 |
| PS-102 | TexWright's request `2026-12-19-grading-cannot-be-replayed-or-asked-cheaply` (1): `Grading(on_recording=)` hands back each graded tier's recording and messages as JSON, and `regrade(saved, rules=, threshold=, decision_model=)` grades it again on the live path (ADR-0139 amendment; live: a deepseek-flash turn stored and regraded with one jev-1.14 call each, $0.021) | engine | done 2026-12-19 |
| PS-103 | TexWright's request (2): the decision model's grading state gets its own bound, 6 turns x 500 characters and the answer's first 20 sentences, not the LLM grader's 30 x 4,000 and the whole answer (ADR-0139 amendment). Gold set committed (`tests/harness/data/grading_gold.json`, 28 cases); measured with `regrade`, 168 jev-1.14 calls: settled 64/84 vs 60/84, none wrong, state a tenth the size. Still unsettled in both arms: TexWright's `dispatch-an-advice-question` and the pass cases of `decline-on-scope` (conditional parts) | engine | done 2026-12-19 |
| PS-104 | TexWright's request `2026-12-20-grade-a-tier-one-rule-per-decider-call-in-parallel` (amended): `Grading(rules_per_call=N)` and `regrade(rules_per_call=)` group a tier's judgement rules into gathered decider calls (default: all in one); the LLM grader judges only unsettled rules; per-criterion `graded_by` (ADR-0139 amendment). Live: 2 calls per rule vs 1 together, both rules settled by jev | engine | done 2026-12-20 |
| PS-105 | TexWright's follow-up to PS-104: `regrade` returns a failed grading as a `GRADER_ERROR` verdict under the pass deadline, as the live path reports it (`GradeThisTier._verdict`), so one failure does not end a sweep | engine | done 2026-12-20 |
| PS-106 | TexWright's note (2026-12-20): `served_models` recorded a streamed agent turn's model doubled (`"<id><id>"`, chunks' `model_name` joined on merge); `_AgentCallMeter` takes it off the first streamed chunk. Migration guide 0.25.0: pin a dated build for a tuned gold set. Live: one streamed deepseek-flash call recorded `-1214` once (doubled on the old code) | engine | done 2026-12-20 |
| PS-107 | TexWright's request `2026-12-21-worker-operations-counts-a-served-tool-as-held-by-its-name`: `_worker_operations` (`harness/tiers.py`) compares built tools by bare name, so an exposed served operation (`server.tool`) counts as held when an in-process tool shares its name, and `refuse_unworked` passes it. Derive held-ness per exposed name (`CombinedSurface`/`McpToolSurface` tag each built tool with the exposed name it came from); name or refuse a served tool whose model-facing name clashes with another surface's; add `only=` on the consuming side (`McpToolSurface.connect(..., only=...)`), which the fix makes necessary to consume some of a server's tools. Shipped: `EXPOSED_AS` tool metadata, a worker holding two tools of one name refused, `connect(only=)` (unknown names refused). Verified: hermetic reproduction (served + in-process namesake), narrowing test, live against a loopback MCP server | engine | done 2026-12-21 |
| PS-108 | TexWright's request `2026-12-21-a-worker-entry-that-reported-reads-as-partial`: (1) `outcome_of` (`harness/runs.py`) reads COMPLETE only from a prose answer, so `AgentDoor(entry="worker")` whose worker reported `done` reads PARTIAL; read the worker's report (`structured_response` / the report tool) as COMPLETE on `done`, and decide what `blocked` reads as (open question). (2) a product's `WorkerReport` subclass is checkpointed as an unregistered pydantic type, which LangGraph warns it will block (`LANGGRAPH_STRICT_MSGPACK`); keep the report in state as data, or register the definition's report types via `JsonPlusSerializer(allowed_msgpack_modules=...)` on the door's saver (a product-supplied checkpointer is the case to design for). Shipped: a run ending on its report is COMPLETE, `blocked` included (no interrupt to resume); the report must be the last word; the worker entry names its report types via `checkpointer.with_allowlist`; the door's own saver is strict. Verified: hermetic worker-entry run reads COMPLETE, a strict-msgpack run passes, live worker entry | engine | done 2026-12-21 |
| PS-109 | A worker loads the question-matching embedding model (BGE-M3) even when no tool uses it: `workers.py` and `tiers.py` pass `question_encoder()` to `RememberWhatWasCalled` whatever `question_argument` says. Seen in MR-3: a few seconds and the model's memory in every process. Load it only when a tool has a `question_argument`. Accepted when a worker with none never builds the encoder, and one with it still matches a reworded question. Built 2026-12-24: a worker looks at its own tools, a tier at the product's declaration; live, a worker with none saved 7 s and 0.9 GB | engine | done 2026-12-24 |
| PS-110 | One model call is abandoned after 60 s (`MODEL_ATTEMPT_DEADLINE_S`, `harness/models.py`) and made again, whatever the model. Seen in MR-4: long thinking passes it, the work is lost, and the provider may bill it. Proposed: let the model profile say how long one attempt may take, 60 s otherwise. Accepted when a profile with a longer limit is not abandoned at 60 s and the others are. Built 2026-12-24: `ModelProfile.agent_call_timeout_s`, read from each call's model; the socket and the turn's limit follow it | engine | done 2026-12-24 |
| PS-111 | The decision profile `jev-latest` answered 400 ("Model typesafe/jev-latest does not exist"): OpenRouter's aliases start with `~`, and the profile left it out since it was added (2026-10-05). Accepted when every registered decision model answers live without its fallback. Built 2026-12-24: the profile asks for `~typesafe/jev-latest` (Jev 1.16 that day), and falls back to `pplx-decider-v1.2` like the other Jev profiles | engine | done 2026-12-24 |
| PS-112 | `GoldSet` ignores a field it does not know: TexWright's `tests/evals/test_dossier_live.py` gave it `provenance`, which belongs to `GoldItem`, and its item was labelled `hand`, not `generated`, with no error. Proposed: the gold-set contracts reject unknown fields. Accepted when such a call raises an error naming the field, and gold imported from CSV, XLSX and JSONL still loads. A migration note, since a call that passes today would raise | engine | to do, after TexWright's fix |
| PS-113 | Langfuse at `verbose` is sent prompts and replies with any secret in them: put `harness/redaction.py` before it, as ATIF records have. Found in AT-3a. Accepted when a planted key reaches no Langfuse generation Built 2026-12-25 (`models/tracing.py`, `util/redaction.py`), wider than first carded: metadata and the text of an error were sent at `generations` too. Accepted when a planted key reaches nothing the engine sends Langfuse, at either level | engine | done 2026-12-25 |
| PS-114 | A `quickjs` program that reads many rows is slow, and far slower beside others: the interpreter copies a tool's result into the program cell by cell. Measured 2026-12-24 with a scripted model on 1,941 rows of 29 cells: 5.0 s alone and 164 s for five at once, against 0.4 s and 1.0 s when the same rows go in as one JSON text; `timeout_s=30` did not stop it. Proposed: hand a large result over as JSON and parse it inside the program, the program unchanged. Accepted when five such programs at once take under 5 s, programs get the same values, and the time limit covers the hand-over. Found in EF-5 Built 2026-12-25 (`rag_wright.harness.quickjs`): 1.2 s for five at once; live, five questions at once in 6.2 s, all right (16 calls, $0.0014) | engine | done 2026-12-25 |
| PS-115 | A QuickJS program stopped by its time limit after its first `await` is reported to the model as `Deadlock` ("did you forget to register a function as async"), not `Timeout`, so the model may look for the wrong fault; the library does this, before PS-114 too. Proposed: report it to `langchain_quickjs`, and until it is fixed there, have the harness name the time limit in that message. Accepted when a program looping after an `await` is told it ran out of time. Found in PS-114 Built 2026-12-25 in the harness (`harness/quickjs.py`); the report to the library's authors is drafted, not sent (`docs/specs/upstream-reports/`) | engine | done 2026-12-25 |
| PS-116 | A run that fails part-way with a code-writing QuickJS worker (its model raises, say) never closes that worker's interpreter: five such runs left five threads, each with its interpreter's memory, and the process could not exit. The library closes it only when the worker ends normally. There before PS-114. Proposed: the harness closes a worker's interpreter however its dispatch ends, a cancelled one included. Accepted when failed and cancelled runs leave no interpreter thread and the process exits, and a worker paused for a person still resumes. Found in the review of PS-113 to PS-115. Built 2026-12-25: a run closes whatever its workers opened (`harness/opened.py`), and each dispatch has its own interpreter (`harness/quickjs.py`). The same cause gave more, fixed with it: Python sandboxes leaked the same way, also when cancelled while starting; a worker run as the whole agent opened one sandbox a program and closed none; two dispatches of one QuickJS worker at once ended the run; a QuickJS program that paused found no tools on resume | engine | done 2026-12-25 |
| PS-117 | Two gaps between a sandbox and a person's answer. `keep_across_pause` does not hold through `AgentDoor`: the door builds the agent anew to resume, and the snapshot's id is kept in the old one, so the worker's next dispatch starts empty, where `docs/harness.md` says it loses nothing. And a Python program's tool that asks the person gets a `ToolError` instead of pausing the run. Proposed: the door carries the snapshot ids with the run's other records, and an asking tool's pause passes through the bridge. Accepted when a file written before the question is read after the answer, through the door, and a program that asks pauses and resumes. Found in PS-116 | engine | to do |
| AG-5a | The plate desk eval's asks-back gate failed by rounding in one repeat (4 of 6 asked back, against 67%; 6 of 6 in the other): make asking back on open questions repeatable (the measure is `tests/harness/test_agent_example_eval_live.py`) | engine | `docs/specs/agent-capabilities/plan.md` |
| ARD-091 | ARD v0.91 renamed the skill media type to `application/agent-skills+md`; the mirror still writes v0.9's `application/ai-skill+md` (found in AG-1) | engine | done 2026-12-16 |
| EV-7 | Human labels from a Langfuse annotation queue into a gold set, with an agreement report (optional) | engine | `docs/specs/evals/plan.md` |
| PS-33 | An `agent` capability kind for a harness compiled to a graph (ADR-0156); in progress as the agent-capabilities workstream | engine | `docs/specs/agent-capabilities/plan.md` |
| openai 3 | Support openai 3: port the loop-local async HTTP client to its httpx (bounded `<3` today, RX-3a) | engine | done 2026-12-16 |
| DOC-1 | One procedural guide for a product on the engine: `docs/domain-adaptation/README.md` rewritten as phases (goal, produces, skills in order, docs, gate) from spec to deploy and upgrades | engine | done 2026-12-13 |
| DOC-2 | Point the other sequences at DOC-1's guide (the `specifying-a-product-on-the-engine` step 6, `using-the-rag-wright-engine` §4, the starter playbook §3 and CLAUDE.md skill table) so the order lives in one place | engine | done 2026-12-13 |
| DOC-3 | A UI template for products: PARKED until TexWright and RuleWright share their front-end experience | engine | parked |
| `ontology_registry_derivation` | Derive an ontology for a domain that has none ready-made, from its corpus, database schemas and more (roadmap; SPEC FR-C.8) | engine | `SPEC.md` section 16 |

## Closed when the history was archived

These rows were still marked `todo` in the old ledgers; none is open work for the engine.

| Id | Why it is closed |
|---|---|
| PS-30 (parse in worker processes) | Done 2026-12-06: `IngestionTuning.parse_processes` (ADR-0158) |
| T30 (prefix and result caching) | Not built; it is open question 3 in `SPEC.md` |
| T31 (MCP skill surface) | Built differently: the generic capability-to-MCP adapter (ADR-0117) |
| T32 (end-to-end scenarios and per-source ablation) | Domain evaluation; it belongs to a product's evaluation set (ADR-0150) |
| T59 (reranker for the property tail) | The reranker is built (`BGEReranker`); the property tail was the contract pack's |
| EP-RT-4 (resumable ingestion) | Built by the LangGraph ingestion workstream (`aingest(checkpointer=, run_id=)`, ADR-0124) |
| EP-SEAM-1 to 3 | Product-side work, done in the products' repos |
| CIC-1b to 1e | Compliance classifiers; they moved with the reference pack (ADR-0150) |
