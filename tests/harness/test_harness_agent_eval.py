"""EF-3: a product's agent run on eval cases (docs/specs/agent-run-evals/plan.md)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from rag_wright.api import (GoldItem, GoldSet, InMemorySpend, ModelPrice, ModelProfile, ScorerResult, SpendCap, SpendLimits,
                            arun_eval, register_model_profile)
from rag_wright.harness import Cascade, Route, RunBudget, RunOutcome, agent_task, worker_spec
from rag_wright.models.spend import CapGuard, hold
from tests.harness.fabric import FabricFindings, _a_context, _fabric
from tests.harness.precedents import _call
from tests.harness.test_harness_patterns import (DISPATCH, MODELS, NoOperations, _always, _door, _reports,
                                                 ask_the_mill)

EARLIER = [{"request": "Match poplin.", "answer": "Poplin at 140 gsm."}]


def _case(ident: str = "one", request: str = "And twill?", earlier: list = [], questions: list = []) -> GoldItem:  # noqa: B006
    return GoldItem(id=ident, input={"request": request, "earlier": earlier, "questions": questions}, expected="Twill.")


def _eval(door: Any, *cases: GoldItem, repeats: int = 1, context_for: Any = lambda case: _a_context(), **settings: Any) -> Any:
    """The report of an eval of `door`'s agent, scored by nothing."""
    gold = GoldSet(name="wrong answers", version="1", items=list(cases) or [_case()])
    return asyncio.run(arun_eval(gold, agent_task(door, context_for, **{"cap_usd": 1.0, **settings}),
                                 [lambda gold, answers: ScorerResult(scorer="none", passed=True)], repeats=repeats, concurrency=1))


def _only(report: Any) -> tuple[Any, str | None]:
    ((output,), (error,)) = report.items[0].outputs, report.items[0].errors
    return output, error


class _Tools:
    """Two tools of a product: one reads, one changes its data."""

    def __init__(self) -> None:
        self.ran: list[str] = []

        @tool
        def look_up(cloth: str) -> str:
            """Look a cloth up."""
            self.ran.append("look_up")
            return "120 gsm"

        @tool
        async def place_order(cloth: str) -> str:
            """Order a cloth."""
            self.ran.append("place_order")
            return "ordered"

        self.tools = [look_up, place_order]

    def door(self, *script: AIMessage, pattern: Any = None, **more: Any) -> Any:
        return _door(pattern, *script, tools=self.tools, surface=NoOperations(), **more)


LOOKS, ORDERS = _call("look_up", {"cloth": "twill"}, "c1"), _call("place_order", {"cloth": "twill"}, "c2")


def test_THE_AGENT_ANSWERS_WITH_ITS_REPORT_OR_ITS_WORDS() -> None:
    assert _only(_eval(_door(None, _reports("twill"))))[0]["swatches"] == ["twill"]
    spoke = _door(None, DISPATCH, _reports("twill"), AIMessage(content="Twill."), entry="orchestrator")
    assert _only(_eval(spoke)) == ("Twill.", None)


