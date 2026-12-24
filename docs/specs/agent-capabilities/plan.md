# Agent capabilities (PS-33): an `agent` capability kind that can act by writing code

**Status:** COMPLETE 2026-12-07 (approved with the `worker` entry, then the code-acting modes and sandbox profiles) ·
**Date:** 2026-12-07 · **Amends:** ADR-0041 (the kind rubric), ADR-0156 (the invokable kinds) · **Builds on:**
ADR-0159 (the harness behind one door), ADR-0160 (the chat-manager talks and delegates) · **Decided in:** ADR-0161
(code-acting modes and sandbox profiles)

## Why

A product's agent can be driven today through its `AgentDoor`, from MCP or a route. It cannot be **registered under
a capability name, discovered in the catalog and ARD, and invoked by name** the way a subgraph or model is, and no
tier of the harness can act by writing code: PS-84 removed the only interpreter the harness had. This workstream gives
an agent a typed boundary, makes it a capability, and makes the code-acting modes the literature measures (CodeAct,
programmatic tool calling, RLM) first-class settings of it, alongside the plain tool-calling agent.

## What exists, and the constraints

- `rag_wright.api.invoke`: `ainvoke_subgraph`, `invoke_model`, `ainvoke_model`. Each validates against the catalog,
  resolves `impl_ref` lazily, binds the workspace's models and opens a trace span.
- `rag_wright.harness.AgentDoor`: `ask` / `answer` / `read`, the entry tier set by configuration, a paused run's
  `Pending` and a `RunOutcome`.
- Code-acting in the installed stack (deepagents 0.7.15, langchain-quickjs 0.3.2, modal 1.5.3):
  - `langchain_quickjs.CodeInterpreterMiddleware`: an `eval` tool running JavaScript in QuickJS, in-process and
    capability-free; `ptc=[...]` exposes tools as `await tools.<name>()`, `task()` dispatches subagents. The engine's
    RLM (`skills/rlm/agent.py`) is built on it.
  - Deep Agents' `SandboxBackendProtocol` adds an `execute` tool on a sandbox backend; Modal, E2B and others are
    documented as separate packages, none installed.
  - **No Python code can call the agent's tools**: programmatic tool calling is JavaScript-only (QuickJS) or
    Anthropic-server-only, which breaks the model-neutral rule.
- **Constraints:** `rag_wright.api` may not import `rag_wright.harness`, so the invoker speaks to a door-like protocol.
  PS-84 stays true: code may call only the tools of the tier that holds it, never another tier's.

## Decisions

0. **An agent capability is a door; its configured `entry` is its shape**: `worker` (one named worker run as the whole
   agent), `orchestrator` (planning plus workers; **the default for a capability**) or `chat_manager` (the whole
   assistant, for a capability meant to carry a conversation). **Harnesses nest**: a worker may invoke another agent
   capability by name, and that one runs its own orchestrator and workers. The child's pause passes up as a suspended
   result, the parent's remaining limits pass down, the child runs under the parent's scope and on a thread keyed
   under the parent's run, and a depth cap refuses a cycle.
1. **A new kind, `agent`**: more than one model call **and the chaining is the model's own** (a `subgraph` chains
   deterministically). A callable kind with `response_bounds`.
2. **The manifest declares the boundary**: input and output contracts (Pydantic, by `impl_ref`), whether the agent may
   pause, its degrade value, its entry, its code-acting mode and its sandbox profile. `impl_ref` resolves to a factory
   `(resources) -> door-like object`.
3. **`ainvoke_agent(name, inputs, *, resources, run_id=None, answer=None) -> AgentResult`** on `rag_wright.api`:
   typed input in, the output contract out (the graceful-degrade rule when it is not produced), **done** or
   **suspended**, resumed with `run_id` and `answer`.
4. **Limits pass down nested agents**: deadline, cost budget, depth, and sandbox seconds, carried by the invoker.
   Going over is a `RunOutcome`, not an exception.
