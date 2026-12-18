# ADR-0165: The engine-wide default is `deepseek-flash`, the newest DeepSeek Flash on OpenRouter

**Status:** accepted · **Date:** 2026-12-18 · **Task:** PS-99 · **Amends:** ADR-0100 (which profile `_PRODUCT_LLM`
names) · **Related:** ADR-0039, ADR-0110, ADR-0125, issue 0020

## Context

Every role defaulted to `qwen3.8-27b-modal-or` (Qwen3.8-27B through OpenRouter, ADR-0100). DeepSeek released V4.1
Flash 1214 on 2026-12-14, and OpenRouter's alias `~deepseek/deepseek-flash-latest` follows each new Flash release. We
want the default to be the newest DeepSeek Flash without editing code at each release, and Qwen kept for when we
need it.

## Decision

1. **A named profile, `deepseek-flash`**, reaches the alias (`backend="openrouter"`,
   `served_model_id="~deepseek/deepseek-flash-latest"`). Selecting the name always reaches the newest Flash.
2. **`_PRODUCT_LLM` is `deepseek-flash`**, so every role defaults to it, vision included (the alias takes images).
   Qwen stays registered: `RAG_MODEL_ALL=qwen3.8-27b-modal-or`, a per-role `RAG_MODEL_<ROLE>` or
   `EngineConfig.models` switches back.
3. **Its driving flags are those of DeepSeek V4.1 Flash**: throughput routing, reasoning off on the free-text path
   (issue 0020), and for agents the settings the Qwen default carried (reasoning on an agent turn, a forced tool
   choice, all four code modes), each confirmed by the live harness tests on the new default.
4. **Each call records the model that served it** (`ModelUsage.served_models`, from the response's `model_name`), so
   a score that moves can be traced to an alias that moved.

5. **Every model-call path traces when tracing is on.** A harness run is traced whether or not the caller passed
   `settings` (the recorder was attached only when it did); a turn that called tools records its calls, not an empty
   output; decision-model calls and vision OCR emit generations. Hermetic tests switch tracing off.

## Found on the way (live, 2026-12-18)

- Two live harness tests failed on DeepSeek and passed on Qwen because the fabric test product contradicted itself:
  its worker's report had no field for mills, and "find the compositions" read as fibre content no tool returns.
  Fixed in the fixture; neither the engine nor the profile was at fault. Forcing tools off and agent reasoning off
  were measured and rejected (no change; worse).
- The `rlm` worker was right in 5 of 7 runs; both failures predate the tracing fix, so the next one is diagnosable
  from its trace.

## Consequences

- A new DeepSeek Flash release becomes the default with no engine change; a score can change with it. An eval that
  must not move pins the dated id (`deepseek/deepseek-v4.1-flash-1214`).
- A product that relied on the default without naming a model now runs on DeepSeek; the 0.25.0 migration guide says
  so. ADR-0110's self-hosted Qwen on Modal is unchanged and selectable.
