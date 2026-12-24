"""MR-7: spend caps by day, week and month, per model and overall, for the deployment and each tenant.

`check_spend_store` is the conformance suite: the engine runs it on its two stores, and a product on its own.
"""

from __future__ import annotations

import asyncio
import sys
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import openai
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from rag_wright.api import (InMemorySpend, ModelPrice, ModelProfile, SpendCap, SpendCapReached, SpendLimits, SqliteSpend,
                            check_spend_store, register_model_profile, spend_scope)
from rag_wright.models.spend import CapGuard, most_it_can_cost

WEDNESDAY = datetime(2026, 12, 23, 12, tzinfo=UTC)


@pytest.fixture(autouse=True)
def profiles(monkeypatch: pytest.MonkeyPatch) -> None:
    from rag_wright.models import profiles as registered

    monkeypatch.setattr(registered, "PROFILES", dict(registered.PROFILES))
    price = ModelPrice(input=0.0, output=1000.0, as_of="2026-12-24")  # 1,000 tokens out: exactly $1
    register_model_profile(ModelProfile(model_id="t-a", price=price, context_tokens=100_000))
    register_model_profile(ModelProfile(model_id="t-b", price=price, context_tokens=100_000))
    register_model_profile(ModelProfile(model_id="t-unpriced"))


def _limits(*caps: SpendCap, store: Any = None, now: Any = lambda: WEDNESDAY, **kw: Any) -> SpendLimits:
    return SpendLimits(caps=caps, store=store or InMemorySpend(), now=now, **kw)


def _start(guard: CapGuard, call: str, most: int | None = 1000) -> None:
    guard.on_chat_model_start({}, [[HumanMessage("hi")]], run_id=call,
                              invocation_params={"max_completion_tokens": most} if most else {})


def _end(guard: CapGuard, call: str, cost: float | None, tokens: int = 100) -> None:
    message = AIMessage("ok", usage_metadata={"input_tokens": 10, "output_tokens": tokens, "total_tokens": 10 + tokens})
    guard.on_llm_end(LLMResult(generations=[[ChatGeneration(message=message)]],
                               llm_output={"token_usage": {"cost": cost}}), run_id=call)


# --- the stores ---------------------------------------------------------------------------------------------------


def test_BOTH_STORES_CONFORM(tmp_path) -> None:
    names = iter(range(1000))
    check_spend_store(InMemorySpend)
    check_spend_store(lambda: SqliteSpend(tmp_path / f"{next(names)}.db"))


def test_THE_CONFORMANCE_SUITE_CATCHES_A_STORE_THAT_PASSES_A_CAP() -> None:
    class Races(InMemorySpend):
        def hold(self, key: str, *args: Any, **kw: Any) -> Any:
            self._lock = threading.RLock()  # each call its own lock: no lock at all
            return super().hold(key, *args, **kw)

        def _counted(self, *args: Any) -> Any:
            import time

            counted = super()._counted(*args)
            time.sleep(0.001)
            return counted

    with pytest.raises(AssertionError, match="at once"):
        check_spend_store(Races)


_PROCESS = """
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from langchain_core.messages import HumanMessage
from rag_wright.api import ModelPrice, ModelProfile, SpendCap, SpendCapReached, SpendLimits, SqliteSpend, register_model_profile, spend_scope
from rag_wright.models.spend import CapGuard
register_model_profile(ModelProfile(model_id="t-a", price=ModelPrice(input=0, output=1000.0, as_of="2026-12-24")))
def one(n):
    with spend_scope(SpendLimits(caps=(SpendCap(20, "month"),), store=SqliteSpend(sys.argv[1])), ("acme",)):
        try:
            CapGuard("t-a").on_chat_model_start({}, [[HumanMessage("hi")]], run_id=n, invocation_params={"max_tokens": 1000})
            return 1
        except SpendCapReached:
            return 0
with ThreadPoolExecutor(8) as pool:
    print(sum(pool.map(one, range(30))))
"""


