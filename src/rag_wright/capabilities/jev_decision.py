"""ADR-0119: a generic Jev typed-decision capability over the OpenRouter Decisions API.

Jev (TypeSafe's "System-1" decision model) returns CALIBRATED typed answers -- a yes/no (`noul`), a `choice` from
a set, or a `score` -- for a `state` + typed `questions`, with no generated text, in ~70-500 ms. This capability
is DOMAIN-FREE mechanism: it just forwards a Decisions-API request and returns the typed answers. The compliance
reference domain uses it for the operative-rule gate + claim_types/actor (ADR-0119, where it reaches the LLM's
accuracy zero/few-shot, calibrated, at ~$0.00002/call); any domain can use it for routing / tagging / screening.

It is I/O-bound (a network call), so it is an ASYNC `model` capability -- invoke via `api.ainvoke_model` (the sync
`api.invoke_model` refuses an async impl). Laya (`laya` skill) is the open-weight / on-prem fallback.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any

logger = logging.getLogger(__name__)

#: Tokens a decision model adds to a request of its own (measured 2026-12-24: about 290), with room.
_OWN_TOKENS = 600


async def jev_decision(resources: Any, inputs: dict) -> dict:  # noqa: ARG001 - API model, store-independent
    """Invoke a typed-decision model (Jev). `inputs`: `state` (the text/object to judge), `questions` (dict keyed
    by question id, each `{type: "noul"|"choice"|"score", instructions, criteria}`), optional `model` (a
    DecisionModelProfile key, default `jev-1.14`, ADR-0147). The endpoint, served id, key env and timeout come from the
    decision-model PROFILE (`models.profiles.decision_profile`, ADR-0119) -- not hardcoded here -- so swapping
    Jev versions or pointing at an on-prem Laya decisions server is config. Returns the Decisions-API body
    `{answers: {<id>: {type, noul|choice|score, ...}}, usage: {...}, answered_by: <profile id>}`. A profile's
    `fallback` is asked once when it fails (PS-89). Raises if the key env is unset or the API errors, the
    fallback's included."""
    from rag_wright.models.profiles import decision_profile

    prof = decision_profile(inputs.get("model"))
    try:
        return await _decide(prof, inputs)
    except Exception:
        if prof.fallback is None:
            raise
        logger.warning("decision model %s failed; asking %s", prof.model_id, prof.fallback, exc_info=True)
        return await _decide(decision_profile(prof.fallback), inputs)


async def _decide(prof: Any, inputs: dict) -> dict:
    """One decision model asked, its reply with `answered_by`, the profile that answered (PS-89)."""
    import httpx

    from rag_wright.models import spend, tracing
    from rag_wright.models.usage import record_usage

    api_key = os.environ.get(prof.api_key_env)
    if not api_key:
        raise RuntimeError(f"jev_decision requires {prof.api_key_env}")
    body = {"model": prof.served, "state": inputs["state"], "questions": inputs["questions"]}
    timeout = float(os.environ.get("RAG_JEV_TIMEOUT_S", str(prof.timeout_s)))
    # MR-7: a decision is paid for, so it holds its cost under a spend cap like any model call. Off the loop: the store
    # may block.
    most = prof.price.cost(spend.tokens_at_most(body) + _OWN_TOKENS, 0) if prof.price else None
    held = await asyncio.to_thread(spend.hold, prof.model_id, most)
    started = time.perf_counter()
    # PS-99: traced like any model call, so a run's routing and a decision eval are visible in the trace.
    gen = tracing.start_generation(model=prof.model_id, input=body, stage="decision")
    try:
        async with httpx.AsyncClient() as client:
            r = await client.post(prof.endpoint, headers={"Authorization": f"Bearer {api_key}"}, json=body,
                                  timeout=timeout)
            r.raise_for_status()
            out = r.json()
    except Exception as exc:
        if held is not None and isinstance(exc, httpx.HTTPStatusError):  # refused, so not billed
            await asyncio.to_thread(held.settle, 0.0)
        tracing.finish_generation(gen, latency_ms=(time.perf_counter() - started) * 1000,
                                  metadata={"error": type(exc).__name__})
        raise
    # ING-4c: meter the call like any model call (the endpoint reports its own usage + cost), so a paid decision is
    # never invisible to `measure_usage`; a response with no cost counts as uncosted, never as free.
    usage = out.get("usage") or {} if isinstance(out, dict) else {}
    latency_ms = (time.perf_counter() - started) * 1000
    tokens = {"input": int(usage.get("input_tokens") or 0), "output": int(usage.get("output_tokens") or 0)}
    if held is not None:
        await asyncio.to_thread(held.settle, held.usd if usage.get("cost") is None else float(usage["cost"]))
    record_usage(prof.model_id, input_tokens=tokens["input"], output_tokens=tokens["output"], cost=usage.get("cost"),
                 latency_ms=latency_ms)
    tracing.finish_generation(gen, output=out, usage=tokens, cost=usage.get("cost"), latency_ms=latency_ms)
    return {**out, "answered_by": prof.model_id}
