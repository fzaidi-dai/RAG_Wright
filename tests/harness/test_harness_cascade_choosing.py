"""WP-4b: a `Cascade` whose first member is a `Route`: one of several cheap members tries, then one move up."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from rag_wright.harness import Cascade, Chosen, Route, RunBudget, RunOutcome, worker_spec
from tests.harness.fabric import FabricFindings, _a_context
from tests.harness.precedents import _call
from tests.harness.test_harness_cascade import _around, _blocked, _no_wool
from tests.harness.test_harness_patterns import DISPATCH, _ask, _door, _reports, _told

CHEAP = {"plain": "deepseek-flash", "weaves": "qwen/qwen3.8-27b"}
STRONG = "qwen3.8-27b-or"


def _choosing(choose: Any = lambda task: Chosen("weaves", "it is about a weave"), **kw: Any) -> Cascade:
    return Cascade({"cheap": Route(CHEAP, default="plain", choose=choose), "strong": STRONG}, **kw)


def _again(what: str, ident: str) -> AIMessage:
    return _call("task", {"description": what, "subagent_type": "matcher"}, ident)


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_THE_CHOSEN_MEMBER_TRIES_AND_ONLY_IT_WHEN_ITS_ANSWER_IS_ACCEPTED(entry: str) -> None:
    before, after = _around(entry)
    run, spent = _ask(_door(_choosing(check=_no_wool), *before, _reports("poplin"), *after, entry=entry))

    assert run.outcome is RunOutcome.COMPLETE
    (record,) = spent.patterns
    assert (record.pattern, record.members) == ("cascade", ("plain", "weaves", "strong"))
    assert [(a.member, a.model_id, a.why, a.outcome) for a in record.attempts] == [
        ("weaves", CHEAP["weaves"], "it is about a weave", "done")]
    assert {t for t in spent.tiers if t.startswith("matcher/")} == {"matcher/weaves"}


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
@pytest.mark.parametrize(("first", "outcome"), [
    (_reports("wool"), "done"), (_blocked(), "blocked"), (RuntimeError("down"), "failed"),
], ids=["rejected", "blocked", "failed"])
def test_IT_MOVES_UP_ONCE_AND_NEVER_TO_ANOTHER_CHEAP_MEMBER(entry: str, first: Any, outcome: str) -> None:
    before, after = _around(entry)
    run, spent = _ask(_door(_choosing(check=_no_wool), *before, first, _reports("poplin", ident="r2"), *after, entry=entry))

    assert run.outcome is RunOutcome.COMPLETE
    (record,) = spent.patterns
    assert [(a.member, a.outcome) for a in record.attempts] == [("weaves", outcome), ("strong", "done")]
    assert record.attempts[0].why == "it is about a weave" and record.attempts[1].why.startswith("moved up from weaves")
    assert spent.tiers["matcher/strong"].model_calls == 1 and "matcher/plain" not in spent.tiers


def test_THE_STRONGER_MEMBER_RUNS_ONCE_EVEN_WHEN_ITS_ANSWER_IS_REJECTED_TOO() -> None:
    run, spent = _ask(_door(_choosing(check=_no_wool), _reports("wool"), _reports("wool", ident="r2")))
    assert run.outcome is RunOutcome.PARTIAL and run.state["structured_response"] is None
    assert [a.member for a in spent.patterns[0].attempts] == ["weaves", "strong"]


def test_A_ROUTE_THAT_CANNOT_CHOOSE_STARTS_AT_ITS_DEFAULT() -> None:
    def broken(task: Any) -> str:
        raise KeyError("no rule")

    _run, spent = _ask(_door(_choosing(broken), _reports("poplin")))
    (tried,) = spent.patterns[0].attempts
    assert tried.member == "plain" and "KeyError" in tried.why


def test_THE_ROUTE_IS_OFFERED_ITS_OWN_MEMBERS_AND_CANNOT_START_AT_THE_STRONGER_ONE() -> None:
    offered: list = []
    _run, spent = _ask(_door(_choosing(lambda task: offered.append(task.members) or "strong"), _reports("poplin")))
    assert offered == [("plain", "weaves")] and spent.patterns[0].attempts[0].member == "plain"


def test_A_MOVE_UP_THE_BUDGET_CANNOT_PAY_FOR_IS_NOT_MADE() -> None:
    door = _door(_choosing(), _call("case_dossier", {"case": "1"}, "c1"), _blocked(), budget=RunBudget(model_calls=6, reserve=1))
    _run, spent = _ask(door)
    (tried,) = spent.patterns[0].attempts
    assert tried.member == "weaves" and "budget" in tried.not_accepted


# --- a question for the person --------------------------------------------------------------------------------------


def test_WHEN_BOTH_ARE_BLOCKED_THE_ANSWER_GOES_TO_THE_STRONGER_MEMBER() -> None:
    door = _door(_choosing(), DISPATCH, _blocked("Which season?"), _blocked("Summer or winter?", "b2"),
                 _again("Match poplin, for summer.", "t2"), _reports("poplin", ident="r2"),
                 _again("Match twill.", "t3"), _reports("twill", ident="r3"), AIMessage(content="Matched."),
                 entry="orchestrator")
    paused, spent = _ask(door)
    assert paused.waiting_on.question == "Summer or winter?"
    done = asyncio.run(door.answer(_a_context(), "r", "Summer"))

    assert done.outcome is RunOutcome.COMPLETE
    assert [[a.member for a in p.attempts] for p in spent.patterns] == [["weaves", "strong"], ["strong"], ["weaves"]]


def test_A_CHEAP_MEMBERS_OWN_QUESTION_IS_ANSWERED_TO_IT_WHATEVER_THE_ROUTE_WOULD_CHOOSE_NOW() -> None:
    """The answer arrives as a new dispatch with another brief, which the route could give to another member."""
    door = _door(_choosing(lambda task: "weaves" if "summer" not in task.brief else "plain", blocked_moves_up=False),
                 DISPATCH, _blocked("Which season?"), _again("Match poplin, for summer.", "t2"), _reports("poplin", ident="r2"),
                 _again("Match twill, for summer.", "t3"), _reports("twill", ident="r3"), AIMessage(content="Matched."),
                 entry="orchestrator")
    paused, spent = _ask(door)
    assert paused.waiting_on.question == "Which season?"
    asyncio.run(door.answer(_a_context(), "r", "Summer"))

    assert [[a.member for a in p.attempts] for p in spent.patterns] == [["weaves"], ["weaves"], ["plain"]], (
        "the answer goes to the member that asked, and the next task is chosen for afresh")


def test_AS_THE_WHOLE_AGENT_THE_NEXT_MESSAGE_STAYS_WITH_THE_MEMBER_THAT_HOLDS_THE_CONVERSATION() -> None:
    door = _door(_choosing(lambda task: "weaves" if "poplin" in task.brief else "plain"), _reports("poplin"),
                 _reports("twill", ident="r2"))
    _ask(door)
    _second, spent = _ask(door, "And twill?")
    assert [(a.member, a.why) for a in spent.patterns[0].attempts] == [("weaves", "it holds this conversation")]


# --- what is told, and what is refused ------------------------------------------------------------------------------


def test_A_CLIENT_SEES_THE_MEMBERS_THAT_RAN_AND_ONE_RECORD() -> None:
    events = _told(_door(_choosing(check=_no_wool), _reports("wool"), _reports("poplin", ident="r2")))
    assert [e.data["member"] for e in events if e.name == "member"] == ["weaves", "strong"]
    last = [json.loads(json.dumps(e.data)) for e in events if e.name == "dispatch"][-1]
    assert [a["why"] for a in last["attempts"]] == ["it is about a weave", "moved up from weaves: its report was rejected"]


@pytest.mark.parametrize(("build", "says"), [
    (lambda: Cascade({"cheap": STRONG, "strong": Route(CHEAP, default="plain", choose=lambda t: None)}), "first"),
    (lambda: Cascade({"cheap": Route({**CHEAP, "strong": "deepseek-flash"}, default="plain", choose=lambda t: None),
                      "strong": STRONG}), "strong"),
    (lambda: Cascade({"cheap": _choosing(), "strong": STRONG}), "pattern of its own"),
    (lambda: Route({"a": _choosing(), "b": STRONG}, default="b", choose=lambda t: None), "pattern of its own"),
    (lambda: Route({"a": Route(CHEAP, default="plain", choose=lambda t: None), "b": STRONG}, default="b",
                   choose=lambda t: None), "pattern of its own"),
], ids=["a route second", "one name twice", "a cascade in a cascade", "a cascade in a route", "a route in a route"])
def test_ANY_OTHER_NESTING_IS_REFUSED_WHEN_IT_IS_WRITTEN(build: Any, says: str) -> None:
    with pytest.raises(ValueError, match=says):
        build()


def test_A_CHEAP_MEMBER_THAT_RETURNS_ANOTHER_REPORT_IS_REFUSED() -> None:
    odd = worker_spec("odd", "d", "p", [], dict)
    with pytest.raises(ValueError, match="another report"):
        worker_spec("matcher", "d", "p", [], FabricFindings, pattern=Cascade(
            {"cheap": Route({"plain": "deepseek-flash", "odd": odd}, default="plain", choose=lambda t: None),
             "strong": STRONG}))
