"""MR-7 in the harness: a run keeps to its door's caps, a tier that reaches one ends with what came back, and a route or a
cascade does not give a task to a model with no money left."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from rag_wright.api import InMemorySpend, ModelPrice, ModelProfile, SpendCap, SpendLimits, register_model_profile
from rag_wright.harness import Cascade, Route, RoutePolicy, RunOutcome, TaskKind
from rag_wright.models.spend import CapGuard, hold, spend_scope
from tests.harness.test_harness_cascade import _around, _blocked
from tests.harness.test_harness_patterns import _ask, _door, _reports


@pytest.fixture(autouse=True)
def profiles(monkeypatch: pytest.MonkeyPatch) -> None:
    from rag_wright.models import profiles as registered

    monkeypatch.setattr(registered, "PROFILES", dict(registered.PROFILES))
    for name, dollars in (("t-cheap", 0.01), ("t-other", 0.01), ("t-strong", 1.0)):  # for 1,000 tokens
        register_model_profile(ModelProfile(model_id=name, context_tokens=100_000, input_kinds=frozenset({"text"}),
                                            price=ModelPrice(input=0.0, output=dollars * 1000, as_of="2026-12-24")))


def _limits(*caps: SpendCap) -> SpendLimits:
    return SpendLimits(caps=caps, store=InMemorySpend(), max_output_tokens=1000)


def _spend(limits: SpendLimits, model: str, usd: float) -> None:
    with spend_scope(limits, ("someone",)):
        hold(model, usd).settle(usd)


def _capped(door: Any, limits: SpendLimits, model: str = "t-cheap") -> Any:
    """The door on `limits`, its scripted model guarded as the seam guards the ones it builds."""
    door.spend = limits
    door.model = door.model.model_copy(update={"callbacks": [CapGuard(model)]})
    return door


@pytest.mark.parametrize("entry", ["worker", "orchestrator", "chat_manager"])
def test_A_RUN_PAST_A_CAP_ENDS_SAYING_WHICH(entry: str) -> None:
    limits = _limits(SpendCap(5, "day"))
    _spend(limits, "t-cheap", 5)
    run, spent = _ask(_capped(_door(None, _reports("poplin"), entry=entry), limits))
    assert run.outcome is RunOutcome.NOTHING_CAME_BACK and spent.model_calls == 0
    assert "$5.00 a day" in run.state["messages"][-1].content


def test_A_RUN_IS_CHARGED_TO_ITS_OWN_TENANT_AND_SETTLES() -> None:
    limits = _limits(SpendCap(5, "day", of="tenant"))
    from tests.harness.fabric import _a_context

    run, _spent = _ask(_capped(_door(None, _reports("poplin")), limits))
    assert run.outcome is RunOutcome.COMPLETE
    (mine,), (other,) = limits.status(_a_context()), limits.status(("somebody else",))
    assert mine.spent_usd > 0 and mine.held_usd == 0 and other.spent_usd == 0


def test_A_TOOL_THAT_REACHES_A_CAP_TELLS_THE_MODEL_AND_THE_RUN_GOES_ON() -> None:
    from langchain_core.tools import tool

    from tests.harness.test_harness_patterns import _call

    @tool
    async def summarise(text: str) -> str:
        """Summarise a text with a model."""
        hold("t-strong", 2.0)
        return "a summary"

    limits = _limits(SpendCap(1, "day", model="t-strong"), SpendCap(50, "day"))
    script = (_call("summarise", {"text": "poplin"}, "m1"), _reports("poplin"))
    run, _spent = _ask(_capped(_door(None, *script, tools=[summarise]), limits))
    (told,) = [m for m in run.state["messages"] if m.type == "tool" and m.name == "summarise"]
    assert run.outcome is RunOutcome.COMPLETE and told.status == "error" and "$1.00 a day" in told.content


def test_A_REFUSAL_NAMES_THE_CAP_AND_NOT_WHAT_THE_DEPLOYMENT_HAS_LEFT(caplog: pytest.LogCaptureFixture) -> None:
    limits = _limits(SpendCap(5, "day"))
    _spend(limits, "t-cheap", 4.6543)
    run, _spent = _ask(_capped(_door(None, _reports("poplin")), limits))
    said = run.state["messages"][-1].content
    assert "$5.00 a day" in said and "0.34" not in said, "one tenant could read the others' spending off it"
    assert "0.3457" in caplog.text


def test_WHAT_CAME_BACK_BEFORE_THE_CAP_IS_PASSED_ON() -> None:
    """The orchestrator dispatches and the worker reports; the money ends before the orchestrator composes."""
    limits = _limits(SpendCap(2.5, "day"))
    before, after = _around("orchestrator")
    door = _capped(_door(None, *before, _reports("poplin"), *after, entry="orchestrator"), limits)
    # a scripted call has no output limit and reports no cost, so each holds and costs its whole context, $1: two fit
    run, _spent = _ask(door)
    last = run.state["messages"][-1].content
    assert "poplin" in last and "$2.50 a day" in last
    assert run.outcome is not RunOutcome.COMPLETE


# --- choosing ------------------------------------------------------------------------------------------------------

STRONG = SpendCap(2, "month", model="t-strong")


def test_A_CASCADE_DOES_NOT_MOVE_UP_TO_A_MODEL_WITH_NO_MONEY_LEFT() -> None:
    limits = _limits(STRONG)
    _spend(limits, "t-strong", 1.5)
    run, spent = _ask(_capped(_door(Cascade({"cheap": "t-cheap", "strong": "t-strong"}), _blocked()), limits))
    (tried,) = spent.patterns[0].attempts
    assert tried.member == "cheap" and "does not move up" in tried.not_accepted and "$2.00 a month" in tried.not_accepted


def test_A_CASCADE_WITH_MONEY_LEFT_MOVES_UP() -> None:
    door = _capped(_door(Cascade({"cheap": "t-cheap", "strong": "t-strong"}), _blocked(), _reports("poplin")), _limits(STRONG))
    _run, spent = _ask(door)
    assert [a.member for a in spent.patterns[0].attempts] == ["cheap", "strong"]


def test_A_POLICY_PASSES_OVER_A_MODEL_WITH_NO_MONEY_LEFT_AND_REFUSES_WHEN_NONE_HAS_ANY() -> None:
    policy = RoutePolicy(kinds={"any": TaskKind(prefer=("strong",))}, kind_of=lambda task: "any")
    route = Route({"strong": "t-strong", "cheap": "t-cheap"}, default="cheap", choose=policy)
    limits = _limits(STRONG, SpendCap(4, "month"))
    _spend(limits, "t-strong", 1.5)
    _run, spent = _ask(_capped(_door(route, _reports("poplin")), limits))
    (tried,) = spent.patterns[0].attempts
    assert tried.member == "cheap" and "$2.00 a month" in tried.why

    _spend(limits, "t-other", 1.49)
    run, spent = _ask(_capped(_door(route, _reports("poplin")), limits))
    assert not spent.patterns[0].attempts and "$4.00 a month" in spent.patterns[0].refused


def test_A_VIEWS_CALL_KEEPS_TO_THE_CAPS_TOO(monkeypatch: pytest.MonkeyPatch) -> None:
    from rag_wright.models import spend
    from tests.harness.fabric import _a_context

    seen: list = []
    door = _capped(_door(None, AIMessage("-")), _limits(SpendCap(5, "day")))
    (tool, *_) = door.definition.surface.build(_a_context(), door.resources_for(_a_context()))
    real = type(tool).ainvoke

    async def ainvoke(self: Any, *args: Any, **kwargs: Any) -> Any:
        seen.append(spend.output_limit())
        return {"ok": True}

    monkeypatch.setattr(type(tool), "ainvoke", ainvoke)
    asyncio.run(door.call_from_view(_a_context(), tool.name, {}))
    assert seen == [1000] and real is not ainvoke
