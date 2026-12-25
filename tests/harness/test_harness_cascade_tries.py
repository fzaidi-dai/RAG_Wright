"""WP-9: a `Cascade` of any number of models, each of which may try again with what the judge said of its report.

Driven through the real builders at both entries, with scripted models. What a cascade of two members that each try once
does is in `test_harness_cascade.py`, and is unchanged.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from rag_wright.harness import Cascade, Checked, Finding, Judge, Judgement, Route, RunBudget, RunOutcome
from tests.harness.fabric import _a_context
from tests.harness.precedents import _call
from tests.harness.test_harness_cascade import DOSSIER, _around, _blocked, _no_wool, _offers
from tests.harness.test_harness_patterns import DISPATCH, NoOperations, _ask, _door, _reports, ask_the_mill

THREE = {"small": "deepseek-flash", "middle": "qwen4-35b", "large": "qwen3.8-27b-modal"}
TWO = {"small": THREE["small"], "large": THREE["large"]}
ONE = {"only": THREE["small"]}
CRITERIA = {"supported": "Every swatch is in a tool's result.", "complete": "No match is left out."}


def _only_poplin(answer: Checked) -> str | None:
    return None if answer.report.swatches == ["poplin"] else f"{answer.report.swatches[0]} is not what was asked for"


def _said(*swatches: str) -> list:
    return [_reports(one, ident=f"r{n}") for n, one in enumerate(swatches, 1)]


def _tried(spent: Any) -> list:
    return [(a.number, a.member, a.outcome) for a in spent.patterns[0].attempts]


def _members(spent: Any) -> list:
    return [a.member for a in spent.patterns[0].attempts]


@pytest.fixture
def judge(monkeypatch: pytest.MonkeyPatch) -> Any:
    """`judge(wool={"supported": False}, ...)`: what is found of each answer, by its first swatch; the rest is met."""
    def build(**found: dict) -> Judge:
        async def judged(self: Judge, answer: Any, **_run: Any) -> Judgement:
            of = found.get(answer.report.swatches[0], {})
            nobody = of.get("nobody", False)
            return Judgement(tuple(Finding(name, None, "it was not judged: down", "nobody") if nobody else
                                   Finding(name, of.get(name, True), "" if of.get(name, True) else f"{name} fails", "llm")
                                   for name in self.criteria))
        monkeypatch.setattr(Judge, "judge", judged)
        return Judge(CRITERIA)
    return build


# --- who tries, and how often ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_A_TASK_MOVES_UP_THROUGH_EVERY_MODEL_UNTIL_ONE_IS_ACCEPTED(entry: str) -> None:
    before, after = _around(entry)
    run, spent = _ask(_door(Cascade(THREE, check=_only_poplin), *before, *_said("wool", "silk", "poplin"), *after, entry=entry))
    assert run.outcome is RunOutcome.COMPLETE
    assert _tried(spent) == [(1, "small", "done"), (2, "middle", "done"), (3, "large", "done")]
    if entry == "worker":
        assert run.state["structured_response"].swatches == ["poplin"]


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_A_REJECTED_MODEL_TRIES_AGAIN_IN_ITS_OWN_CONVERSATION_WITH_THE_REASON(entry: str) -> None:
    before, after = _around(entry)
    door = _door(Cascade(ONE, check=_only_poplin, tries=2), *before, DOSSIER, *_said("wool", "poplin"), *after, entry=entry)
    offers = _offers(door)
    run, spent = _ask(door)

    assert run.outcome is RunOutcome.COMPLETE and _tried(spent) == [(1, "only", "done"), (2, "only", "done")]
    second = offers[2 + len(before)]
    assert any(isinstance(m, ToolMessage) and "420" in m.content for m in second), "it has what its tools returned"
    assert isinstance(second[-1], HumanMessage) and "wool is not what was asked for" in second[-1].content
    first, again = spent.patterns[0].attempts
    assert (first.model_calls, again.model_calls) == (2, 1) and "wool" not in again.why and "again" in again.why
    if entry == "worker":
        mine = [m.content for m in run.state["messages"] if isinstance(m, HumanMessage)]
        assert mine == ["Match poplin."], "the person's conversation does not show what the check said"


def test_ONE_THAT_TRIES_AGAIN_IS_ASKED_FOR_THE_WHOLE_REPORT() -> None:
    """Asked only to correct it, a model reported the corrected part and lost what was right (WP-10b)."""
    from rag_wright.harness.patterns import _rejected

    told = _rejected("its report did not pass the check: the second weight is wrong.")
    assert told.startswith("Your report was not accepted: the second weight is wrong.")
    assert "replaces the last one" in told and "what was already right" in told


def test_EACH_MODEL_HAS_ITS_TRIES_AND_THEN_THE_NEXT_ONE_DOES() -> None:
    _run, spent = _ask(_door(Cascade(TWO, check=_only_poplin, tries=2), *_said("wool", "silk", "felt", "poplin")))
    assert _members(spent) == ["small", "small", "large", "large"]


def test_THE_TOTAL_IS_NEVER_PASSED_AND_EVERY_LATER_MODEL_KEEPS_A_TRY() -> None:
    door = _door(Cascade(THREE, check=_only_poplin, tries=3, max_tries=4), *_said("a", "b", "c", "d"))
    run, spent = _ask(door)
    assert _members(spent) == ["small", "small", "middle", "large"] and run.outcome is RunOutcome.PARTIAL


def test_A_RETRY_THAT_CHANGES_NOTHING_MOVES_UP_AT_ONCE() -> None:
    _run, spent = _ask(_door(Cascade(TWO, check=_only_poplin, tries=3), *_said("wool", "wool", "poplin")))
    assert _members(spent) == ["small", "small", "large"]


@pytest.mark.parametrize("first", [RuntimeError("down"), _blocked()], ids=["failed", "blocked"])
def test_A_MODEL_THAT_FAILED_OR_IS_BLOCKED_IS_NOT_ASKED_AGAIN(first: Any) -> None:
    _run, spent = _ask(_door(Cascade(TWO, check=_only_poplin, tries=3), first, *_said("poplin")))
    assert _members(spent) == ["small", "large"]


def test_ONE_THE_BUDGET_CANNOT_PAY_FOR_IS_NOT_STARTED_AND_THE_RECORD_SAYS_SO() -> None:
    run, spent = _ask(_door(Cascade(ONE, check=_only_poplin, tries=3), *_said("wool"), budget=RunBudget(model_calls=4, reserve=1)))
    (only,) = spent.patterns[0].attempts
    assert "budget" in only.not_accepted and run.state["structured_response"] is None


def test_THE_CALL_CAP_IS_EACH_ATTEMPTS_OWN() -> None:
    run, spent = _ask(_door(Cascade(ONE, check=_only_poplin, tries=2), DOSSIER, *_said("wool", "poplin"), policy={"model_calls": 2}))
    assert run.outcome is RunOutcome.COMPLETE and len(_members(spent)) == 2


# --- what the next one is told --------------------------------------------------------------------------------------


def test_THE_NEXT_MODEL_IS_TOLD_WHY_EVERY_ATTEMPT_WAS_REJECTED_AND_WHAT_ALL_THEIR_TOOLS_RETURNED() -> None:
    other = _call("case_dossier", {"case": "2"}, "c2")
    door = _door(Cascade(THREE, check=_only_poplin, tries=2, max_tries=4), DOSSIER, _reports("wool"), _reports("silk", ident="r2"),
                 other, _reports("felt", ident="r3"), _reports("poplin", ident="r4"))
    offers = _offers(door)
    run, spent = _ask(door)

    assert _members(spent) == ["small", "small", "middle", "large"] and run.outcome is RunOutcome.COMPLETE
    (brief,) = [m.content for m in offers[-1] if m.type != "system"]
    assert brief.startswith("Match poplin.") and brief.count("Match poplin.") == 1
    for told in ("wool is not", "silk is not", "felt is not", '{"case": "1"}', '{"case": "2"}', '"felt"'):
        assert told in brief, (told, brief)
    assert '["wool"]' not in brief, "the last report only"


def test_A_CHECK_IS_GIVEN_THE_EVIDENCE_OF_EVERY_ATTEMPT() -> None:
    seen: list = []

    def check(answer: Checked) -> str | None:
        seen.append([call.arguments["case"] for call in answer.evidence])
        return _only_poplin(answer)

    _ask(_door(Cascade(TWO, check=check, tries=2), DOSSIER, *_said("wool"), _call("case_dossier", {"case": "2"}, "c2"),
               _reports("silk", ident="r2"), _reports("poplin", ident="r3")))
    assert seen == [["1"], ["1", "2"], ["1", "2"]]


# --- when nobody passes ---------------------------------------------------------------------------------------------


def test_WHEN_NONE_PASSES_THE_CLOSEST_IS_TOLD_WITH_WHY(judge: Any) -> None:
    check = judge(wool={"complete": False}, silk={"supported": False, "complete": False})
    run, spent = _ask(_door(Cascade(TWO, check=check), DOSSIER, *_said("wool", "silk")))
    said = run.state["messages"][-1].content
    assert run.outcome is RunOutcome.PARTIAL and run.state["structured_response"] is None
    assert '"wool"' in said and "complete fails" in said and '"silk"' not in said and "supported fails" not in said
    assert "`complete`" in spent.patterns[0].settled, "both missed it: the criterion or the judge may be wrong"


def test_A_MODEL_THAT_WAS_NOT_JUDGED_SAYS_NOTHING_OF_THE_JUDGE(judge: Any) -> None:
    missed = {"complete": False}
    _run, spent = _ask(_door(Cascade(THREE, check=judge(wool=missed, silk=missed)), DOSSIER, _blocked(), *_said("wool", "silk")))
    assert _members(spent) == ["small", "middle", "large"] and spent.patterns[0].settled == ""


def test_MODELS_THAT_MISS_DIFFERENT_CRITERIA_DO_NOT_PUT_THE_JUDGE_IN_DOUBT(judge: Any) -> None:
    check = judge(wool={"complete": False}, silk={"supported": False})
    _run, spent = _ask(_door(Cascade(TWO, check=check), DOSSIER, *_said("wool", "silk")))
    assert spent.patterns[0].settled == ""


def test_A_JUDGE_THAT_CANNOT_BE_ASKED_ENDS_IT_BECAUSE_NO_OTHER_ANSWER_COULD_BE_JUDGED(judge: Any) -> None:
    run, spent = _ask(_door(Cascade(THREE, check=judge(wool={"nobody": True}), tries=2), DOSSIER, *_said("wool")))
    assert _members(spent) == ["small"] and run.outcome is RunOutcome.PARTIAL
    assert "could not be asked" in spent.patterns[0].attempts[0].not_accepted


def test_WHAT_THE_JUDGE_CANNOT_TELL_OF_ONE_MODEL_IS_TRIED_ON_ANOTHER_AND_THEN_NO_FURTHER(judge: Any) -> None:
    """The first may not have looked; when a second leaves the judge as unable, the evidence is not to be had."""
    unsure = {"supported": None}
    run, spent = _ask(_door(Cascade(THREE, check=judge(wool=unsure, silk=unsure)), DOSSIER, *_said("wool", "silk")))
    assert _members(spent) == ["small", "middle"] and run.outcome is RunOutcome.PARTIAL
    assert "cannot tell" in spent.patterns[0].attempts[1].not_accepted

    _run, spent = _ask(_door(Cascade(THREE, check=judge(wool=unsure, silk={"supported": False})), DOSSIER,
                             *_said("wool", "silk", "poplin")))
    assert _members(spent) == ["small", "middle", "large"], "known to be wrong is not unable to tell"


# --- a person, a restart and a route --------------------------------------------------------------------------------


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_A_QUESTION_ASKED_IN_A_RETRY_RESUMES_THERE_WITH_ALL_THAT_WAS_FOUND(entry: str) -> None:
    before, after = _around(entry)
    door = _door(Cascade(TWO, check=_only_poplin, tries=2), *before, *_said("wool"),
                 _call("ask_the_mill", {"mill": "Brightloom"}, "a1"), _reports("poplin", ident="r2"), *after, entry=entry,
                 tools=[ask_the_mill], surface=NoOperations())
    paused, spent = _ask(door)
    assert "Brightloom" in paused.waiting_on.question
    done = asyncio.run(door.answer(_a_context(), "r", "yes"))
    assert done.outcome is RunOutcome.COMPLETE
    assert [(a.number, a.member, a.outcome, a.model_calls) for a in spent.patterns[0].attempts] == [
        (1, "small", "done", 1), (2, "small", "done", 2)]


def test_ONE_MODEL_THAT_IS_BLOCKED_ASKS_THE_PERSON() -> None:
    run, _spent = _ask(_door(Cascade(ONE, check=_only_poplin, tries=2), _blocked()))
    assert run.state["structured_response"].need == "Which season?"


def test_THE_CHEAP_MODEL_A_ROUTE_CHOSE_IS_THE_ONE_THAT_TRIES_AGAIN() -> None:
    cheap = Route({"a": THREE["small"], "b": THREE["middle"]}, default="a", choose=lambda task: "b")
    _run, spent = _ask(_door(Cascade({"cheap": cheap, "large": THREE["large"]}, check=_only_poplin, tries=2),
                             *_said("wool", "silk", "poplin")))
    assert _members(spent) == ["b", "b", "large"]


def test_THE_DECISION_RECORD_HAS_ONE_DISPATCH_HOWEVER_OFTEN_IT_IS_TRIED() -> None:
    from rag_wright.harness import thread_for

    door = _door(Cascade(TWO, check=_only_poplin, tries=2), DISPATCH, *_said("wool", "silk", "poplin"),
                 AIMessage(content="Matched."), entry="orchestrator")
    door._agent(_a_context(), "r")
    thread = thread_for(_a_context(), "r")
    ledger = door._carried[thread]["ledger"].of(thread)
    asyncio.run(door.ask(_a_context(), "Match poplin.", run_id="r"))
    assert ledger.dispatched().count("matcher") == 1 and not ledger.by_point("D3")


@pytest.mark.parametrize("last", ["poplin", "silk"])
def test_A_JUDGED_TURN_HAS_THE_ANSWER_GIVEN_AND_NOT_THE_ONE_REJECTED(last: str, tmp_path: Any) -> None:
    from rag_wright.harness import FileTrajectories, RunVerdict, judged_turns, record_verdict, register_trajectory_store

    register_trajectory_store(FileTrajectories(tmp_path))
    try:
        _ask(_door(Cascade(ONE, check=_only_poplin, tries=2), DOSSIER, *_said("wool", last)))
        record_verdict(_a_context().scope, "r", RunVerdict(passed=False, by="a reviewer", why="No."))
        (turn,) = judged_turns(_a_context().scope)
    finally:
        register_trajectory_store(None)
    if last == "poplin":
        assert json.loads(turn.answer)["swatches"] == ["poplin"]
    else:
        assert "not to be relied on" in turn.answer


# --- what is refused ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("wrong", "says"), [
    ({"members": ONE}, "two members"),
    ({"members": ONE, "tries": 2}, "check"),
    ({"members": TWO, "tries": 0, "check": _no_wool}, "at least one"),
    ({"members": THREE, "max_tries": 2, "check": _no_wool}, "max_tries"),
    ({"members": {"cheap": Route(TWO, default="small", choose=lambda t: None)}, "tries": 2, "check": _no_wool}, "Route"),
    ({"members": {"cheap": Route(TWO, default="small", choose=lambda t: None), "middle": "x", "large": "y"}}, "large"),
])
def test_ONE_THAT_CANNOT_WORK_IS_REFUSED(wrong: dict, says: str) -> None:
    with pytest.raises(ValueError, match=says):
        Cascade(**wrong)
