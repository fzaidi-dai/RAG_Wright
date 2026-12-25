"""WP-8: `BestOf`, several attempts, each judged by itself, and the one that meets the most criteria.

Driven through the real builders at both entries, each attempt with a script of its own (`_vote_door`).
"""

from __future__ import annotations

import asyncio
import itertools
import json
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from rag_wright.harness import BestOf, Finding, Judge, Judgement, RunBudget, RunOutcome
from tests.harness.fabric import _a_context
from tests.harness.precedents import _call
from tests.harness.test_harness_patterns import DISPATCH, MODELS, NoOperations, _ask, _reports, ask_the_mill
from tests.harness.test_harness_vote import THREE, _attempts, _blocked, _vote_door

CRITERIA = {"supported": "Every swatch is in a tool's result.", "complete": "No match is left out.", "brief": "It is short."}
JUDGE = Judge(CRITERIA, model_id="qwen3.8-27b-or")
#: What each answer meets, by its first swatch.
MARKS = {"wool": {"complete", "brief"}, "poplin": {"supported", "complete"}, "silk": {"supported"}, "linen": set(CRITERIA),
         "denim": {"supported", "brief"}}


@pytest.fixture
def judged(monkeypatch: pytest.MonkeyPatch) -> list:
    """Every answer the judge was given; its marks are `MARKS`."""
    seen: list = []

    async def judge(self: Judge, answer: Any, **_run: Any) -> Judgement:
        seen.append(answer)
        met = MARKS[answer.report.swatches[0]]
        return Judgement(tuple(Finding(name, name in met, "" if name in met else f"{name} fails") for name in self.criteria))

    monkeypatch.setattr(Judge, "judge", judge)
    return seen


def _best(*swatches: str, entry: str = "worker", above: tuple = (), pattern: Any = None, **more: Any) -> tuple[Any, Any]:
    pattern = pattern or BestOf(THREE, judge=JUDGE, required=("supported",))
    return _ask(_vote_door(pattern, {n: [_reports(one)] for n, one in enumerate(swatches, 1)}, entry, above, **more))


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_THE_ANSWER_THAT_MEETS_THE_MOST_CRITERIA_IS_RETURNED(entry: str, judged: list) -> None:
    above = (DISPATCH, AIMessage(content="Matched.")) if entry == "orchestrator" else ()
    run, spent = _best("silk", "poplin", "wool", entry=entry, above=above)

    (record,) = spent.patterns
    assert run.outcome is RunOutcome.COMPLETE and len(judged) == 3
    assert (record.pattern, record.agreed) == ("best_of", ()) and "attempt 2" in record.settled and "2 of 3" in record.settled
    assert _attempts(spent) == [(1, "a", "done"), (2, "b", "done"), (3, "c", "done")], "every attempt runs"
    assert all(a.judged.findings for a in record.attempts)
    if entry == "worker":
        assert run.state["structured_response"].swatches == ["poplin"]
    else:
        (handed,) = [m.content for m in run.state["messages"] if isinstance(m, ToolMessage) and m.name == "task"]
        assert json.loads(handed)["swatches"] == ["poplin"]


def test_ONE_THAT_MISSES_WHAT_IT_MUST_MEET_NEVER_WINS_HOWEVER_MUCH_ELSE_IT_MEETS(judged: list) -> None:
    run, _spent = _best("wool", "silk", "wool")  # wool meets two, but is not supported
    assert run.state["structured_response"].swatches == ["silk"]


def test_THE_ORDER_OF_THE_ANSWERS_DOES_NOT_CHANGE_WHICH_WINS(judged: list) -> None:
    for order in itertools.permutations(("wool", "silk", "poplin")):
        assert _best(*order)[0].state["structured_response"].swatches == ["poplin"], order


def test_AMONG_EQUALS_THE_MEMBER_NAMED_FIRST_WINS_WHOEVER_FINISHED_FIRST(judged: list) -> None:
    assert _best("denim", "poplin", "silk")[0].state["structured_response"].swatches == ["denim"]
    assert _best("poplin", "denim", "silk")[0].state["structured_response"].swatches == ["poplin"]


def test_EVERY_CRITERION_IS_REQUIRED_UNLESS_SOME_ARE_NAMED(judged: list) -> None:
    every = BestOf(THREE, judge=JUDGE)
    assert _best("poplin", "denim", "linen", pattern=every)[0].state["structured_response"].swatches == ["linen"]
    assert _best("poplin", "denim", "silk", pattern=every)[0].state["structured_response"] is None