async def test_PARALLEL_CALLS_FROM_SEVERAL_PROCESSES_NEVER_PASS_A_CAP(tmp_path) -> None:
    script = tmp_path / "calls.py"
    script.write_text(_PROCESS)
    procs = [await asyncio.create_subprocess_exec(sys.executable, "-I", str(script), str(tmp_path / "spend.db"),
                                                  stdout=asyncio.subprocess.PIPE) for _ in range(3)]
    allowed = [int(out[0]) for out in await asyncio.gather(*(p.communicate() for p in procs))]
    assert sum(allowed) == 20, allowed


# --- which cap applies --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("per", "later", "refused"), [
    ("day", timedelta(hours=11), True), ("day", timedelta(hours=12), False),
    ("week", timedelta(days=4), True), ("week", timedelta(days=5), False),      # Sunday, then Monday
    ("month", timedelta(days=8), True), ("month", timedelta(days=9), False),    # the 31st, then the 1st
])
def test_A_CAP_COUNTS_ITS_OWN_DAY_WEEK_OR_MONTH(per: str, later: timedelta, refused: bool) -> None:
    at = [WEDNESDAY]
    guard = CapGuard("t-a")
    with spend_scope(_limits(SpendCap(1, per), now=lambda: at[0]), ("acme",)):
        _start(guard, "1")
        _end(guard, "1", 1.0)
        at[0] = WEDNESDAY + later
        if refused:
            with pytest.raises(SpendCapReached, match=f"a {per}"):
                _start(guard, "2")
        else:
            _start(guard, "2")


def test_A_MODELS_CAP_LEAVES_THE_OTHERS_AND_A_TENANTS_CAP_LEAVES_THE_OTHER_TENANTS() -> None:
    limits = _limits(SpendCap(1, "day", model="t-a"), SpendCap(2, "day", of="tenant"), SpendCap(3, "day"))
    a, b = CapGuard("t-a"), CapGuard("t-b")
    with spend_scope(limits, ("acme", "project")):
        _start(a, "1")
        with pytest.raises(SpendCapReached, match="t-a"):
            _start(a, "2")
        _start(b, "3")
        with pytest.raises(SpendCapReached, match="tenant"):
            _start(b, "4")
    with spend_scope(limits, ("globex",)):
        _start(b, "5")
        with pytest.raises(SpendCapReached, match=r"\$3\.00 a day.*deployment") as reached:
            _start(b, "6")
    assert reached.value.cap == SpendCap(3, "day")


def test_A_CAP_ADDED_LATER_COUNTS_WHAT_WAS_ALREADY_SPENT() -> None:
    store, guard = InMemorySpend(), CapGuard("t-a")
    with spend_scope(_limits(SpendCap(10, "month"), store=store), ("acme",)):
        _start(guard, "1")
    with spend_scope(_limits(SpendCap(1, "day", model="t-a", of="tenant"), store=store), ("acme",)):
        with pytest.raises(SpendCapReached):
            _start(guard, "2")


# --- one call -----------------------------------------------------------------------------------------------------


def _status(limits: SpendLimits) -> tuple[float, float, float]:
    (status,) = limits.status(("acme",))
    return round(status.spent_usd, 6), round(status.held_usd, 6), round(status.left_usd, 6)


def test_A_CALL_HOLDS_THE_MOST_IT_CAN_COST_AND_SETTLES_AT_WHAT_IT_DID() -> None:
    limits, guard = _limits(SpendCap(5, "day")), CapGuard("t-a")
    with spend_scope(limits, ("acme",)):
        _start(guard, "1")
        assert _status(limits) == (0, 1, 4)
        _end(guard, "1", 0.25)
        assert _status(limits) == (0.25, 0, 4.75)
        _start(guard, "2")
        _end(guard, "2", None, tokens=100)
        assert _status(limits) == (0.35, 0, 4.65), "no cost reported: its tokens at the profile's price, never free"


def test_A_CALL_THE_PROVIDER_REFUSED_COSTS_NOTHING() -> None:
    limits, guard = _limits(SpendCap(5, "day")), CapGuard("t-a")
    with spend_scope(limits, ("acme",)):
        _start(guard, "1")
        reply = httpx.Response(429, request=httpx.Request("POST", "http://x"))
        guard.on_llm_error(openai.RateLimitError("slow down", response=reply, body=None), run_id="1")
        assert _status(limits) == (0, 0, 5)


