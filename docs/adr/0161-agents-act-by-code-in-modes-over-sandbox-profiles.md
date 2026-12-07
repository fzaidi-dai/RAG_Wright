# ADR-0161: Agents may act by writing code, in modes over named sandbox profiles

**Status:** accepted · **Date:** 2026-12-07 · **Related:** ADR-0160 (the chat-manager talks and delegates), PS-84 (the
orchestrator calls no operation), ADR-0015/0017 (the RLM agent), ADR-0024 (parallelism in Python, not the
interpreter), ADR-0149 (deploying on Modal) · **Plan:** `docs/specs/agent-capabilities/plan.md`

## Context

The literature measures agents that act by code rather than one JSON tool call per turn:

- **CodeAct**: up to 20% higher success across 17 models (Wang et al., 2024).
- **Programmatic tool calling**: the model's code calls tools and only what it prints returns. Anthropic reports 37%
  fewer tokens on research tasks, and 98.7% fewer in one MCP example.
- **RLM**: the input held as data in a REPL with a recursive sub-model call. It handles 10M+ token inputs; on
  OOLONG-Pairs, F1 goes from under 0.1% to 58% (Zhang, Kraska, Khattab, 2025).

The same sources warn about three things: weak coding models do worse, RLM's cost has a long tail, and model code must
never run in the host process unless the runtime there is capability-free.

The engine's RLM already runs on QuickJS (`langchain_quickjs`, in-process, with `tools.*` and `task()`). The harness
has no code mode, since PS-84 removed its interpreter because code bypassed the workers. No Python code can call an
agent's tools in the installed stack.

## Decision

1. **Code-acting is one setting with two axes, not an engine per mode.**
   - *What the code reaches*: the holding tier's own tools, `task()`, a metered sub-model call (`llm_query`), the
     context as data, and files.
   - *Where it runs*: `quickjs` (in-process, capability-free, JavaScript) or a named sandbox profile (Python, any
     libraries, isolated).
   - The presets are `react` (the default), `ptc`, `codeact` and `rlm`.
   - A model profile states which modes its model may use; any other mode falls back to `react`.
2. **Code calls only its own tier's tools.** That keeps PS-84 true.
   - Every call made from code is the harness's: scope-bound, recorded, held to the run's budget and a per-program
     cap, and cited.
3. **Sandbox profiles are registered by name**, and a worker or agent capability names only the profile. A profile
   carries:
   - its provider and an image built from one Dockerfile, published under a tag that is never overwritten;
   - CPU, memory and GPU;
   - network blocked by default, or a domain allowlist;
   - timeouts and a lifetime;
   - inputs, and outputs (`host_copy` by default, or a tenant-scoped bucket mount).
   A profile asking for something its provider cannot give is refused when it is registered.
4. **The engine owns a sandbox backend protocol with one adapter per provider**: Modal first, then Daytona (in place of
   E2B, 2026-12-07, AG-C5), with a local Docker backend for development. Because a profile names its provider, switching provider is configuration.
5. **No secret enters a sandbox by default.**
   - Outputs are copied to the product's store host-side, with the product's own credentials.
   - A bucket mount carries only a prefix-scoped, short-lived key, made from the product's `.env` into a provider
     secret.
6. **Python reaches the tools through a bridge.** The bridge runs over the standard input and output of a process the
   harness started in the sandbox, so it is portable, and it needs no network.
7. **Sandboxes are run resources**:
   - one per scope, never shared across tenants;
   - terminated on every exit path;
   - their seconds recorded in what the run spent;
   - concurrent sandboxes capped;
   - kept alive or snapshotted across a person's answer.

## Consequences

- An agent capability's manifest declares its mode and sandbox profile, so ARD shows what it needs to run.
- The engine ships the mechanism; a product ships its images (Blender, its own libraries) and its profiles.
- New dependencies go in only when their task needs them: the Modal adapter uses `modal` (already present); Daytona's
  SDK (`daytona`, with its `v0-sdk` extra) arrived with AG-C5 as the `daytona` extra.
- In-process `exec()` of model code is never used outside the hermetic tests' fake backend.
- `langchain-sandbox` (Pyodide) is not adopted: it was archived in January 2026.