def test_WHEN_NONE_IS_GOOD_ENOUGH_THE_CLOSEST_IS_TOLD_WITH_WHY_AND_NOT_AS_AN_ANSWER(judged: list) -> None:
    door = _vote_door(BestOf(MODELS, judge=JUDGE), {1: [_reports("silk")],
                                                    2: [_call("case_dossier", {"case": "1"}, "c1"), _reports("poplin")]})
    run, spent = _ask(door)
    said = run.state["messages"][-1].content
    assert run.outcome is RunOutcome.PARTIAL and run.state["structured_response"] is None
    assert "poplin" in said and "brief fails" in said and "silk" not in said and "not to be relied on" in said
    assert "fails" not in spent.patterns[0].settled and "poplin" not in spent.patterns[0].settled
    assert [len(a.evidence) for a in judged] == [0, 1], "each by what its own tools returned"


@pytest.mark.parametrize("why", ["objects", "raises"])
def test_WHAT_THE_PRODUCTS_OWN_CHECK_REJECTS_NEVER_WINS(why: str) -> None:
    def check(answer: Any) -> str | None:
        if why == "raises":
            raise KeyError("no such field")
        return "it names no mill"

    run, _spent = _best("poplin", "silk", pattern=BestOf(MODELS, judge=Judge(CRITERIA, check=check), required=("supported",)))
    assert run.state["structured_response"] is None and run.outcome is not RunOutcome.COMPLETE


def test_WHAT_NOBODY_COULD_JUDGE_NEVER_WINS() -> None:
    """The judge's calls come out of the run's budget, which the attempts have used."""
    run, spent = _best("poplin", "silk", pattern=BestOf(MODELS, judge=Judge(CRITERIA)), budget=RunBudget(model_calls=4, reserve=1))
    assert run.state["structured_response"] is None
    assert "budget" in run.state["messages"][-1].content, "and it says so"
    assert all(finding.met is None for a in spent.patterns[0].attempts for finding in a.judged.findings)


def test_ONE_AGENT_MAY_TRY_SEVERAL_TIMES_AND_A_FAILURE_COSTS_ONLY_ITS_OWN_ATTEMPT(judged: list) -> None:
    pattern = BestOf({"a": THREE["a"]}, judge=JUDGE, required=("supported",), times=3, temperature=0.7)
    run, spent = _ask(_vote_door(pattern, {1: [_reports("silk")], 2: [RuntimeError("down")], 3: [_reports("poplin")]}))
    assert run.state["structured_response"].swatches == ["poplin"] and len(judged) == 2
    assert [a.outcome for a in spent.patterns[0].attempts] == ["done", "failed", "done"]


def test_A_BLOCKED_ATTEMPT_ASKS_THE_PERSON_ONLY_WHEN_NO_ANSWER_IS_GOOD_ENOUGH(judged: list) -> None:
    def ask(answer: str) -> Any:
        pattern = BestOf(MODELS, judge=JUDGE, required=("supported",))
        return _ask(_vote_door(pattern, {1: [_blocked()], 2: [_reports(answer)]}))[0].state["structured_response"]

    assert ask("silk").swatches == ["silk"]
    assert ask("wool").need == "Which season?"


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_A_PAUSE_IN_ONE_ATTEMPT_KEEPS_THE_OTHERS_AND_JUDGES_THEM_ONCE(entry: str, judged: list) -> None:
    above = (DISPATCH, AIMessage(content="Matched.")) if entry == "orchestrator" else ()
    door = _vote_door(BestOf(MODELS, judge=JUDGE, required=("supported",)),
                      {1: [_reports("poplin")], 2: [_call("ask_the_mill", {"mill": "Brightloom"}, "a1"), _reports("silk")]},
                      entry, above, tools=[ask_the_mill], surface=NoOperations())
    paused, _spent = _ask(door)
    assert paused.outcome is RunOutcome.WAITING_ON_A_PERSON and not judged
    done = asyncio.run(door.answer(_a_context(), "r", "yes"))
    assert done.outcome is RunOutcome.COMPLETE and len(judged) == 2 and [n for n, _m in door.asked].count(1) == 1


@pytest.mark.parametrize(("wrong", "says"), [
    ({"members": {"a": "deepseek-flash"}}, "two attempts"),
    ({"required": ()}, "at least one"),
    ({"required": ("supported", "colourful")}, "colourful"),
    ({"members": {"judge": "deepseek-flash", "b": "qwen4-35b"}}, "judge"),
])
def test_ONE_THAT_CANNOT_WORK_IS_REFUSED(wrong: dict, says: str) -> None:
    with pytest.raises(ValueError, match=says):
        BestOf(**{"members": MODELS, "judge": JUDGE, **wrong})
