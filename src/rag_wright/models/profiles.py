"""Per-model profiles and role resolution for the model seam (T11).

A profile is keyed by model id and carries only what the seam needs to make a *structured-output*
call safely: the structured-output method (default `function_calling`, more broadly supported across
open models than `json_schema`) and an optional structured-only `extra_body`. The `extra_body` is
applied by the seam only to the forced structured call (for example to disable thinking on the
structured emit), leaving free-text and reasoning calls unaffected. Provider/model flags live here
in config and in a dated ADR, never in a capability or node call site (CLAUDE.md standing rule).

Which model serves a role is a config decision, not capability code: every role defaults to the one product
model (`_PRODUCT_LLM`), and the other registered models (DeepSeek, Qwen 3.7 Plus, Gemma 4, ...) are used only
when a workspace config, the environment or a caller names them (none is a default, PS-17).
The exact OpenRouter slug and the empirical structured profile (method + `extra_body`) for the
structured-reasoning model are confirmed against a live call at T12 and recorded in its ADR; each id
below is a documented default, overridable by env so the empirical slug needs no code change.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from contextvars import ContextVar
from enum import Enum
from typing import Any, Iterator, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

StructuredMethod = Literal["function_calling", "json_mode", "json_schema"]


class ModelPrice(BaseModel):
    """What a model is expected to cost, in US dollars per million tokens: the price its maker charges.

    For planning, never for what was spent: a call's real cost is the one its provider reports (`cost_usd`). One model
    can be sold at very different prices (DeepSeek V4.1 Flash: $0.01 to $0.90 for input over some 60 providers on
    2026-12-24), so this bounds a call only where the profile's routing carries it as a ceiling (OpenRouter's
    `provider.max_price`)."""

    model_config = ConfigDict(frozen=True)

    input: float
    output: float
    #: Input read from the provider's cache; `None` = no discount known, counted at the full price.
    cached_input: Optional[float] = None
    #: The day it was read, as an ISO date: prices change.
    as_of: str

    def cost(self, input_tokens: int, output_tokens: int, *, cached_input_tokens: int = 0) -> float:
        """A call of this size, in US dollars. `cached_input_tokens` are part of `input_tokens`."""
        cached = self.input if self.cached_input is None else self.cached_input
        return ((input_tokens - cached_input_tokens) * self.input + cached_input_tokens * cached
                + output_tokens * self.output) / 1_000_000


class ModelProfile(BaseModel):
    """How a given model id must be driven for a forced structured-output call."""

    # `model_id` sits in Pydantic's protected `model_` namespace; opt out (it is a plain field).
    model_config = ConfigDict(frozen=True, protected_namespaces=())

    model_id: str
    structured_method: StructuredMethod = "function_calling"
    # Marks a model that cannot do SERVER-SIDE grammar-constrained structured output (self-hosted Gemma 4 on
    # vLLM 0.26: json_schema/json_mode run away to max_model_len). Informational since ADR-0045: generation always
    # uses the CLIENT-SIDE free-text + tag-parse path (answer_generator.answer_model_for), so no code reads it.
    client_side_structured: bool = False
    # Applied by the seam only to the forced structured call, never to the base client.
    structured_extra_body: Optional[dict[str, Any]] = Field(default=None)
    # The free-text counterpart to `structured_extra_body`: applied by the seam to the FREE-TEXT generation path
    # (`astream_text` / the client-side tag-parse path), never to a forced structured call. A reasoning model must
    # have its reasoning EXPLICITLY set on this path too -- leaving it unset falls to the provider default, which
    # for qwen3.8 on the streaming path is inconsistent (intermittently returns reasoning-only / empty content).
    # `structured_extra_body` does not reach here (it binds only to `with_structured_output`), so this is a separate
    # slot; it also lets the free-text extraction use a DIFFERENT reasoning setting than the forced-structured judge.
    text_extra_body: Optional[dict[str, Any]] = Field(default=None)
    # PS-36: the agent-turn counterpart: applied by the seam to an agent's chat model (`build_agent_model`), whose
    # turns decide which tool to call, so a product names no vendor's reasoning flag in code. None = base body only.
    agent_extra_body: Optional[dict[str, Any]] = Field(default=None)
    # HD-9 (ADR-0146): whether an agent turn honours a FORCED tool choice (`tool_choice` naming one tool), so the
    # harness's router can force the one tool it chose. Measured per model, never assumed: False = the router offers
    # the tool alone without forcing it.
    forced_tool_choice: bool = False
    # PS-110: how long one agent call to this model may take, in seconds, before the harness abandons it and makes it
    # again; None = the harness's own limit (60 s). For a model whose long thinking passes that: an abandoned call's work
    # is lost, and its provider may bill it. The turn's limit grows with it, so its retries still have room.
    agent_call_timeout_s: Optional[float] = Field(default=None, gt=0)
    # AG-C1 (ADR-0161): the ways an agent on this model may act -- "react" (tools, one call a turn), "ptc" and
    # "codeact" (writing code that calls its tools), "rlm" (codeact with a sub-model call from code). Measured per model, never assumed: a model that codes poorly does
    # worse acting by code, so a mode not listed here falls back to "react".
    code_modes: frozenset[str] = frozenset({"react"})
    # PS-22: the default `max_tokens` for a forced structured call (a caller's own `max_tokens` wins). A thinking
    # model can loop in its reasoning; the cap ends that at `finish_reason=length`, a parse failure the seam's
    # bounded retry handles, instead of running into the wall-clock deadline. None = no cap.
    structured_max_tokens: Optional[int] = None
    # Applied by the seam to the BASE client (every call to this model). Carries request-level provider
    # routing (e.g. OpenRouter `{"provider": {"sort": "throughput"}}`) -- a provider flag, so it lives in
    # config + a dated ADR, never in node/agent code (ADR-0027). Grounded: `extra_body` is a real
    # `BaseChatOpenAI` field for exactly this purpose.
    extra_body: Optional[dict[str, Any]] = Field(default=None)

    # ADR-0100: the profile also carries HOW to REACH the model, so a model STRING fully describes both the
    # model and its access -- the engine builds the client from this, and callers only need the string. A string
    # can pin a backend (mix OpenRouter + self-hosted vLLM/Modal by using different strings), or leave `backend`
    # None to fall back to the global `RAG_SERVING` default (back-compat).
    backend: Optional[Literal["openrouter", "vllm", "ollama"]] = None  # None -> RAG_SERVING default
    # the id the backend actually expects (OpenRouter slug / vLLM `--served-model-name`), often != our string.
    served_model_id: Optional[str] = None  # default = model_id
    base_url: Optional[str] = None  # PS-19: an explicit endpoint (a deployed server's own); wins over base_url_env
    base_url_env: Optional[str] = None  # env var holding the base_url; default per backend (VLLM_BASE_URL, ...)
    api_key_env: Optional[str] = None   # env var holding the api key; default per backend (VLLM_API_KEY, ...)
    # PS-21: the most requests the model's server batches at once (a deployed server's `max_num_seqs`, ADR-0110);
    # None = unknown (a provider-served model). Ingestion warns when its own fan-out can exceed it.
    max_concurrency: Optional[int] = None
    # MR-1: what choosing between models needs to know. None = unknown, which is never read as free or unlimited.
    price: Optional[ModelPrice] = None
    context_tokens: Optional[int] = None  # the longest prompt and answer together
    input_kinds: Optional[frozenset[str]] = None  # of "text", "image", "audio", "video", "file"

    def expected_cost(self, input_tokens: int, output_tokens: int, *, cached_input_tokens: int = 0) -> Optional[float]:
        """What a call of this size is expected to cost in US dollars, or `None` when the price is unknown.
        `cached_input_tokens` are part of `input_tokens`."""
        if self.price is None:
            return None
        return self.price.cost(input_tokens, output_tokens, cached_input_tokens=cached_input_tokens)


class ModelRole(str, Enum):
    """Which model does which job. The mapping to ids lives in config, not in capability code."""

    STRUCTURED_REASONING = "structured_reasoning"  # forced schema under reasoning: extraction, grading, synthesis
    STRUCTURED_REASONING_SECONDARY = "structured_reasoning_secondary"  # same call class, selectable fallback
    GENERAL = "general"  # reasoning, generation, vision-to-text, RLM; the local-deployment default
    SUMMARIZATION = "summarization"  # a smaller model for chunking and summarization (FR-I.6 tiering)
    # issue 0005: the ingest clause-function classifier as its OWN role, so it can run on a different model than
    # GENERAL (e.g. Gemma-4) without moving the other stages. Route (b) is CLIENT-SIDE tag-parse -> works on any
    # model. Defaults to the product LLM (unchanged behavior); set RAG_MODEL_FUNCTION_CLASSIFY to override.
    FUNCTION_CLASSIFY = "function_classify"
    # 0009-VLM: VLM-based OCR escalation for degraded scans (via docling ApiVlmOptions -> OpenRouter). Defaults to
    # the product LLM (Qwen3.8-27B is a vision model); set RAG_MODEL_VISION_OCR to swap the model.
    VISION_OCR = "vision_ocr"


# Default model ids per role, confirmed against the live OpenRouter catalog at T12 (ADR-0006).
# Overridable by env (`_ROLE_ENV`), so a later slug change stays config, not code.
DEFAULT_STRUCTURED_REASONING = "deepseek/deepseek-v4-pro"
DEFAULT_STRUCTURED_REASONING_SECONDARY = "qwen/qwen3.7-plus"
DEFAULT_SUMMARIZATION = "deepseek/deepseek-v4-flash"  # the smaller/faster DeepSeek (FR-I.6)

# MS1-2 (ADR-0039): every role defaults to ONE product model, `_PRODUCT_LLM` (ADR-0100; Qwen3.8-27b via OpenRouter
# for now, ADR-0125). Gemma/DeepSeek/Granite are not defaults but stay REGISTERED in `PROFILES` below, so a
# dev run can still select any of them via the `RAG_MODEL_*` / `RAG_MODEL_ALL` env overrides. The DEFAULT_*
# constants above are kept as those foundation-model profile keys + documented dev-override values.
# PS-22: the structured-output cap for a thinking model. Correct ContractNLI verdicts took up to ~7k tokens; a
# looping one runs on until stopped (2026-10-11 sampling A/B). Leaves room for the answer after the reasoning.
_THINKING_CAP = 8192
_PRODUCT_LLM = "deepseek-flash"  # engine-wide default (ADR-0165): the newest DeepSeek Flash via OpenRouter

_ROLE_ENV: dict[ModelRole, tuple[str, str]] = {
    ModelRole.STRUCTURED_REASONING: ("RAG_MODEL_STRUCTURED_REASONING", _PRODUCT_LLM),
    ModelRole.STRUCTURED_REASONING_SECONDARY: ("RAG_MODEL_STRUCTURED_REASONING_SECONDARY", _PRODUCT_LLM),
    ModelRole.GENERAL: ("RAG_MODEL_GENERAL", _PRODUCT_LLM),
    ModelRole.SUMMARIZATION: ("RAG_MODEL_SUMMARIZATION", _PRODUCT_LLM),
    ModelRole.FUNCTION_CLASSIFY: ("RAG_MODEL_FUNCTION_CLASSIFY", _PRODUCT_LLM),
    # 0009-VLM: OCR needs vision. The Gemma-4 default existed only because the old product LLM (Granite) was
    # text-only; Qwen3.8-27B accepts images, so ING-4c folds VISION_OCR into the one served model (ADR-0110).
    ModelRole.VISION_OCR: ("RAG_MODEL_VISION_OCR", _PRODUCT_LLM),
}

# Registered profiles keyed by model id. A model without an entry falls back to the safe default
# (function_calling, no extra_body) via `profile_for`, so no call site special-cases a model.
# Structured-output methods and extra bodies below are empirical, confirmed by a live forced-schema
# call at T12 and recorded in ADR-0006.
PROFILES: dict[str, ModelProfile] = {
    # DeepSeek V4 Pro honors the forced tool call while reasoning; no thinking-disable needed. Route by
    # THROUGHPUT so OpenRouter prefers the fastest provider over the cheapest (which throttled the bulk
    # property extraction, T58); keeps V4 Pro, model rule intact (ADR-0027).
    DEFAULT_STRUCTURED_REASONING: ModelProfile(
        model_id=DEFAULT_STRUCTURED_REASONING,
        extra_body={"provider": {"sort": "throughput"}},
    ),
    # Qwen 3.7 Plus rejects `tool_choice` object/required in thinking mode ("<400> ... does not
    # support being set to required or object in thinking mode"); disabling reasoning on the forced
    # structured call alone fixes it, leaving its free-text/reasoning calls untouched (ADR-0006).
    DEFAULT_STRUCTURED_REASONING_SECONDARY: ModelProfile(
        model_id=DEFAULT_STRUCTURED_REASONING_SECONDARY,
        structured_extra_body={"reasoning": {"enabled": False}},
    ),
    # Gemma 4, like Qwen, rejects/returns-None on forced structured output when its reasoning mode is on for
    # richer schemas (nullable fields): the CU-C1 NL->type emit returned None on every call until reasoning was
    # disabled on the forced structured call. Same fix as the secondary (structured-only, so free-text/reasoning
    # calls -- and the two-step reason node -- are untouched); simpler schemas (chunking _BoundaryList/_Summary)
    # verified still valid with it. Empirical, dated: CU-D2 / ADR-0032.
    "google/gemma-4-31b-it": ModelProfile(  # selectable through config only, never a default (PS-17)
        model_id="google/gemma-4-31b-it",
        structured_extra_body={"reasoning": {"enabled": False}},
    ),
    # DeepSeek V4 Flash does reasoning + structured output together, like V4 Pro (ADR-0006); no
    # thinking-disable needed. As a BULK extractor it routes
    # by THROUGHPUT too, to dodge the cheapest-provider throttle (ADR-0027).
    DEFAULT_SUMMARIZATION: ModelProfile(
        model_id=DEFAULT_SUMMARIZATION,
        extra_body={"provider": {"sort": "throughput"}},
    ),
    # DeepSeek V4.1 Flash (OD-4, 2026-12-10): about a third of V4 Pro's price; TexWright ran harness workers on it.
    # `text_extra_body` reasoning OFF (issue 0020): a reasoning model on the free-text / tag-parse streaming path
    # must have reasoning set EXPLICITLY -- unset, its reasoning can spend the whole answer budget and leave the
    # answer empty (measured on V4 Pro grounding: 47 of 139 candidates left unchecked at the 2,048-token default).
    "deepseek/deepseek-v4.1-flash": ModelProfile(
        model_id="deepseek/deepseek-v4.1-flash",
        extra_body={"provider": {"sort": "throughput"}},
        text_extra_body={"reasoning": {"enabled": False}},
    ),
    # The V4.1 Flash release of 2026-12-14 and OpenRouter's moving alias for the newest DeepSeek Flash (it resolved
    # to `-1214` on 2026-12-16), driven like V4.1 Flash (smoke-tested: forced structured, tag-parse, free text).
    # Pin the dated id for evals and production; the alias moves to the next release without notice.
    **{model_id: ModelProfile(
        model_id=model_id,
        extra_body={"provider": {"sort": "throughput"}},
        text_extra_body={"reasoning": {"enabled": False}},
    ) for model_id in ("deepseek/deepseek-v4.1-flash-1214", "~deepseek/deepseek-flash-latest")},
    # THE ENGINE-WIDE DEFAULT (`_PRODUCT_LLM` points here, ADR-0165, amending ADR-0100's Qwen default). A named
    # profile over OpenRouter's moving alias, so selecting `deepseek-flash` always reaches the newest DeepSeek Flash
    # (`-1214` on 2026-12-18). Text and images. Each call records the dated release it resolved to
    # (`ModelUsage.served_models`); pin the dated id instead for an eval that must not move.
    "deepseek-flash": ModelProfile(
        model_id="deepseek-flash", backend="openrouter", served_model_id="~deepseek/deepseek-flash-latest",
        extra_body={"provider": {"sort": "throughput"}},
        text_extra_body={"reasoning": {"enabled": False}},
        agent_extra_body={"reasoning": {"enabled": True}},  # PS-36: an agent turn reasons about its tool call
        forced_tool_choice=True,
        code_modes=frozenset({"react", "ptc", "codeact", "rlm"}),
    ),
    # MR-1: the models model routing is built and measured on, under names of their own so that no profile in use
    # changes with it. Selectable, never a default. Each is routed with its maker's price as a ceiling, so `price`
    # bounds what a call costs; `deepseek-flash` takes the fastest provider instead ($0.70 for input was paid on
    # 2026-12-24), and the ceiling makes the same model about 8 times cheaper and 2.6 times slower (12 calls each).
    # Forced tool choice: DeepSeek's is `deepseek-flash`'s measurement, the same release; the other two called a forced
    # tool 3 of 3 times on 2026-12-24, reasoning on, when the message asked for another.
    "mr_test-deepseek-flash": ModelProfile(
        model_id="mr_test-deepseek-flash", backend="openrouter", served_model_id="deepseek/deepseek-v4.1-flash-1214",
        extra_body={"provider": {"sort": "throughput", "max_price": {"prompt": 0.15, "completion": 0.60}}},
        text_extra_body={"reasoning": {"enabled": False}},
        agent_extra_body={"reasoning": {"enabled": True}},
        # 5 of 270 calls passed 60 s in the MR-4 pilot; 24,000 tokens at its slowest, 137 a second, take 175 s
        agent_call_timeout_s=180,
        forced_tool_choice=True,
        code_modes=frozenset({"react", "ptc", "codeact", "rlm"}),
        price=ModelPrice(input=0.15, output=0.60, cached_input=0.003, as_of="2026-12-24"),
        context_tokens=1_048_576, input_kinds=frozenset({"text", "image"}),
    ),
    "mr_test-qwen4-35b": ModelProfile(
        model_id="mr_test-qwen4-35b", backend="openrouter", served_model_id="qwen/qwen4-35b-a3b",
        extra_body={"provider": {"max_price": {"prompt": 0.06, "completion": 0.36}}},
        structured_extra_body={"reasoning": {"enabled": True}}, structured_max_tokens=_THINKING_CAP,
        text_extra_body={"reasoning": {"enabled": False}},
        agent_extra_body={"reasoning": {"enabled": True}},
        forced_tool_choice=True,
        price=ModelPrice(input=0.06, output=0.36, cached_input=0.003, as_of="2026-12-24"),
        context_tokens=1_000_000, input_kinds=frozenset({"text", "image", "video"}),
    ),
    "mr_test-gemini-4-neon": ModelProfile(
        model_id="mr_test-gemini-4-neon", backend="openrouter", served_model_id="google/gemini-4-neon",
        extra_body={"provider": {"max_price": {"prompt": 3.0, "completion": 15.0}}},
        structured_extra_body={"reasoning": {"enabled": True}}, structured_max_tokens=_THINKING_CAP,
        text_extra_body={"reasoning": {"effort": "low"}},  # it answers 400 when reasoning is turned off
        agent_extra_body={"reasoning": {"enabled": True}},
        forced_tool_choice=True,
        price=ModelPrice(input=3.0, output=15.0, cached_input=0.15, as_of="2026-12-24"),
        context_tokens=1_048_576, input_kinds=frozenset({"text", "image", "audio", "video", "file"}),
    ),
    # Gemma 4 26b-a4b takes the forced tool call cleanly (default function_calling, no extra_body);
    # 0 structured-output errors across the 20-clause bench (ADR-0023).
    "google/gemma-4-26b-a4b-it": ModelProfile(model_id="google/gemma-4-26b-a4b-it"),  # a cheap Gemma (dev override)
    # The adopted default on 2026-09-04, before ADR-0100: DeepSeek V4 Flash via OpenRouter's `~...-latest` alias.
    # It does reasoning + structured output together (function_calling, no thinking-disable needed) and returns
    # content directly. The `~...-latest` alias otherwise routes to a SLOW/flaky provider (measured 6.9s vs 1.0s),
    # so pin `provider.sort=latency` -- OpenRouter routes to the lowest-latency provider (applied to every seam
    # call; a pack's raw-SDK model path must inject the same routing itself). Replaces the
    # de-listed `ibm-granite/granite-4.1-8b` (OpenRouter 404: no endpoints); granite-4.2-8b needed reasoning
    # disabled to avoid empty content, so DeepSeek Flash was the lower-friction default.
    # The product default from ADR-0079 until ADR-0100. Granite-4.1-8b was de-listed on OpenRouter (404); granite-4.2-8b is its direct
    # successor and the replacement default -- same family, same reasoning-off handling, and RELIABLE on the
    # docling-graph extraction path (measured 5/5 clean clause extractions vs deepseek-v4-flash's flaky ~2/5,
    # which produced "no models" a large fraction of the time regardless of provider). `reasoning:{enabled:false}`
    # is LOAD-BEARING: granite-4.2 is a reasoning model and returns empty `content` on a forced structured call
    # unless reasoning is disabled. `provider:{sort:latency}` picks the fastest of its (few) providers.
    "ibm-granite/granite-4.2-8b": ModelProfile(
        model_id="ibm-granite/granite-4.2-8b",
        extra_body={"provider": {"sort": "latency"}, "reasoning": {"enabled": False}},
    ),
    # Qwen 3.8 27b: UNLIKE qwen3.7-plus, it ACCEPTS a forced `tool_choice` object/required WHILE reasoning is ON
    # (measured 2026-09-08), so we keep its deep reasoning on the single-shot forced-structured path (the compliance
    # judge) -- that reasoning is the point of picking Qwen. `structured_extra_body={"reasoning":{"enabled":True}}`
    # EXPLICITLY forces reasoning on the forced structured call: leaving it UNSET falls to the provider default,
    # which for a forced tool call does little/no reasoning (measured ~5s + shallow vs ~32s deep) -- the opposite of
    # the intended "reasoning-on, accept the latency" choice. Measured trade-offs on the judge: reasoning-ON ~32s
    # (deep, chosen), reasoning-OFF ~5s (shallow).
    # `text_extra_body={"reasoning":{"enabled":False}}` (issue 0020): the FREE-TEXT/tag-parse path (query constraint
    # extraction) needs reasoning set EXPLICITLY too -- unset, qwen3.8 on the streaming path intermittently returns
    # empty content (~1/3 of runs, measured), dropping the query's constraints. OFF (not ON) because constraint
    # extraction is mechanical: OFF is deterministic + cheaper and drops the redundant raw-phrase `cap_quantum` that
    # reasoning-ON adds. So the judge reasons deeply while query extraction does not -- two settings, two slots.
    # NO provider routing (ADR-0125, superseding ADR-0111's deepinfra/bf16 hard pin, dated 2026-10-09): OpenRouter
    # routes the three OpenRouter Qwen3.8-27b strings below by its default. The hard pin made every Qwen call hang
    # to its deadline during a DeepInfra outage (0% uptime, measured 2026-10-09), and its bf16 guarantee is no longer
    # needed: classifiers and the Jev decision model make the pipeline's critical decisions, and FP8 Qwen was
    # validated on Modal (ADR-0110).
    "qwen/qwen3.8-27b": ModelProfile(
        model_id="qwen/qwen3.8-27b",
        structured_extra_body={"reasoning": {"enabled": True}}, structured_max_tokens=_THINKING_CAP,
        text_extra_body={"reasoning": {"enabled": False}},
        agent_extra_body={"reasoning": {"enabled": True}},  # PS-36: an agent turn reasons about its tool call
    ),
    # ADR-0100: backend-PINNED strings for the same Qwen3.8-27B -- pick the string, get the backend. `-or` routes
    # to OpenRouter (slug qwen/qwen3.8-27b, its provider-routing + reasoning-field flags); `-modal` routes to the
    # self-hosted vLLM server (served-name Qwen/Qwen3.8-27B, reasoning via vLLM's `chat_template_kwargs`, and NO
    # OpenRouter `provider` routing). The product uses one string; mixing backends per stage is just two strings.
    "qwen3.8-27b-or": ModelProfile(
        model_id="qwen3.8-27b-or", backend="openrouter", served_model_id="qwen/qwen3.8-27b",
        structured_extra_body={"reasoning": {"enabled": True}}, structured_max_tokens=_THINKING_CAP,
        text_extra_body={"reasoning": {"enabled": False}},
        agent_extra_body={"reasoning": {"enabled": True}},  # PS-36: an agent turn reasons about its tool call
    ),
    "qwen3.8-27b-modal": ModelProfile(
        model_id="qwen3.8-27b-modal", backend="vllm", served_model_id="Qwen/Qwen3.8-27B",
        # vLLM controls Qwen3 reasoning via chat_template_kwargs (enable_thinking), not OpenRouter's reasoning
        # field; base_url/key come from VLLM_BASE_URL/VLLM_API_KEY (override with base_url_env for a 2nd server).
        structured_extra_body={"chat_template_kwargs": {"enable_thinking": True}},
        structured_max_tokens=_THINKING_CAP,
        text_extra_body={"chat_template_kwargs": {"enable_thinking": False}},
        agent_extra_body={"chat_template_kwargs": {"enable_thinking": True}},  # PS-36
    ),
    # Reasoning-OFF variant of `qwen3.8-27b-modal` for BULK closed-vocab classification (e.g. silver mining): the
    # forced structured pick needs no chain-of-thought, and thinking-on is ~5-10x slower/costlier per call on the
    # self-hosted A100. Same served name + function_calling (the server's hermes tool-parser handles it); only the
    # structured call's `enable_thinking` flips to False. Not a default anywhere — opt in via the model string.
    "qwen3.8-27b-modal-nothink": ModelProfile(
        model_id="qwen3.8-27b-modal-nothink", backend="vllm", served_model_id="Qwen/Qwen3.8-27B",
        structured_extra_body={"chat_template_kwargs": {"enable_thinking": False}},
        text_extra_body={"chat_template_kwargs": {"enable_thinking": False}},
    ),
    # Quantization ACCURACY EVAL profile (ADR-0110 follow-up): points the JUDGE role at a raw Modal vLLM endpoint
    # (`scripts/modal_qwen3_vllm_server.py`, served as "qwen3-eval") so bf16-reference vs FP8 configs are the SAME
    # profile with only VLLM_BASE_URL swapped between deployments. Reasoning ON for the structured judge (matches
    # the production `-modal-or` judge), off for free-text. base_url/key from VLLM_BASE_URL/VLLM_API_KEY.
    # Structured via vLLM NATIVE guided decoding (`json_schema`/xgrammar) -- raw vLLM 400s on the default
    # `function_calling` ("tool_choice=function requires --tool-call-parser"), and open models reject a forced
    # schema while THINKING, so thinking is OFF on the forced structured call (the self-hosted pattern, matching
    # the Gemma profiles). Free-text stays thinking-off too. ref vs FP8 use the SAME config -> a clean delta.
    "qwen3-eval": ModelProfile(
        model_id="qwen3-eval", backend="vllm", served_model_id="qwen3-eval",
        structured_method="json_schema",
        structured_extra_body={"chat_template_kwargs": {"enable_thinking": False}},
        text_extra_body={"chat_template_kwargs": {"enable_thinking": False}},
    ),
    # The engine-wide default from ADR-0100 until ADR-0165; still registered, selectable by configuration.
    # "-modal-or": the model destined for our Modal/vLLM deployment, routed via OPENROUTER FOR NOW (ADR-0125). The
    # self-hosted server now cold-starts from a GPU snapshot (ADR-0132); to move to it, flip THIS ONE entry's
    # `backend` to "vllm" + `served_model_id="Qwen/Qwen3.8-27B"` + the vLLM reasoning flags, and every default
    # follows -- no other change. Carries the OpenRouter Qwen flags (reasoning on judge / off free-text).
    "qwen3.8-27b-modal-or": ModelProfile(
        model_id="qwen3.8-27b-modal-or", backend="openrouter", served_model_id="qwen/qwen3.8-27b",
        structured_extra_body={"reasoning": {"enabled": True}}, structured_max_tokens=_THINKING_CAP,
        text_extra_body={"reasoning": {"enabled": False}},
        agent_extra_body={"reasoning": {"enabled": True}},  # PS-36: an agent turn reasons about its tool call
        # HD-9, 2026-11-13: 16 of 16 forced calls on the chat tier (reasoning off) called the forced tool, no errors
        forced_tool_choice=True,
        # AG-C1, 2026-12-07 (`test_harness_live.py`): a worker answered correctly acting by code in QuickJS -- codeact 3 of
        # 3 runs, 7 calls and ~$0.002 a question; ptc 1 of 1, but 23 calls and $0.028, switching between its tools and
        # `eval`. Both allowed; prefer codeact for a worker whose work is a program.
        # AG-C4, 2026-12-07 (`test_harness_rlm_live.py`): rlm answered both long inputs right -- 400 reports a keyword
        # count settles, in 7 calls (react: also right, 14 calls, 3.5x the tokens); 240 reports whose results must be
        # read, in 30 calls with ~21 `llm_query` sub-calls (react: wrong, 41 for 42).
        code_modes=frozenset({"react", "ptc", "codeact", "rlm"}),
    ),
    # Kimi-k3 (Moonshot) shows the same `function_calling` degeneracy as granite (empty structured result on
    # some queries); `json_schema` fixes it. Registered only for the KG-6 query-side model comparison (not
    # adopted). Empirical, KG-6 / ADR-0034.
    "moonshotai/kimi-k3": ModelProfile(
        model_id="moonshotai/kimi-k3",
        structured_method="json_schema",
    ),
    # Self-hosted Gemma 4 QAT on vLLM: forced `function_calling` returns HTTP 400 ("tool_choice=function ...
    # requires --tool-call-parser to be set") -- vLLM won't honor a forced named tool without a tool-call
    # parser. `json_schema` routes through vLLM's NATIVE guided decoding (xgrammar), which needs no parser.
    # Note this is a DIFFERENT id from the OpenRouter `google/gemma-4-31b-it` profile above (which uses the
    # OpenRouter-only `{"reasoning": {"enabled": False}}` extra_body -- inapplicable to vLLM). Empirical, dated
    # 2026-08-08: GATE-2 400 on function_calling, clean on json_schema. Candidate self-hosted GENERAL model.
    # NOTE (2026-08-08, dated finding): self-hosted Gemma 4 on vLLM 0.26 could NOT do reliable GRAMMAR-
    # CONSTRAINED structured output -- BOTH `json_schema` and `json_mode` (xgrammar guided decoding) RUN AWAY
    # to max_model_len instead of emitting EOS, while FREE-TEXT generation terminates perfectly (1s, coherent,
    # correct, finish=stop) and even emits inline [chunk_id] citations. function_calling needs
    # --tool-call-parser gemma4 (concurrency <pad> bug, vllm#39392). So structured output on this stack is the
    # open problem, NOT model quality/VRAM. Path forward: generate the answer as FREE-TEXT and extract the
    # GeneratedAnswer (citations, abstained) DETERMINISTICALLY from it, bypassing guided decoding. `json_schema`
    # kept here to match the Granite precedent; it does NOT yet work for this model on vLLM.
    "google/gemma-4-31B-it-qat-w4a16-ct": ModelProfile(
        model_id="google/gemma-4-31B-it-qat-w4a16-ct",
        structured_method="json_schema",  # unused: server-side guided decoding runs away on this stack
        client_side_structured=True,      # -> free-text + client-side tag parse instead
    ),
    "google/gemma-4-26B-A4B-it": ModelProfile(
        model_id="google/gemma-4-26B-A4B-it",
        structured_method="json_schema",
        client_side_structured=True,
    ),
}


# PS-14: the active workspace's role -> model overrides (`EngineConfig.models`), set for the duration of an engine
# call that runs for a workspace. A context variable, so concurrent calls for different workspaces never see each
# other's models; asyncio tasks and `asyncio.to_thread` carry it.
_SCOPED_MODELS: ContextVar[Optional[dict[str, str]]] = ContextVar("rag_wright_scoped_models", default=None)


@contextmanager
def scoped_models(models: Optional[dict[str, str]]) -> Iterator[None]:
    """Resolve roles through `models` (`ModelRole` value -> model id) inside the block, ahead of the environment."""
    token = _SCOPED_MODELS.set(dict(models or {}))
    try:
        yield
    finally:
        _SCOPED_MODELS.reset(token)


def model_for(role: ModelRole) -> str:
    """Resolve a role to a model id. Precedence: the active workspace's `EngineConfig.models` (see
    `scoped_models`) > the ROLE-SPECIFIC override (`RAG_MODEL_<ROLE>`) > the ALL-ROLES override (`RAG_MODEL_ALL`,
    to point every role at one model for a quick cross-model test) > the documented default."""
    scoped = _SCOPED_MODELS.get()
    if scoped and scoped.get(role.value):
        return scoped[role.value]
    env_var, default = _ROLE_ENV[role]
    return os.getenv(env_var) or os.getenv("RAG_MODEL_ALL") or default


def register_model_profile(profile: ModelProfile) -> ModelProfile:
    """Add (or replace) the profile for `profile.model_id`, process-wide, so that model id resolves to it from now on
    (a deployed server registers its own profile)."""
    PROFILES[profile.model_id] = profile
    return profile


def profile_for(model_id: str) -> ModelProfile:
    """The registered profile for a model id, or a safe default profile for an unregistered one."""
    return PROFILES.get(model_id, ModelProfile(model_id=model_id))


# --- ADR-0119: typed-DECISION model profiles (a separate API surface from the chat/structured LLM profiles) ---

class DecisionModelProfile(BaseModel):
    """How to reach a typed-DECISION model (TypeSafe Jev, or an on-prem Laya decisions server). This is a DIFFERENT
    API surface from `ModelProfile`: a decision model POSTs a `state` + typed `questions` to a Decisions endpoint
    and returns calibrated typed answers (`noul`/`choice`/`score`), not chat completions -- so it needs its own
    profile shape (endpoint + served id + key env + default thresholds), not the structured-output fields.

    Keyed by model id so swapping `jev-1.13` -> `jev-latest`, or Jev -> an on-prem Laya decisions endpoint, is a
    config change, not a code edit (the Laya fallback, ADR-0119). The capability (`capabilities/jev_decision.py`)
    reads this; the model id is never hardcoded in capability/node code (the model-neutrality rule)."""

    model_config = ConfigDict(frozen=True, protected_namespaces=())

    model_id: str
    served_model_id: Optional[str] = None   # the id the endpoint expects (default = model_id)
    endpoint: str = "https://openrouter.ai/api/alpha/decisions"
    api_key_env: str = "OPENROUTER_API_KEY"
    timeout_s: float = 60.0
    # default decision thresholds (callers may override): yes/no (noul) acceptance + multi-label noul cutoff.
    op_threshold: float = 0.5
    multilabel_threshold: float = 0.6
    #: The decision model asked when this one fails, once and never past it (PS-89): on 2026-11-26 every Jev version
    #: failed upstream, and every product's decision paths fell back to the LLM.
    fallback: Optional[str] = None
    #: What a call is expected to cost, as on `ModelProfile`: a call under a spend cap needs one.
    price: Optional[ModelPrice] = None

    @property
    def served(self) -> str:
        return self.served_model_id or self.model_id


#: Read off OpenRouter's own bill for a call of each: input only, whatever it answers.
_JEV_PRICE = ModelPrice(input=0.042, output=0.0, as_of="2026-12-24")
DECISION_PROFILES: dict[str, DecisionModelProfile] = {
    "jev-1.13": DecisionModelProfile(model_id="jev-1.13", served_model_id="typesafe/jev-1.13",
                                     fallback="pplx-decider-v1.2", price=_JEV_PRICE),
    "jev-1.14": DecisionModelProfile(model_id="jev-1.14", served_model_id="typesafe/jev-1.14",
                                     fallback="pplx-decider-v1.2", price=_JEV_PRICE),
    # An alias of OpenRouter's, which start with `~`: it follows each new Jev.
    "jev-latest": DecisionModelProfile(model_id="jev-latest", served_model_id="~typesafe/jev-latest",
                                       fallback="pplx-decider-v1.2", price=_JEV_PRICE),
    "pplx-decider-v1.2": DecisionModelProfile(model_id="pplx-decider-v1.2",
                                              served_model_id="perplexity/pplx-decider-v1.2",
                                              price=ModelPrice(input=0.02, output=0.0, as_of="2026-12-24")),
}
#: ADR-0147: Jev 1.14, since Jev returned from its outage of 2026-11-26 (Perplexity's decider was the default during
#: it, and stays registered).
_DEFAULT_DECISION_MODEL = "jev-1.14"


def register_decision_profile(profile: DecisionModelProfile) -> DecisionModelProfile:
    """Add (or replace) the decision-model profile for `profile.model_id`, process-wide, so that id
    (named by `RAG_DECISION_MODEL` or the `jev_decision` input `model`) reaches its own endpoint and key from now on:
    an on-premises Laya server, or any server speaking the Decisions API, is configuration."""
    DECISION_PROFILES[profile.model_id] = profile
    return profile


def decision_profile(model_id: Optional[str] = None) -> DecisionModelProfile:
    """The decision-model profile for `model_id` (or `RAG_DECISION_MODEL`, else the built-in default `jev-1.14`, ADR-0147).
    An unregistered id gets a default profile using that id as its served id (so a raw slug still works)."""
    mid = model_id or os.getenv("RAG_DECISION_MODEL") or _DEFAULT_DECISION_MODEL
    return DECISION_PROFILES.get(mid, DecisionModelProfile(model_id=mid, served_model_id=mid))
