"""WP-10: a `Cascade` whose first step is a `Vote`: cheap models answer together, and the stronger one gets the task when
they do not agree, or when the answer they agree on is rejected.

Each of the vote's attempts has a script of its own, by its number, and the later members read from `above`.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from rag_wright.harness import BestOf, Cascade, Checked, Judge, Route, RunBudget, RunOutcome, Vote
from tests.harness.fabric import _a_context
from tests.harness.precedents import _call
from tests.harness.test_harness_cascade import _offers
from tests.harness.test_harness_patterns import DISPATCH, MODELS, NoOperations, _ask, _reports, _told, ask_the_mill
from tests.harness.test_harness_vote import SAME, THREE, _blocked, _vote_door

STRONG = "qwen/qwen3.7-plus"
VOTE = Vote(THREE, same=SAME)


def _no_wool(answer: Checked) -> str | None:
    return "wool was not asked for" if "wool" in answer.report.swatches else None


def _cascade(vote: Vote = VOTE, **settings: Any) -> Cascade:
    return Cascade({"cheap": vote, "strong": STRONG}, **settings)


def _look(case: str) -> AIMessage:
    return _call("case_dossier", {"case": case}, f"c{case}")


def _door(pattern: Any, votes: dict, *strong: Any, entry: str = "worker", **more: Any) -> Any:
    above = (DISPATCH, *strong, AIMessage(content="Matched.")) if entry == "orchestrator" else strong
    return _vote_door(pattern, votes, entry, above, **more)


def _votes(*swatches: str) -> dict:
    return {n: [_reports(one)] for n, one in enumerate(swatches, 1)}


def _records(spent: Any) -> tuple[Any, Any]:
    (cascade,) = [r for r in spent.patterns if not r.within]
    (vote,) = [r for r in spent.patterns if r.within]
    return cascade, vote


def _handed(run: Any, entry: str) -> list:
    if entry == "worker":
        return run.state["structured_response"].swatches
    (handed,) = [m.content for m in run.state["messages"] if isinstance(m, ToolMessage) and m.name == "task"]
    return json.loads(handed)["swatches"]


# --- when it moves up, and when it does not -------------------------------------------------------------------------


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
@pytest.mark.parametrize("check", [None, _no_wool], ids=["no check", "accepted"])
def test_A_MAJORITY_NOBODY_REJECTS_IS_THE_ANSWER_AND_THE_STRONG_MODEL_NEVER_RUNS(entry: str, check: Any) -> None:
    run, spent = _ask(_door(_cascade(check=check), _votes("poplin", "poplin"), entry=entry))
    cascade, vote = _records(spent)
    assert run.outcome is RunOutcome.COMPLETE and _handed(run, entry) == ["poplin"]
    assert [(a.member, a.outcome) for a in cascade.attempts] == [("cheap", "done")] and "matcher/strong" not in spent.tiers
    assert vote.within == "cheap" and vote.agreed == (1, 2) and [a.member for a in vote.attempts] == ["a", "b"]


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_A_MAJORITY_THE_CHECK_REJECTS_GOES_TO_THE_STRONG_MODEL_WITH_THE_REASON(entry: str) -> None:
    """Agreement is not correctness: a mistake every attempt makes wins its vote."""
    door = _door(_cascade(check=_no_wool), _votes("wool", "wool"), _reports("poplin", ident="s1"), entry=entry)
    offers = _offers(door)
    run, spent = _ask(door)
    cascade, vote = _records(spent)
    assert run.outcome is RunOutcome.COMPLETE and _handed(run, entry) == ["poplin"]
    assert [a.member for a in cascade.attempts] == ["cheap", "strong"] and vote.agreed == (1, 2)
    assert "wool was not asked for" in cascade.attempts[0].not_accepted and "wool" not in cascade.attempts[1].why
    assert "wool was not asked for" in _strong_was_told(offers)


def _strong_was_told(offers: list) -> str:
    """The brief the strong model was given."""
    return next(str(m.content) for messages in offers for m in messages
                if isinstance(m, HumanMessage) and "earlier_attempt" in str(m.content))


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_CHEAP_MODELS_THAT_DISAGREE_MOVE_UP_ONCE_WITH_ALL_THEY_ANSWERED_AND_FOUND(entry: str) -> None:
    votes = {1: [_look("1"), _reports("wool")], 2: [_look("1"), _reports("silk")], 3: [_look("2"), _reports("felt")]}
    door = _door(_cascade(), votes, _reports("poplin", ident="s1"), entry=entry)
    offers = _offers(door)
    run, spent = _ask(door)
    cascade, vote = _records(spent)
    assert run.outcome is RunOutcome.COMPLETE and _handed(run, entry) == ["poplin"]
    assert [a.member for a in cascade.attempts] == ["cheap", "strong"] and "no majority" in vote.settled
    brief = _strong_was_told(offers)
    for told in ("Match poplin.", "no majority", '"wool"', '"silk"', '"felt"', '{"case": "2"}'):
        assert told in brief, (told, brief)
    assert brief.count('{"case": "1"}') == 1, "what two attempts both looked up is told once"


def test_THE_MAJORITY_IS_JUDGED_BY_WHAT_ITS_OWN_TOOLS_RETURNED() -> None:
    seen: list = []

    def check(answer: Checked) -> str | None:
        seen.append((answer.member, [c.arguments["case"] for c in answer.evidence]))
        return _no_wool(answer)

    votes = {1: [_look("1"), _reports("silk")], 2: [_look("2"), _reports("wool")], 3: [_look("3"), _reports("wool")]}
    _ask(_door(_cascade(check=check), votes, _reports("poplin", ident="s1")))
    assert seen == [("cheap", ["2"]), ("strong", ["1", "2", "3"])], "the strong model was given all of it"


@pytest.mark.parametrize("votes", [{n: [RuntimeError("down")] for n in (1, 2, 3)}, {n: [_blocked()] for n in (1, 2, 3)}],
                         ids=["all failed", "all blocked"])
def test_A_VOTE_THAT_GIVES_NO_ANSWER_MOVES_UP(votes: dict) -> None:
    run, spent = _ask(_door(_cascade(), votes, _reports("poplin", ident="s1")))
    assert _records(spent)[0].attempts[-1].member == "strong" and run.state["structured_response"].swatches == ["poplin"]


def test_WHAT_VOTES_THAT_ALL_FAILED_HAD_CALLED_IS_TOLD_BECAUSE_IT_MAY_HAVE_CHANGED_SOMETHING() -> None:
    door = _door(_cascade(), {n: [_look(str(n)), RuntimeError("down")] for n in (1, 2, 3)}, _reports("poplin", ident="s1"))
    offers = _offers(door)
    _ask(door)
    told = _strong_was_told(offers)
    assert '{"case": "1"}' in told and '{"case": "2"}' in told and "It called no tool" not in told, told


# --- tries, budget and cost -----------------------------------------------------------------------------------------


def test_A_VOTE_IS_ONE_TRY_AND_IS_NOT_HELD_AGAIN() -> None:
    """It has several attempts of its own; the later members try as often as they may."""
    door = _door(_cascade(check=_no_wool, tries=2), _votes("wool", "wool"), _reports("wool", "a", ident="s1"),
                 _reports("poplin", ident="s2"))
    run, spent = _ask(door)
    assert [(a.number, a.member) for a in _records(spent)[0].attempts] == [(1, "cheap"), (2, "strong"), (3, "strong")]
    assert run.outcome is RunOutcome.COMPLETE


def test_THE_VOTES_COST_IS_THE_CASCADES_FIRST_ATTEMPTS_AND_IS_NOT_COUNTED_BESIDE_IT() -> None:
    _run, spent = _ask(_door(_cascade(), {1: [_look("1"), _reports("poplin")], 2: [_reports("poplin")]}))
    cascade, vote = _records(spent)
    assert cascade.attempts[0].model_calls == sum(a.model_calls for a in vote.attempts) == 3
    assert cascade.attempts[0].model_id is None


def test_WHEN_THE_BUDGET_LEAVES_NO_ROOM_TO_MOVE_UP_THE_COMPETING_ANSWERS_ARE_TOLD() -> None:
    run, spent = _ask(_door(_cascade(Vote(MODELS, same=SAME)), _votes("wool", "silk"), budget=RunBudget(model_calls=4, reserve=1)))
    said = run.state["messages"][-1].content
    assert run.outcome is RunOutcome.PARTIAL and run.state["structured_response"] is None
    assert '"wool"' in said and '"silk"' in said and "budget" in _records(spent)[0].attempts[0].not_accepted


def test_WHEN_THE_STRONG_MODEL_IS_REJECTED_TOO_NOTHING_IS_HANDED_UP_AS_GOOD() -> None:
    run, _spent = _ask(_door(_cascade(check=_no_wool), _votes("wool", "wool"), _reports("wool", "b", ident="s1")))
    assert run.outcome is RunOutcome.PARTIAL and run.state["structured_response"] is None


# --- a person, and what is told -------------------------------------------------------------------------------------


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_A_QUESTION_ASKED_IN_ONE_VOTE_KEEPS_THE_OTHERS(entry: str) -> None:
    votes = {1: [_reports("poplin")], 2: [_call("ask_the_mill", {"mill": "Brightloom"}, "a1"), _reports("poplin")]}
    door = _door(_cascade(check=_no_wool), votes, entry=entry, tools=[ask_the_mill], surface=NoOperations())
    paused, spent = _ask(door)
    assert "Brightloom" in paused.waiting_on.question
    done = asyncio.run(door.answer(_a_context(), "r", "yes"))
    assert done.outcome is RunOutcome.COMPLETE and _handed(done, entry) == ["poplin"]
    cascade, vote = _records(spent)
    assert [n for n, _m in door.asked].count(1) == 1 and vote.agreed == (1, 2) and len(cascade.attempts) == 1


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_A_QUESTION_ASKED_BY_THE_STRONG_MODEL_DOES_NOT_HOLD_THE_VOTE_AGAIN(entry: str) -> None:
    door = _door(_cascade(check=_no_wool), _votes("wool", "wool"), _call("ask_the_mill", {"mill": "Brightloom"}, "a1"),
                 _reports("poplin", ident="s1"), entry=entry, tools=[ask_the_mill], surface=NoOperations())
    paused, _spent = _ask(door)
    assert paused.outcome is RunOutcome.WAITING_ON_A_PERSON
    done = asyncio.run(door.answer(_a_context(), "r", "yes"))
    assert done.outcome is RunOutcome.COMPLETE and _handed(done, entry) == ["poplin"]
    assert sorted(n for n, _m in door.asked if n) == [1, 2]


def test_A_QUESTION_THE_STRONG_MODEL_SETTLED_IS_NOT_OWED_AN_ANSWER_BY_THE_NEXT_TASK() -> None:
    """The votes that were blocked asked nobody: the next task starts with a vote, as any other."""
    again = _call("task", {"description": "Match twill.", "subagent_type": "matcher"}, "t2")
    votes = {1: [_blocked(), _reports("twill")], 2: [_blocked(), _reports("twill")], 3: [_blocked()]}
    door = _vote_door(_cascade(), votes, "orchestrator",
                      (DISPATCH, _reports("poplin", ident="s1"), again, AIMessage(content="Matched.")))
    run, spent = _ask(door)
    assert run.outcome is RunOutcome.COMPLETE
    assert [[a.member for a in r.attempts] for r in spent.patterns if not r.within] == [["cheap", "strong"], ["cheap"]]


def test_A_CLIENT_IS_TOLD_OF_THE_STEP_AND_OF_EACH_VOTE_IN_IT() -> None:
    events = _told(_door(_cascade(check=_no_wool), _votes("wool", "wool"), _reports("poplin", ident="s1")))
    assert sorted(e.data["member"] for e in events if e.name == "member") == ["a", "b", "cheap", "strong"]
    records = [json.loads(json.dumps(e.data)) for e in events if e.name == "dispatch"]
    assert {r["pattern"]: r["within"] for r in records} == {"cascade": "", "vote": "cheap"}


def test_THE_DECISION_RECORD_HOLDS_ONE_DISPATCH_AND_THE_LAST_REPORT() -> None:
    from rag_wright.harness import thread_for

    door = _door(_cascade(check=_no_wool), _votes("wool", "wool"), _reports("poplin", ident="s1"), entry="orchestrator")
    door._agent(_a_context(), "r")
    thread = thread_for(_a_context(), "r")
    ledger = door._carried[thread]["ledger"].of(thread)
    asyncio.run(door.ask(_a_context(), "Match poplin.", run_id="r"))
    assert ledger.dispatched().count("matcher") == 1 and not ledger.by_point("D3")
    assert [d.chose for d in ledger.by_point("D7")] == ["done"]


@pytest.mark.parametrize("rejected", [True, False])
def test_A_JUDGED_TURN_HAS_THE_ANSWER_THE_CASCADE_GAVE(rejected: bool, tmp_path: Any) -> None:
    from rag_wright.harness import FileTrajectories, RunVerdict, judged_turns, record_verdict, register_trajectory_store

    register_trajectory_store(FileTrajectories(tmp_path))
    try:
        _ask(_door(_cascade(check=_no_wool), _votes("wool", "wool") if rejected else _votes("silk", "poplin", "poplin"),
                   *([_reports("poplin", ident="s1")] if rejected else [])))
        record_verdict(_a_context().scope, "r", RunVerdict(passed=False, by="a reviewer", why="No."))
        (turn,) = judged_turns(_a_context().scope)
    finally:
        register_trajectory_store(None)
    assert json.loads(turn.answer)["swatches"] == ["poplin"]


# --- what is refused, and warned of ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("members", "says"), [
    ({"strong": STRONG, "votes": VOTE}, "first member"),
    ({"votes": VOTE}, "moves up to"),
    ({"votes": VOTE, "a": STRONG}, "'a' names both"),
    ({"votes": BestOf(MODELS, judge=Judge({"x": "y"})), "strong": STRONG}, "pattern of its own"),
    ({"votes": VOTE, "same": STRONG}, "same"),
])
def test_ONE_THAT_CANNOT_WORK_IS_REFUSED(members: dict, says: str) -> None:
    with pytest.raises(ValueError, match=says):
        Cascade(members, check=_no_wool, tries=2)


def test_SAYING_THE_CASCADE_IS_SAFE_TO_REPEAT_SAYS_IT_OF_ITS_VOTE(caplog: pytest.LogCaptureFixture) -> None:
    from rag_wright.harness.patterns import _warn_it_may_repeat

    for safe, warned in ((True, 0), (False, 1)):
        _warn_it_may_repeat.cache_clear()
        caplog.clear()
        _door(_cascade(repeat_safe=safe), {})._agent(_a_context(), f"r{safe}")
        assert len([r for r in caplog.records if "repeat_safe" in r.getMessage()]) == warned


def test_A_ROUTE_STILL_CHOOSES_ONE_AND_DOES_NOT_VOTE() -> None:
    cheap = Route(MODELS, default="small", choose=lambda task: "small")
    assert Cascade({"cheap": cheap, "strong": STRONG}).members["cheap"] is cheap