@pytest.mark.parametrize("entry", ["worker", "orchestrator", "chat_manager"])
@pytest.mark.parametrize("pattern", [None, Route(MODELS, default="small", choose=_always("large"))])
def test_THE_EARLIER_TURNS_ARE_RESTORED_BEFORE_THE_REQUEST(entry: str, pattern: Any) -> None:
    seen: list[Any] = []
    door = _door(pattern, _reports("twill") if entry == "worker" else AIMessage(content="Twill."), entry=entry)
    generate = type(door.model)._generate

    class Listening(type(door.model)):
        def _generate(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
            seen.append([(m.type, m.text) for m in messages if m.type != "system"])
            return generate(self, messages, *args, **kwargs)

    door.model = Listening(messages=door.model.messages, disable_streaming=True)
    output, error = _only(_eval(door, _case(earlier=[*EARLIER, {"request": "And denim?", "answer": ""}])))
    assert error is None and output
    assert seen[0] == [("human", "Match poplin."), ("ai", "Poplin at 140 gsm."), ("human", "And denim?"), ("human", "And twill?")]


@pytest.mark.parametrize("pattern", [
    None, Route(MODELS, default="small", choose=_always("large")),
    Cascade({"cheap": Route(MODELS, default="small", choose=_always("large")), "strong": "deepseek-flash"}, repeat_safe=True)])
def test_A_TOOL_THE_PRODUCT_DID_NOT_NAME_NEVER_RUNS(pattern: Any) -> None:
    product = _Tools()
    _, error = _only(_eval(product.door(LOOKS, ORDERS, _reports("twill"), _reports("twill"), pattern=pattern), may_run={"look_up"}))
    assert product.ran == ["look_up"]
    assert error.startswith("ToolRefused") and "place_order" in error and "look_up" not in error

    allowed = _Tools()
    output, error = _only(_eval(allowed.door(LOOKS, ORDERS, _reports("twill"), pattern=pattern),
                                may_run={"look_up", "place_order"}))
    assert (allowed.ran, error, output["swatches"]) == (["look_up", "place_order"], None, ["twill"])


@pytest.mark.parametrize("in_a_cascade", [False, True])
def test_A_SPECIALISTS_OWN_TOOLS_ARE_REFUSED_TOO(in_a_cascade: bool) -> None:
    product = _Tools()
    specialist = worker_spec("orders", "Orders.", "You order.", product.tools, FabricFindings, definition=_fabric())
    route = Route({"plain": "deepseek-flash", "orders": specialist}, default="plain", choose=_always("orders"))
    pattern = Cascade({"first": route, "strong": "qwen3.8-27b-modal"}, repeat_safe=True) if in_a_cascade else route
    _, error = _only(_eval(_door(pattern, ORDERS, _reports("twill"), tools=[], surface=NoOperations())))
    assert product.ran == [] and error.startswith("ToolRefused")


def test_A_REFUSED_TOOL_IS_REPORTED_EVEN_WHEN_THE_PRODUCT_TELLS_ITS_MODEL_OF_EVERY_FAILURE() -> None:
    product = _Tools()
    door = product.door(ORDERS, _reports("twill"), policy={"message_for": lambda error: f"It failed: {error}"})
    output, error = _only(_eval(door))
    assert product.ran == [] and output is None and error.startswith("ToolRefused")


def test_A_PROGRAM_CANNOT_CALL_A_REFUSED_TOOL(monkeypatch: pytest.MonkeyPatch) -> None:
    from rag_wright.harness import CodeActing

    product = _Tools()
    program = _call("eval", {"code": "await tools.placeOrder({cloth: 'twill'})"}, "e1")
    door = product.door(program, _reports("twill"), policy={"code": CodeActing(mode="codeact")})
    _, error = _only(_eval(door))
    assert product.ran == [] and error.startswith("ToolRefused") and "place_order" in error


def test_A_RUN_STOPPED_BY_ITS_BUDGET_IS_NOT_A_WRONG_ANSWER() -> None:
    door = _Tools().door(LOOKS, _call("look_up", {"cloth": "denim"}, "c3"), budget=RunBudget(model_calls=5))
    output, error = _only(_eval(door, _case(earlier=EARLIER), may_run={"look_up"}))
    assert output is None and error.startswith("RunStopped") and "partial" in error and "budget" in error
    assert "120 gsm" not in error, "what came back is not repeated in the report"


def test_A_SECOND_TURN_THAT_WAS_STOPPED_IS_NOT_COMPLETE_ON_THE_FIRST_ONES_ANSWER() -> None:
    door = _Tools().door(AIMessage(content="Poplin."), LOOKS, budget=RunBudget(model_calls=5))
    first = asyncio.run(door.ask(_a_context(), "Match poplin.", run_id="r"))
    second = asyncio.run(door.ask(_a_context(), "And twill?", run_id="r"))
    assert (first.outcome, second.outcome) == (RunOutcome.COMPLETE, RunOutcome.PARTIAL)


def _asks(*more: AIMessage) -> Any:
    return _door(None, _call("ask_the_mill", {"mill": "Brightloom"}, "a1"), *more, tools=[ask_the_mill], surface=NoOperations())


def test_A_QUESTION_THE_PERSON_ANSWERED_BEFORE_IS_ANSWERED_AND_ANOTHER_PAUSES_THE_CASE() -> None:
    before = [{"question": "does  Brightloom have POPLIN?", "answer": "yes"}]
    output, error = _only(_eval(_asks(_reports("twill")), _case(questions=before), may_run={"ask_the_mill"}))
    assert error is None and output["swatches"] == ["twill"]

    for questions in ([], [{"question": "Which weight?", "answer": "120"}], [{**before[0], "answer": ""}]):
        output, error = _only(_eval(_asks(_reports("twill")), _case(questions=questions), may_run={"ask_the_mill"}))
        assert output is None and error.startswith("RunPaused") and "Does Brightloom have poplin?" in error

    by_the_product = _eval(_asks(_reports("twill")), may_run={"ask_the_mill"}, answers=lambda case, asked: "yes")
    assert _only(by_the_product)[1] is None


@pytest.fixture
def priced(monkeypatch: pytest.MonkeyPatch) -> None:
    from rag_wright.models import profiles as registered

    monkeypatch.setattr(registered, "PROFILES", dict(registered.PROFILES))
    register_model_profile(ModelProfile(model_id="t-ten-cents", context_tokens=100_000, input_kinds=frozenset({"text"}),
                                        price=ModelPrice(input=0.0, output=100.0, as_of="2026-12-24")))  # 1,000 tokens


def test_THE_CAP_IS_OF_THE_WHOLE_EVAL_AND_NO_CALL_PASSES_IT(priced: None) -> None:
    """A tool that asks a priced model holds its cost as any call does; a tier told of it goes on, and still has no answer."""
    paid: list[float] = []

    @tool
    async def summarise(text: str) -> str:
        """Summarise a text with a model."""
        hold("t-ten-cents", 0.1).settle(0.1)
        paid.append(0.1)
        return "a summary"

    script = [message for _ in range(5) for message in (_call("summarise", {"text": "twill"}, "m1"), _reports("twill"))]
    door = _door(None, *script, tools=[summarise], surface=NoOperations())
    report = _eval(door, *(_case(f"case-{n}") for n in range(5)), cap_usd=0.35, may_run={"summarise"})
    errors = [item.errors[0] for item in report.items]
    assert len(paid) == 3 and errors[:3] == [None] * 3
    assert all(error.startswith("RunStopped") and "$0.35" in error for error in errors[3:])


def test_THE_AGENTS_OWN_CALLS_ARE_UNDER_THE_CAP_BESIDE_THE_PRODUCTS_CAPS(priced: None) -> None:
    door = _door(None, _reports("twill"), _reports("twill"))
    door.model = door.model.model_copy(update={"callbacks": [CapGuard("t-ten-cents")]})
    _, error = _only(_eval(door, cap_usd=0.05, max_output_tokens=1000))
    assert error.startswith("RunStopped") and "$0.05" in error
    door.spend = SpendLimits(caps=(SpendCap(0.05, "day"),), store=InMemorySpend(), max_output_tokens=1000)
    _, error = _only(_eval(door, cap_usd=50, max_output_tokens=1000))
    assert error.startswith("RunStopped") and "a day" in error, "the product's own cap still holds"


def test_A_CASE_LEAVES_NOTHING_TO_ANOTHER_OR_TO_THE_PRODUCT() -> None:
    from langgraph.store.memory import InMemoryStore

    class Charges:
        def __getattr__(self, name: str) -> Any:
            raise AssertionError(f"an eval charged someone: {name}")

    stores: list[Any] = []
    memory, runs = InMemoryStore(), []
    door = _door(None, *[AIMessage(content="Twill.")] * 3, entry="orchestrator")
    door.store, door.paywall, door.pricing = memory, Charges(), object()
    definition = door.definition
    saver = door.checkpointer
    from rag_wright.harness import door as doors

    real = doors.AgentDoor._agent

    def listening(self: Any, context: Any, run_id: str, budget: Any = None) -> Any:
        stores.append(self.store)
        runs.append(run_id)
        return real(self, context, run_id, budget)

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(doors.AgentDoor, "_agent", listening)
        report = _eval(door, _case("one"), _case("two"))
    assert report.errors == 0
    assert len({id(store) for store in stores}) == 2 and memory not in stores and None not in stores
    assert len(set(runs)) == 2 and all(run.startswith(("eval-one-", "eval-two-")) for run in runs)
    assert list(saver.list(None)) == [] and door.definition is definition


def test_EACH_CASE_RUNS_IN_THE_SCOPE_THE_PRODUCT_GIVES_IT() -> None:
    held: list[Any] = []

    def context_for(case: GoldItem) -> Any:
        held.append(case.id)
        return _a_context()

    assert _eval(_door(None, _reports("a"), _reports("b")), _case("one"), _case("two"), context_for=context_for).errors == 0
    assert held == ["one", "two"]


def test_WHAT_IS_DERIVED_FROM_THE_WORKERS_IS_DERIVED_ONCE_FOR_ALL_CASES() -> None:
    from rag_wright.harness import tiers

    door = _door(None, *[AIMessage(content="Twill.")] * 4, entry="orchestrator")
    before = len(tiers._WORKER_OPERATIONS)
    assert _eval(door, *(_case(f"case-{n}") for n in range(4))).errors == 0
    assert len(tiers._WORKER_OPERATIONS) - before <= 1


def test_REPEATS_OF_A_CASE_ARE_RUNS_OF_THEIR_OWN() -> None:
    report = _eval(_door(None, _reports("twill"), _reports("denim")), repeats=2)
    assert [output["swatches"] for output in report.items[0].outputs] == [["twill"], ["denim"]]
    assert report.flips == ["one"]


def test_A_FIXED_AGENT_IS_SHOWN_TO_FIX_WHAT_THE_OLD_ONE_GOT_WRONG() -> None:
    from rag_wright.api import checked_by, compare_evals

    cases = [GoldItem(id=ident, input={"request": ident, "earlier": [], "questions": []}, expected=None,
                      metadata={"check": "matches_twill"}) for ident in ("one", "two")]
    gold = GoldSet(name="wrong answers", version="1", items=cases)
    before = _eval(_door(None, _reports("denim"), _reports("twill")), *cases)
    after = _eval(_door(None, _reports("twill"), _reports("denim")), *cases)
    right = checked_by({"matches_twill": lambda case, answer: answer["swatches"] == ["twill"]})
    changed = compare_evals(gold, before, after, right).by_change
    assert (changed["fixed"], changed["broke"]) == (["one"], ["two"])
