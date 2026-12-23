"""MR-1: what a model costs, holds and reads is on its profile, and cached input tokens are counted.

The usage shapes are the ones OpenRouter and LangChain returned on 2026-12-24. LangChain files a cached count under the
provider's service tier (`priority_cache_read`, `flex_cache_read`), so the plain `cache_read` key alone reads as zero.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from pydantic import BaseModel

from rag_wright.api import ModelPrice, ModelProfile, cached_input_tokens, measure_usage, record_usage
from rag_wright.models import profiles, seam, tracing
from tests.models.test_tracing import _creds, _FakeLF

POOL = ("mr_test-deepseek-flash", "mr_test-qwen4-35b", "mr_test-gemini-4-neon")
PRIORITY = {"input_tokens": 6867, "output_tokens": 27, "total_tokens": 6894,
            "input_token_details": {"audio": 0, "priority": 211, "priority_cache_read": 6656}}


# --- the profile ------------------------------------------------------------------------------------------------------


def test_AN_UNPRICED_PROFILE_IS_UNKNOWN_NEVER_FREE() -> None:
    assert profiles.profile_for("nobody/registered-this").expected_cost(1000, 1000) is None
    assert profiles.profile_for("qwen3.8-27b-modal").expected_cost(1000, 1000) is None, "billed by GPU-second"
    assert profiles.profile_for("deepseek-flash").expected_cost(1000, 1000) is None, "its provider may charge anything"


def test_AN_EXPECTED_COST_COUNTS_CACHED_INPUT_AT_ITS_OWN_PRICE() -> None:
    price = ModelPrice(input=3.0, output=15.0, cached_input=0.15, as_of="2026-12-24")
    profile = ModelProfile(model_id="m", price=price)
    assert profile.expected_cost(1_000_000, 100_000) == pytest.approx(4.5)
    assert profile.expected_cost(1_000_000, 100_000, cached_input_tokens=800_000) == pytest.approx(0.6 + 0.12 + 1.5)
    uncached = ModelProfile(model_id="m", price=price.model_copy(update={"cached_input": None}))
    assert uncached.expected_cost(1_000_000, 0, cached_input_tokens=800_000) == pytest.approx(3.0), "no discount known"


@pytest.mark.parametrize("model_id", POOL)
def test_THE_ROUTING_MODELS_ARE_PRICED_AND_ROUTING_CANNOT_PASS_THE_PRICE(model_id: str) -> None:
    profile = profiles.profile_for(model_id)
    ceiling = profile.extra_body["provider"]["max_price"]
    assert (ceiling["prompt"], ceiling["completion"]) == (profile.price.input, profile.price.output)
    assert profile.context_tokens >= 1_000_000 and {"text", "image"} <= profile.input_kinds
    assert model_id not in {profiles.model_for(role) for role in profiles.ModelRole}, "selectable, never a default"


def test_WHAT_IS_NOT_KNOWN_OF_A_MODEL_IS_NONE() -> None:
    unknown = profiles.profile_for("nobody/registered-this")
    assert (unknown.price, unknown.context_tokens, unknown.input_kinds) == (None, None, None)


def test_A_STRUCTURED_CALL_KEEPS_THE_PROFILES_ROUTING(monkeypatch: pytest.MonkeyPatch) -> None:
    """Its `extra_body` replaced the client's, so a price ceiling held for every call but these."""
    from langchain_openai.chat_models.base import BaseChatOpenAI

    class Verdict(BaseModel):
        ok: bool

    sent: list = []
    whole = BaseChatOpenAI._get_request_payload

    def stop(self: Any, *args: Any, **kwargs: Any) -> Any:
        sent.append(whole(self, *args, **kwargs)["extra_body"])
        raise ValueError("not sent")

    monkeypatch.setenv("OPENROUTER_API_KEY", "x")
    monkeypatch.setattr(BaseChatOpenAI, "_get_request_payload", stop)
    with pytest.raises(ValueError, match="not sent"):
        seam.build_structured(POOL[1], Verdict).invoke("x")
    assert sent[0]["provider"] == profiles.profile_for(POOL[1]).extra_body["provider"]
    assert sent[0]["reasoning"] == {"enabled": True}


# --- cached tokens ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("usage", "cached"), [
    (PRIORITY, 6656), ({"input_token_details": {"flex_cache_read": 8064}}, 8064),
    ({"input_token_details": {"cache_read": 12}}, 12), ({"input_tokens": 5}, 0), (None, 0)],
    ids=["priority tier", "flex tier", "no tier", "not reported", "no usage"])
def test_CACHED_TOKENS_ARE_READ_WHATEVER_THE_SERVICE_TIER(usage: Any, cached: int) -> None:
    assert cached_input_tokens(usage) == cached


def test_CACHED_TOKENS_ARE_TOTALLED_AS_PART_OF_THE_INPUT() -> None:
    with measure_usage() as usage:
        record_usage("m", input_tokens=100, output_tokens=1, cached_input_tokens=80)
        record_usage("m", input_tokens=50, output_tokens=1)
    assert (usage.input_tokens, usage.cached_input_tokens) == (150, 80)
    assert usage.by_model["m"].cached_input_tokens == 80


def _answered() -> LLMResult:
    return LLMResult(generations=[[ChatGeneration(message=AIMessage(content="x", usage_metadata=PRIORITY))]])


def test_AN_AGENTS_CALL_COUNTS_AND_TRACES_THEM(monkeypatch: pytest.MonkeyPatch) -> None:
    """Langfuse adds a generation's usage types together, so `input` leaves the cached ones out there."""
    fake = _FakeLF()
    monkeypatch.setenv("RAG_TRACE_LEVEL", "generations")
    _creds(monkeypatch)
    monkeypatch.setattr(tracing, "_get_client", lambda: fake)
    meter, run = seam._AgentCallMeter("m"), uuid.uuid4()
    with measure_usage() as usage:
        meter.on_chat_model_start({}, [["hi"]], run_id=run)
        meter.on_llm_end(_answered(), run_id=run)
    assert (usage.input_tokens, usage.cached_input_tokens) == (6867, 6656)
    assert fake.calls[0]["update"]["usage_details"] == {"input": 211, "input_cached_tokens": 6656, "output": 27}


def test_THE_HARNESSS_RECORDER_REPORTS_THEM_TOO() -> None:
    from rag_wright.harness.models import token_usage_of

    assert token_usage_of(_answered()) == {"input": 6867, "output": 27, "cached_input": 6656}


def test_A_METERED_RECORD_CARRIES_THEM() -> None:
    import asyncio

    from rag_wright.api import collected, metered

    async def work() -> list:
        with collected() as records:
            async with metered(None, scope=None, caller=None, capability="c", run_id=None):
                record_usage("m", input_tokens=100, cached_input_tokens=80)
        return records

    (record,) = asyncio.run(work())
    assert record.cached_input_tokens == 80 and record.as_meta()["cached_input_tokens"] == 80
