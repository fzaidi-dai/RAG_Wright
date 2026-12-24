"""EF-1: the turns people judged, read back from the runs' records (docs/specs/agent-run-evals/plan.md)."""

from __future__ import annotations

import asyncio
import dataclasses
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from rag_wright.harness import (FileTrajectories, Route, RunVerdict, judged_turns, record_verdict,
                                register_trajectory_store)
from rag_wright.harness.trajectories import LONGEST_INLINE
from tests.harness.fabric import _a_context
from tests.harness.precedents import _call
from tests.harness.test_harness_patterns import DISPATCH, MODELS, NoOperations, _always, _door, _reports, ask_the_mill
from tests.harness.test_harness_trajectories import _orchestrated_twice

SCOPE = _a_context().scope
WRONG, RIGHT = RunVerdict(passed=False, by="a reviewer", why="Wrong weight."), RunVerdict(passed=True, by="a reviewer")


@pytest.fixture(params=["files", "a product's own", pytest.param("postgres", marks=pytest.mark.postgres)])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    from tests.harness.test_harness_trajectory_store import InADict

    if request.param == "postgres":
        kept = request.getfixturevalue("database").store()
    else:
        kept = FileTrajectories(tmp_path / "runs") if request.param == "files" else InADict()
    register_trajectory_store(kept)
    yield kept
    register_trajectory_store(None)


@pytest.fixture
def database() -> Iterator[Any]:
    from tests.harness.test_harness_trajectory_postgres import database as made

    yield from made.__wrapped__()


def _answers(*said: str) -> Any:
    return _door(None, *(AIMessage(content=one) for one in said), entry="orchestrator")


def _ask(door: Any, message: str = "Match poplin.", run_id: str = "r", context: Any = None) -> None:
    asyncio.run(door.ask(context or _a_context(), message, run_id=run_id))


def test_A_WRONG_ANSWER_COMES_BACK_WITH_WHAT_WAS_ASKED(store: Any) -> None:
    for run_id in ("wrong", "right", "unknown"):
        _ask(_answers("Poplin at 140 gsm."), f"Match poplin, {run_id}.", run_id)
    record_verdict(SCOPE, "wrong", WRONG)
    record_verdict(SCOPE, "right", RIGHT)

    (turn,) = judged_turns(SCOPE)
    assert (turn.run_id, turn.request, turn.answer) == ("wrong", "Match poplin, wrong.", "Poplin at 140 gsm.")
    assert (turn.turn, turn.earlier, turn.asked, turn.verdict, turn.cross_tenant_use) == (1, (), (), WRONG, False)
    assert [t.run_id for t in judged_turns(SCOPE, passed=True)] == ["right"], "and one nobody judged is in neither"


def test_A_VERDICT_THAT_WAS_CORRECTED_COUNTS_AS_ITS_LAST_WORD(store: Any) -> None:
    _ask(_answers("Poplin."))
    record_verdict(SCOPE, "r", WRONG)
    record_verdict(SCOPE, "r", RIGHT)
    assert judged_turns(SCOPE) == []
    assert [t.verdict for t in judged_turns(SCOPE, passed=True)] == [RIGHT]


def test_IN_A_CHAT_THE_TURN_THAT_WAS_JUDGED_COMES_BACK_AND_NOTHING_AFTER_IT(store: Any) -> None:
    door = _answers("Poplin.", "Twill too.", "And denim.")
    for message in ("Match poplin.", "And twill?", "And denim?"):
        _ask(door, message)
    record_verdict(SCOPE, "r", dataclasses.replace(WRONG, turn=2))  # a complaint of an answer two messages ago
    record_verdict(SCOPE, "r", RIGHT)  # the last one was right

    (wrong,), (right,) = judged_turns(SCOPE), judged_turns(SCOPE, passed=True)
    assert (wrong.turn, wrong.request, wrong.answer) == (2, "And twill?", "Twill too.")
    assert wrong.earlier == (("Match poplin.", "Poplin."),)
    assert (right.turn, right.answer, len(right.earlier)) == (3, "And denim.", 2)
    with pytest.raises(LookupError, match="3 turns"):
        record_verdict(SCOPE, "r", dataclasses.replace(WRONG, turn=4))


def test_WHAT_CAME_AFTER_THE_VERDICT_IS_NOT_WHAT_WAS_JUDGED(store: Any) -> None:
    door = _orchestrated_twice()
    _ask(door)
    record_verdict(SCOPE, "r", WRONG)
    _ask(door, "And twill?")
    (turn,) = judged_turns(SCOPE)
    assert (turn.turn, turn.request, turn.answer) == (1, "Match poplin.", "Poplin matches.")


def test_ONE_REQUEST_FAILED_AGAIN_IS_ONE_TURN(store: Any) -> None:
    for run_id, message in (("one", "Match poplin."), ("two", "match  POPLIN."), ("three", "Match twill.")):
        _ask(_answers(f"From {run_id}."), message, run_id)
        record_verdict(SCOPE, run_id, WRONG)
    turns = {t.request.casefold().split()[1]: t for t in judged_turns(SCOPE)}
    assert set(turns) == {"poplin.", "twill."} and turns["twill."].repeats == ()
    assert sorted((turns["poplin."].run_id, *turns["poplin."].repeats)) == ["one", "two"]