5. **Code-acting is a setting, not an engine per mode** (ADR-0161). Two independent axes:
   - **What the code reaches**: the holding tier's own tools (programmatic tool calling), `task()` for subagents, a
     sub-model call (`llm_query`, metered through the model-profile seam), the context as data, files in and out.
   - **Where it runs**: `quickjs` (in-process, capability-free, JavaScript) or a **sandbox profile** (Python and any
     libraries, isolated).
   - **Presets**: `react` (the default: tools one call per turn, no interpreter), `ptc`, `codeact`, `rlm`.
   - **Gated by model**: a model profile states the modes its model may use; a mode a model may not use falls back to
     `react`, logged.
   - **Calls made from code are the harness's calls**: scope-bound, recorded (`WhatTheRunCalled`), held to the run's
     budget and a per-program call cap, and cited, though their results never enter the model's context.
6. **Sandbox profiles**, registered by name like model profiles; a worker or agent capability names only the profile:
   - `provider` (`modal` first; `daytona` next, in place of `e2b` (decided 2026-12-07); a local Docker backend for development), `image` (built once from a
     **Dockerfile per profile**, the one definition every provider builds; published under a tag never overwritten),
     `cpu`, `memory`, **`gpu`**, `network` (blocked by default, or a domain allowlist), `timeout`, `idle_timeout`,
     `lifetime` (per call, per run or per thread), `inputs` and `outputs`.
   - **Outputs**: `host_copy` by default (the sandbox writes `/outputs`; the harness copies them to the product's store
     with the product's own credentials, so no secret enters the sandbox) or `mount(...)` (a GCS or S3 bucket mounted
     with a key scoped to one tenant's prefix, read-only where it can be, short-lived where the cloud allows, carried
     as a provider secret made from the product's `.env`).
   - **Provider capabilities are checked when a profile is registered**: a GPU, a snapshot or a bucket mount the
     provider cannot give is refused then, not mid-run.
   - **The engine ships the mechanism** (the profile type, the registry, the backend protocol, the adapters, the tool
     bridge); **the product ships its profiles and images** (Blender, its own helper libraries).
7. **The Python tool bridge**: sandboxed Python imports a small `tools` module whose functions send each call over the
   standard input and output of a process the harness started in the sandbox; the host runs the real tool under the
   run's scope, records and counts it, and returns the result. Portable across providers; no network, no secrets.
8. **Sandboxes are run resources**: one per run's scope, never shared across tenants, tagged with the run; terminated
   on every exit path; their seconds recorded in what the run spent; concurrent sandboxes capped (Modal: 10
   containers); kept alive to `idle_timeout` or snapshotted across a person's answer, and restored on resume.
9. **Discovery and serving**: an agent's card in ARD with its own media type; agent capabilities served over MCP
   through the door tools (`ask`, `answer`, `status`), long runs through MCP-3's progress and background runs.
10. **A worked example and an eval** on public data, with gates on the output contract and on behaviour classes.

## The scenarios the design was checked against

| Scenario | Mode and runtime | What it exercises |
|---|---|---|
| A worker with tools, skills and a prompt answers a question | `react` | the baseline; contracts at the boundary |
| "Compare 40 swatches against a standard": one program loops reads, filters, returns failures | `ptc`, QuickJS | bridged calls recorded, budgeted and cited; nothing enters the context but the result |
| The same in Python with pandas | `ptc`, Modal profile | the Python tool bridge; no network, no secrets |
| "Render a 5-second turntable" with Blender, on a GPU | `codeact`, Modal profile `blender-*` | images, inputs and outputs to the product's store, X/N progress, a background run, timeout as an outcome, a question mid-render (idle or snapshot, then resume) |
| "Across 3,000 lab reports, which tests fail most by mill?" | `rlm`, QuickJS or Modal | the context as data, bridged `llm_query` metered and batched, a depth cap |
| A worker invokes another agent capability that has its own orchestrator and workers | any, nested | suspended results up, limits down, scope and thread under the parent, cycle refused |

## Tasks (one at a time, each with its gate)

| Id | Task | Verify |
|---|---|---|
| CM-1 | The chat-manager holds no product tool and talks, asks, delegates and relays (ADR-0160). Done 2026-12-07. | `tests/harness/test_harness_chat_only.py`; live three-tier run. |
| AG-C1 | (done 2026-12-07) The code-acting setting (`react`, `ptc`, `codeact`, `rlm` over the two axes) on `worker_spec` and the door; the QuickJS runtime for `ptc` and `codeact`; bridged calls scope-bound, recorded, budgeted, capped and cited; model gating through the model profile. | Hermetic: bridged calls in the record and budget, another tier's tool unreachable, gating falls back; live: a `ptc` worker on a real model. |
| AG-C2 | (done 2026-12-07; outputs keyed by the run's tenant-scoped thread id; the live `BucketMount` test waits for a dedicated service account that can only create objects under one prefix of one bucket, held in a Modal secret) Sandbox profiles and the backend protocol; the Modal adapter (Dockerfile images, tags, GPU, network policy, lifetime, inputs and `host_copy` outputs, bucket mounts with scoped secrets, cost and concurrency, tenancy tags, idle and snapshot across a pause); refusal of what a provider cannot give. | Hermetic: a fake in-process backend (tests only), profile validation; live: a minimal image on Modal and one heavier library image, outputs landing in a bucket. |
| AG-C3 | (done 2026-12-07) The Python tool bridge: sandboxed Python calls the tier's tools through the host. | Hermetic over the fake backend; live: a Python `ptc` worker on Modal, no network, no secret in the sandbox. |
| AG-C4 | (done 2026-12-07) RLM as a mode in both runtimes: the context as data, bridged `llm_query` (metered, concurrent, depth-capped), X/N progress; the engine's RLM moved onto it; the ADR-0015 Q2 re-check on deepagents 0.7.15. | Hermetic; live on a long input against the plain-agent baseline. |
| AG-C5 | (done 2026-12-07) The Daytona adapter (in place of E2B), from the same Dockerfile, with its capabilities declared. | Live: the Modal live profiles on Daytona by `provider=` alone. |
| AG-1 | (done 2026-12-07) The `agent` kind: `EntryKind`, `CALLABLE_KINDS`, the media type, the manifest fields (contracts, pausing, degrade, entry, mode, sandbox profile), the rubric in ADR-0041, and the catalog guard. | Hermetic manifest tests; arch and doc guards. |
| AG-2 | (done 2026-12-07) The `worker` entry on `AgentDoor`, then `ainvoke_agent` and `AgentResult`: typed input, the output contract with the degrade rule, suspend and resume, with no harness import. | Hermetic; live: an agent capability invoked by name, paused and resumed. |
| AG-3 | (done 2026-12-07) Nesting: limits (deadline, budget, depth, sandbox seconds) down, suspended results up, the child's scope and thread under the parent, cycles refused; a worker invoking a whole-harness capability. | Hermetic nesting tests; live: two levels, the inner one a full harness. |
| AG-4 | (done 2026-12-07) Discovery and serving: ARD publication of an agent card; agent capabilities over MCP through the door tools. | Publish to a temporary root; MCP client tests. |
| AG-5 | (done 2026-12-07; the eval's asks-back gate failed by rounding in one repeat, recorded as AG-5a, fixed 2026-12-25) The worked example on public data, its eval, and the docs and skills. | Eval live with X/N progress; doc and skill guards. |

## Open questions

1. **The ARD media type for an agent**: grounded against the ARD spec in AG-1: `application/agent-card+json`, v0.91's
   generic Agent Card (an A2A card would claim a protocol our agents do not serve).
2. **Which Daytona features exist** (GPU, snapshots, bucket mounts): checked against its SDK in AG-C5: GPU and
   snapshots yes, bucket mounts no.
