"""WP-4: `Cascade`, the cheap member first and one move up when its attempt is not accepted (worker-patterns plan).

Driven through the real builders at both entries, with scripted models.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from rag_wright.harness import Cascade, Checked, Route, RunBudget, RunOutcome
from rag_wright.harness.patterns import brief_after
from tests.harness.fabric import _a_context
from tests.harness.precedents import _call
from tests.harness.test_harness_patterns import (DISPATCH, MODELS, NoOperations, _ask, _door, _reports, _told,
                                                 ask_the_mill)

DOSSIER = _call("case_dossier", {"case": "1"}, "c1")


def _blocked(need: str = "Which season?", ident: str = "b1") -> AIMessage:
    return _call("FabricFindings", {"status": "blocked", "need": need, "swatches": []}, ident)


def _around(entry: str, last: str = "Matched.") -> tuple[list, list]:
    return ([DISPATCH], [AIMessage(content=last)]) if entry == "orchestrator" else ([], [])


def _no_wool(answer: Checked) -> str | None:
    return "wool was not asked for" if "wool" in answer.report.swatches else None


def _offers(door: Any) -> list:
    """The messages of every model call, kept as the scripted model is asked."""
    seen: list = []
    kind = type(door.model)
    plain = kind._generate

    class Watched(kind):
        def _generate(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
            seen.append(list(messages))
            return plain(self, messages, *args, **kwargs)

    door.model = Watched(messages=door.model.messages, disable_streaming=True)
    return seen


# --- when it moves up, and when it does not -------------------------------------------------------------------------


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_AN_ACCEPTED_FIRST_ATTEMPT_NEVER_CALLS_THE_SECOND(entry: str) -> None:
    before, after = _around(entry)
    run, spent = _ask(_door(Cascade(MODELS, check=_no_wool), *before, _reports("poplin"), *after, entry=entry))

    assert run.outcome is RunOutcome.COMPLETE and "matcher/large" not in spent.tiers
    (record,) = spent.patterns
    assert (record.pattern, [(a.member, a.outcome, a.not_accepted) for a in record.attempts]) == (
        "cascade", [("small", "done", "")])


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
@pytest.mark.parametrize(("first", "outcome", "why"), [
    (_reports("wool"), "done", "wool was not asked for"),
    (_blocked(), "blocked", "Which season?"),
    (RuntimeError("the provider is down"), "failed", "RuntimeError"),
], ids=["rejected", "blocked", "failed"])
def test_AN_ATTEMPT_THAT_IS_NOT_ACCEPTED_MOVES_UP_ONCE(entry: str, first: Any, outcome: str, why: str) -> None:
    before, after = _around(entry)
    run, spent = _ask(_door(Cascade(MODELS, check=_no_wool), *before, DOSSIER, first, _reports("poplin", ident="r2"),
                            *after, entry=entry))

    (record,) = spent.patterns
    small, large = record.attempts
    assert (small.member, small.outcome, large.member, large.outcome) == ("small", outcome, "large", "done"), record
    assert why in small.not_accepted and not large.not_accepted, record
    assert large.why.startswith("moved up from small") and "wool" not in large.why and "season" not in large.why, (
        "`why` reaches Langfuse whatever is captured there, so it holds none of the report")
    assert run.outcome is RunOutcome.COMPLETE and spent.tiers["matcher/large"].model_calls == 1
    if entry == "worker":
        assert run.state["structured_response"].swatches == ["poplin"]
    else:
        (handed,) = [m.content for m in run.state["messages"] if isinstance(m, ToolMessage) and m.name == "task"]
        assert "poplin" in handed and "wool" not in handed


def test_AN_ATTEMPT_STOPPED_BY_ITS_CAP_MOVES_UP() -> None:
    door = _door(Cascade(MODELS), _call("case_dossier", {"case": "1"}, "c1"), _reports("poplin"), policy={"model_calls": 1})
    run, spent = _ask(door)

    small, large = spent.patterns[0].attempts
    assert (small.outcome, large.outcome) == ("cap", "done") and "calls" in small.not_accepted
    assert run.state["structured_response"].swatches == ["poplin"]


def test_WHEN_BOTH_FAIL_THE_WORKER_FAILS_AS_A_PLAIN_ONE_DOES() -> None:
    door = _door(Cascade(MODELS), RuntimeError("first"), RuntimeError("second"))
    with pytest.raises(RuntimeError, match="second"):
        _ask(door)


def test_AN_ANSWER_THE_LAST_MEMBER_DOES_NOT_GET_PAST_THE_CHECK_IS_NEVER_HANDED_UP_AS_GOOD() -> None:
    """The tier above, and a client, would otherwise read a rejected answer as a finished one."""
    run, spent = _ask(_door(Cascade(MODELS, check=_no_wool), DOSSIER, _reports("wool"), _reports("wool", ident="r2")))

    assert run.outcome is RunOutcome.PARTIAL and run.state["structured_response"] is None
    last = run.state["messages"][-1].content
    assert "wool was not asked for" in last and '"wool"' in last, "what it reported is told, as rejected"
    assert spent.patterns[0].attempts[1].not_accepted == "its report did not pass the check: wool was not asked for"


def test_A_CHECK_THAT_FAILS_ACCEPTS_NOTHING() -> None:
    def broken(answer: Checked) -> str | None:
        raise KeyError("no such field")

    run, spent = _ask(_door(Cascade(MODELS, check=broken), DOSSIER, _reports("a"), _reports("b", ident="r2")))
    assert run.outcome is RunOutcome.PARTIAL and "KeyError" in spent.patterns[0].attempts[0].not_accepted


def test_THE_CHECK_MAY_BE_ASYNC_AND_IS_TOLD_WHAT_IT_CHECKS() -> None:
    told: list = []

    async def check(answer: Checked) -> None:
        told.append(answer)

    _ask(_door(Cascade(MODELS, check=check), _reports("poplin")))
    (answer,) = told
    assert (answer.worker, answer.member, answer.brief, answer.context) == ("matcher", "small", "Match poplin.", _a_context())
    assert answer.report.swatches == ["poplin"]


def test_A_MOVE_UP_THE_BUDGET_CANNOT_PAY_FOR_IS_NOT_MADE_AND_SAYS_SO() -> None:
    door = _door(Cascade(MODELS), DOSSIER, _blocked(), budget=RunBudget(model_calls=6, reserve=1))
    run, spent = _ask(door)

    (small,) = spent.patterns[0].attempts
    assert "budget" in small.not_accepted and run.state["structured_response"].need == "Which season?"


# --- the brief ------------------------------------------------------------------------------------------------------


def test_THE_NEXT_MEMBER_GETS_A_BRIEF_AND_NOT_THE_HISTORY() -> None:
    door = _door(Cascade(MODELS, check=_no_wool), DOSSIER, _reports("wool"), _reports("poplin", ident="r2"))
    offers = _offers(door)
    run, _spent = _ask(door)

    (brief,) = [m for m in offers[2] if m.type != "system"]
    assert isinstance(brief, HumanMessage) and str(brief.content).startswith("Match poplin.")
    for told in ("wool was not asked for", '"wool"', 'case_dossier({"case": "1"})', "420"):
        assert told in brief.content, brief.content
    mine = [m for m in run.state["messages"] if isinstance(m, HumanMessage)]
    assert [m.content for m in mine] == ["Match poplin."], "the person's conversation does not show the brief"


def test_THE_BRIEF_IS_BOUNDED_AND_STILL_LISTS_EVERY_CALL() -> None:
    messages: list = [HumanMessage("Match.")]
    for n in range(12):
        messages += [_call("case_dossier", {"case": str(n)}, f"c{n}"),
                     ToolMessage(f"row {n} " + "x" * 5000, tool_call_id=f"c{n}", name="case_dossier")]
    messages += [_call("write_todos", {"todos": []}, "own"), ToolMessage("ok", tool_call_id="own", name="write_todos")]

    brief = brief_after("Match.", "it stopped", None, messages)

    assert len(brief) < 30_000 and "write_todos" not in brief
    assert all(f'case_dossier({{"case": "{n}"}})' in brief for n in range(12))
    assert "row 0 " in brief and "row 11 " not in brief and "too long to repeat here" in brief


def test_A_FAILED_ATTEMPTS_CALLS_ARE_IN_THE_BRIEF_TOO() -> None:
    door = _door(Cascade(MODELS), DOSSIER, RuntimeError("down"), _reports("poplin"))
    offers = _offers(door)
    _ask(door)
    assert "case_dossier" in offers[-1][-1].content and "420" in offers[-1][-1].content, "what it changed still stands"


# --- a question for the person --------------------------------------------------------------------------------------


def test_BOTH_BLOCKED_ASKS_THE_PERSON_ONCE_AND_THE_ANSWER_GOES_TO_THE_MEMBER_THAT_ASKED() -> None:
    door = _door(Cascade(MODELS), DISPATCH, _blocked("Which season?"), _blocked("Summer or winter?", "b2"),
                 _call("task", {"description": "Match poplin, for summer.", "subagent_type": "matcher"}, "t2"),
                 _reports("poplin", ident="r2"),
                 _call("task", {"description": "Match twill.", "subagent_type": "matcher"}, "t3"),
                 _reports("twill", ident="r3"), AIMessage(content="Matched."), entry="orchestrator")
    paused, spent = _ask(door)
    assert paused.outcome is RunOutcome.WAITING_ON_A_PERSON and paused.waiting_on.question == "Summer or winter?"

    done = asyncio.run(door.answer(_a_context(), "r", "Summer"))

    assert done.outcome is RunOutcome.COMPLETE
    assert [[a.member for a in p.attempts] for p in spent.patterns] == [["small", "large"], ["large"], ["small"]], (
        "the answer goes to the member that asked; the next task starts cheap again")


def test_AS_THE_WHOLE_AGENT_THE_NEXT_MESSAGE_GOES_TO_THE_MEMBER_THAT_ASKED() -> None:
    door = _door(Cascade(MODELS), _blocked(), _blocked("Summer or winter?", "b2"), _reports("poplin", ident="r2"))
    first, _ = _ask(door)
    assert first.state["structured_response"].need == "Summer or winter?"
    second, spent = _ask(door, "Summer")
    assert second.state["structured_response"].swatches == ["poplin"]
    assert [a.member for a in spent.patterns[-1].attempts] == ["large"]


def test_A_PRODUCT_MAY_SEND_A_BLOCKED_REPORT_STRAIGHT_TO_THE_PERSON() -> None:
    run, spent = _ask(_door(Cascade(MODELS, blocked_moves_up=False), _blocked()))
    assert run.state["structured_response"].need == "Which season?" and len(spent.patterns[0].attempts) == 1


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_A_TOOLS_QUESTION_IN_THE_SECOND_MEMBER_RESUMES_THERE(entry: str) -> None:
    before, after = _around(entry)
    door = _door(Cascade(MODELS), *before, _blocked(), _call("ask_the_mill", {"mill": "Brightloom"}, "a1"),
                 _reports("poplin", ident="r2"), *after, entry=entry, tools=[ask_the_mill], surface=NoOperations())
    paused, spent = _ask(door)
    assert "Brightloom" in paused.waiting_on.question
    done = asyncio.run(door.answer(_a_context(), "r", "yes"))

    assert done.outcome is RunOutcome.COMPLETE
    (record,) = spent.patterns
    assert [(a.member, a.outcome, a.model_calls) for a in record.attempts] == [("small", "blocked", 1), ("large", "done", 2)]


# --- what is told and recorded --------------------------------------------------------------------------------------


def test_A_CLIENT_SEES_EACH_MEMBER_START_AND_THE_RECORD_GROW() -> None:
    events = _told(_door(Cascade(MODELS, check=_no_wool), _reports("wool"), _reports("poplin", ident="r2")))

    assert [e.data["member"] for e in events if e.name == "member"] == ["small", "large"]
    records = [json.loads(json.dumps(e.data)) for e in events if e.name == "dispatch"]
    assert [len(r["attempts"]) for r in records] == [1, 2]
    assert "wool" in records[0]["attempts"][0]["not_accepted"], "told when the attempt ends, not later"


def test_THE_DECISION_RECORD_HOLDS_ONE_DISPATCH_AND_ITS_LAST_REPORT() -> None:
    """A move up is not the orchestrator dispatching again, and a need the second member met is not a gap."""
    door = _door(Cascade(MODELS), DISPATCH, _blocked(), _reports("poplin", ident="r2"), AIMessage(content="Matched."),
                 entry="orchestrator")
    door._agent(_a_context(), "r")
    from rag_wright.harness import thread_for

    thread = thread_for(_a_context(), "r")
    ledger = door._carried[thread]["ledger"].of(thread)
    asyncio.run(door.ask(_a_context(), "Match poplin.", run_id="r"))

    assert [d for d in ledger.dispatched() if d == "matcher"] == ["matcher"] and not ledger.by_point("D3")
    assert [d.chose for d in ledger.by_point("D7")] == ["done"] and not ledger.by_point("D4")


# --- what is refused, and warned of ---------------------------------------------------------------------------------


def test_A_CASCADE_HAS_TWO_MEMBERS() -> None:
    with pytest.raises(ValueError, match="two"):
        Cascade({"small": "deepseek-flash"})
    with pytest.raises(ValueError, match="two"):
        Cascade({**MODELS, "third": "deepseek-flash"})


@pytest.mark.parametrize(("pattern", "tools", "warned"), [
    (Cascade(MODELS), None, 1), (Cascade(MODELS, repeat_safe=True), None, 0), (Cascade(MODELS), [], 0),
    (Route(MODELS, default="small", choose=lambda task: "small"), None, 0),
], ids=["undeclared", "declared", "no tools", "a route"])
def test_A_WORKER_NOT_DECLARED_SAFE_TO_REPEAT_IS_WARNED_OF_ONCE(pattern: Any, tools: Any, warned: int,
                                                                caplog: pytest.LogCaptureFixture) -> None:
    from rag_wright.harness.patterns import _warn_it_may_repeat

    _warn_it_may_repeat.cache_clear()
    with caplog.at_level(logging.WARNING):
        for run_id in ("r1", "r2"):
            _door(pattern, tools=tools)._agent(_a_context(), run_id)
    said = [r.getMessage() for r in caplog.records if "repeat_safe" in r.getMessage()]
    assert len(said) == warned and all("matcher" in s for s in said), said