def test_ONE_TENANTS_RUNS_NEVER_REACH_ANOTHERS(store: Any) -> None:
    _ask(_answers("Poplin."))
    record_verdict(SCOPE, "r", WRONG)
    assert len(judged_turns(SCOPE[:1])) == 1, "a tenant has the runs of all it holds"
    for other in (("another-tenant",), ("another-tenant", *SCOPE[1:]), (*SCOPE, "narrower"), (SCOPE[0].upper(),)):
        assert judged_turns(other) == []
    with pytest.raises(ValueError):
        judged_turns(())


@pytest.mark.parametrize("pattern", [None, Route(MODELS, default="small", choose=_always("large"))])
def test_A_WORKER_THAT_ENDS_ON_ITS_REPORT_ANSWERED_WITH_IT(store: Any, pattern: Any) -> None:
    _ask(_door(pattern, _reports("poplin")))
    record_verdict(SCOPE, "r", WRONG)
    (turn,) = judged_turns(SCOPE)
    assert json.loads(turn.answer)["swatches"] == ["poplin"]


def test_THE_WORK_OF_A_WORKER_BELOW_IS_NOT_THE_ANSWER(store: Any) -> None:
    _ask(_door(Route(MODELS, default="small", choose=_always("large")), DISPATCH, _reports("poplin"),
               AIMessage(content="Poplin matches."), entry="orchestrator"))
    record_verdict(SCOPE, "r", WRONG)
    (turn,) = judged_turns(SCOPE)
    assert (turn.request, turn.answer) == ("Match poplin.", "Poplin matches.")


def test_A_RUN_STOPPED_AT_WORK_HAS_NOT_ANSWERED_WITH_ITS_LAST_CALL(store: Any) -> None:
    @tool
    def look(where: str) -> str:
        """Look at a mill's stock."""
        return "nothing"

    with pytest.raises(Exception):  # noqa: B017 - the model has no more to say, so the run fails
        _ask(_door(None, _call("look", {"where": "Brightloom"}, "c1"), tools=[look], surface=NoOperations()))
    record_verdict(SCOPE, "r", WRONG)
    (turn,) = judged_turns(SCOPE)
    assert (turn.request, turn.answer) == ("Match poplin.", "")


def test_A_LONG_REQUEST_COMES_BACK_WHOLE(store: Any) -> None:
    long = "Match poplin. " + "é" * LONGEST_INLINE
    _ask(_answers("Poplin."), long)
    record_verdict(SCOPE, "r", WRONG)
    (turn,) = judged_turns(SCOPE)
    assert turn.request == long


def test_WHAT_THE_AGENT_ASKED_A_PERSON_COMES_BACK_WITH_THE_ANSWER(store: Any) -> None:
    door = _door(None, _call("ask_the_mill", {"mill": "Brightloom"}, "c1"), _reports("poplin"),
                 tools=[ask_the_mill], surface=NoOperations())
    _ask(door)
    record_verdict(SCOPE, "r", WRONG)  # of what it had come to while it waited
    asyncio.run(door.answer(_a_context(), "r", "yes"))
    (waiting,) = judged_turns(SCOPE)
    assert waiting.asked == (("Does Brightloom have poplin?", ""),) and waiting.answer == ""
    record_verdict(SCOPE, "r", WRONG)
    (turn,) = judged_turns(SCOPE)
    assert turn.asked == (("Does Brightloom have poplin?", "yes"),) and "poplin" in turn.answer
    assert turn.request == "Match poplin."


@pytest.mark.parametrize("said", [(True, True), (True, False), (False, True)])
def test_IT_MAY_SERVE_OTHERS_ONLY_WHEN_EVERY_PART_OF_THE_RUN_MAY(store: Any, said: tuple[bool, bool]) -> None:
    @dataclasses.dataclass(frozen=True)
    class Agreed(type(_a_context())):
        cross_tenant_use: bool = False

    door = _answers("Poplin.", "Twill too.")
    held = {f.name: getattr(_a_context(), f.name) for f in dataclasses.fields(_a_context())}
    for message, agreed in zip(("Match poplin.", "And twill?"), said):
        _ask(door, message, context=Agreed(**held, cross_tenant_use=agreed))
    record_verdict(SCOPE, "r", WRONG)
    (turn,) = judged_turns(SCOPE)
    assert turn.cross_tenant_use is all(said)


def test_THE_SAME_REQUEST_IN_TWO_PROJECTS_IS_TWO_TURNS(store: Any) -> None:
    """What is right for one may not be for the other."""
    here = _a_context()
    there = dataclasses.replace(here, **{f.name: "another" for f in dataclasses.fields(here)
                                         if getattr(here, f.name) == here.scope[-1]})
    assert there.scope[:-1] == here.scope[:-1] and there.scope != here.scope
    for context in (here, there):
        _ask(_answers("Poplin."), context=context)
        record_verdict(context.scope, "r", WRONG)
    assert {t.scope for t in judged_turns(SCOPE[:1])} == {here.scope, there.scope}