def test_THE_HOLD_OF_A_CALL_THAT_NEVER_CAME_BACK_IS_FREED_WHEN_ITS_TIME_IS_UP() -> None:
    at = [WEDNESDAY]
    limits, guard = _limits(SpendCap(1, "day"), now=lambda: at[0], lease_s=600), CapGuard("t-a")
    with spend_scope(limits, ("acme",)):
        _start(guard, "1")
        guard.on_llm_error(TimeoutError(), run_id="1")  # it may have been billed, so it is still held
        with pytest.raises(SpendCapReached):
            _start(guard, "2")
        at[0] += timedelta(seconds=601)
        _start(guard, "3")
        assert _status(limits) == (0, 1, 0)


def test_A_CALL_WHOSE_COST_HAS_NO_BOUND_IS_REFUSED() -> None:
    with spend_scope(_limits(SpendCap(5, "day")), ("acme",)), pytest.raises(ValueError, match="no price"):
        _start(CapGuard("t-unpriced"), "1")


def test_WITH_NO_LIMITS_NOTHING_IS_HELD_OR_REFUSED() -> None:
    _start(CapGuard("t-unpriced"), "1")
    _end(CapGuard("t-unpriced"), "1", None)


def test_A_NESTED_AGENT_ON_THE_SAME_LIMITS_IS_HELD_ONCE_AND_ON_ITS_OWN_BY_BOTH() -> None:
    outer, inner, guard = _limits(SpendCap(5, "day")), _limits(SpendCap(1, "day")), CapGuard("t-a")
    with spend_scope(outer, ("acme",)), spend_scope(outer, ("acme",)):
        _start(guard, "1")
        assert _status(outer) == (0, 1, 4)
        with spend_scope(inner, ("acme",)):
            _start(guard, "2")
            with pytest.raises(SpendCapReached):
                _start(guard, "3")
        assert _status(outer) == (0, 2, 3), "what the inner cap refused is not left held in the outer one"


def test_THE_MOST_A_CALL_CAN_COST_COUNTS_ITS_TOOLS_AND_IMAGES_AND_NOT_AN_IMAGES_BYTES() -> None:
    profile = ModelProfile(model_id="x", price=ModelPrice(input=1.0, output=0.0, as_of="2026-12-24"), context_tokens=50_000)

    def tokens(content: Any, **asked: Any) -> float:
        return most_it_can_cost(profile, [HumanMessage(content)], {"max_tokens": 1, **asked}) * 1_000_000

    assert tokens("x" * 10_000) >= 4_000 and tokens("字" * 10_000) >= 10_000
    assert tokens("hi", tools=[{"name": "t" * 10_000}]) >= 4_000
    image = [{"type": "image", "base64": "A" * 1_000_000, "mime_type": "image/png"}]
    assert 1_000 < tokens(image) < 10_000
    assert tokens([{"type": "file", "base64": "A", "mime_type": "application/pdf"}]) == 50_000, "unknown: the whole context"


# --- every model the engine builds ----------------------------------------------------------------------------------


def test_EVERY_MODEL_THE_SEAM_BUILDS_IS_HELD_AND_HAS_AN_OUTPUT_LIMIT(monkeypatch: pytest.MonkeyPatch) -> None:
    from rag_wright.models.seam import build_agent_model, build_model

    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test")
    for build in (build_model, build_agent_model):
        assert any(isinstance(c, CapGuard) for c in build("mr_test-qwen4-35b").callbacks)
        assert build("mr_test-qwen4-35b").max_tokens is None, "no limits, nothing changed"
        with spend_scope(_limits(SpendCap(5, "day"), max_output_tokens=9_000), ("acme",)):
            assert build("mr_test-qwen4-35b").max_tokens == 9_000
            assert build("mr_test-qwen4-35b", max_tokens=50).max_tokens == 50


@pytest.mark.parametrize("make", [lambda: SpendCap(0, "day"), lambda: SpendCap(1, "year"), lambda: SpendCap(1, "day", of="team"),
                                  lambda: _limits(), lambda: _limits(SpendCap(1, "day"), max_output_tokens=0)])
def test_A_CAP_THAT_CANNOT_WORK_IS_REFUSED_WHEN_IT_IS_WRITTEN(make: Any) -> None:
    with pytest.raises(ValueError):
        make()
