"""AT-4: what a run was judged to be is on its record, however late it is said (docs/specs/atif/plan.md)."""

from __future__ import annotations

import asyncio
import dataclasses
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from rag_wright.harness import (FileTrajectories, Grading, PostgresTrajectories, Route, Rule, RunVerdict, build_orchestrator,
                                record_verdict, register_trajectory_store, start_run, verdicts_on)
from rag_wright.harness.trajectories import EXTENSION
from tests.harness.fabric import _a_context, _fabric, _resources, _settings, scripted
from tests.harness.precedents import PrecedentSurface
from tests.harness.test_harness_patterns import DISPATCH, MODELS, _always, _door, _matcher, _reports
from tests.harness.test_harness_trajectories import _all, _files, _orchestrated_twice, _run

SCOPE = _a_context().scope


@pytest.fixture
def store(tmp_path: Path) -> Iterator[FileTrajectories]:
    kept = FileTrajectories(tmp_path / "runs")
    register_trajectory_store(kept)
    yield kept
    register_trajectory_store(None)


def _a_run() -> None:
    _run(_door(Route(MODELS, default="small", choose=_always("large")), DISPATCH, _reports("poplin"),
                      AIMessage(content="Poplin matches."), entry="orchestrator"))


def test_A_VERDICT_GIVEN_LATER_IS_ON_THE_RUNS_RECORD_WHICH_IS_STILL_VALID(store: FileTrajectories, tmp_path: Path) -> None:
    _a_run()
    assert verdicts_on(SCOPE, "r") == [], "nobody has judged it: unknown, and not passed"

    passed = RunVerdict(passed=True, by="acceptance test", score=0.9)
    corrected = RunVerdict(passed=False, by="a reviewer", why="The poplin is 140 gsm, not 120.")
    record_verdict(SCOPE, "r", passed)
    register_trajectory_store(FileTrajectories(tmp_path / "runs"))  # as after a restart
    record_verdict(SCOPE, "r", corrected)

    assert verdicts_on(SCOPE, "r") == [passed, corrected], "the last word is last, and the first is kept"
    (path,) = _files(tmp_path)
    assert _all(path)


def test_A_RUN_GOES_ON_AFTER_IT_WAS_JUDGED(store: FileTrajectories, tmp_path: Path) -> None:
    door = _orchestrated_twice()
    _run(door)
    record_verdict(SCOPE, "r", RunVerdict(passed=False, by="a reviewer"))
    before = len(list(store.read(SCOPE, "r")))
    _run(door)
    assert len(list(store.read(SCOPE, "r"))) > before and len(verdicts_on(SCOPE, "r")) == 1
    assert _all(_files(tmp_path)[0])


def test_A_VERDICT_REACHES_ONLY_ITS_OWN_TENANTS_RUN(store: FileTrajectories) -> None:
    _a_run()
    for scope, run_id in (((*SCOPE[:-1], "another"), "r"), (("another", *SCOPE[1:]), "r"), (SCOPE, "never ran")):
        with pytest.raises(LookupError):
            record_verdict(scope, run_id, RunVerdict(passed=True, by="a reviewer"))
        assert list(store.read(scope, run_id)) == [], "and leaves nothing behind"
    assert verdicts_on(SCOPE, "r") == []


def test_WITH_NO_STORE_A_VERDICT_IS_REFUSED_AND_NOT_LOST(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RAG_TRAJECTORY_DIR", raising=False)
    with pytest.raises(LookupError, match="register_trajectory_store"):
        record_verdict(SCOPE, "r", RunVerdict(passed=True, by="a reviewer"))


def test_A_VERDICT_HOLDS_NO_SECRET(store: FileTrajectories) -> None:
    _a_run()
    key = "sk-or-v1-" + "a1b2c3d4" * 8
    record_verdict(SCOPE, "r", RunVerdict(passed=False, by="a reviewer", why=f"it printed {key}"))
    (verdict,) = verdicts_on(SCOPE, "r")
    assert key not in verdict.why and "[REDACTED]" in verdict.why


@pytest.mark.parametrize("said", [{"passed": None, "by": "x"}, {"passed": True, "by": ""},
                                  {"passed": True, "by": "x", "score": float("nan")}])
def test_A_VERDICT_THAT_SAYS_NOTHING_IS_REFUSED(said: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        RunVerdict(**said)


def _grades(store: FileTrajectories) -> list[tuple[str, dict[str, Any]]]:
    """Each grade, with the name of the agent it is on."""
    named, found = {}, []
    for record in store.read(SCOPE, "r"):
        if record["type"] == "event":
            name = ((record["event"].get("trajectory") or {}).get("agent") or {}).get("name")
            named[record["trajectory_id"]] = name or named.get(record["trajectory_id"])
        elif "grade" in record["extension"]["data"]:
            assert record["extension"]["namespace"] == EXTENSION
            found.append((named[record["trajectory_id"]], record["extension"]["data"]["grade"]))
    return found


def test_EACH_GRADED_TIERS_GRADE_IS_ON_ITS_OWN_TRAJECTORY(store: FileTrajectories, tmp_path: Path) -> None:
    rules = (Rule(id="plans", applies_to=("orchestrator",), instruction="Plan.", criterion="It planned.",
                  detect=lambda recording: "it did not plan"),
             Rule(id="asks-once", applies_to=("worker",), instruction="Ask once.", criterion="It asked once.",
                  detect=lambda recording: None))
    definition = dataclasses.replace(_fabric(), rules=rules, routing=None, surface=PrecedentSurface(),
                                     workers=(_matcher(None),), repeatable=frozenset(), question_argument={})
    told: list = []
    agent = build_orchestrator(_a_context(), _resources(), _settings(), definition=definition,
                               model=scripted(DISPATCH, _reports("poplin"), AIMessage(content="Poplin matches.")),
                               grading=Grading(on_evaluation=told.append))
    asyncio.run(start_run(agent, _a_context(), message="Match poplin.", run_id="r"))

    grades = {agent: (grade["result"], grade["criteria"]) for agent, grade in _grades(store)}
    assert {verdict["tier"]: (verdict["result"], verdict["criteria"]) for verdict in told} == grades
    assert {agent: result for agent, (result, _) in grades.items()} == {
        "matcher": "satisfied", "orchestrator": "needs_revision"}
    assert verdicts_on(SCOPE, "r") == [], "how a tier behaved does not say that the run did its job"
    assert _all(_files(tmp_path)[0])


def test_A_WRITE_THE_DATABASE_GAVE_UP_IS_NOT_CALLED_WRITTEN() -> None:
    gone = PostgresTrajectories("postgresql://nobody@127.0.0.1:1/none", give_up_s=0.0, batch_s=0.0)
    gone.append(SCOPE, "r", {"type": "event", "event": {}})
    with pytest.raises(RuntimeError, match="could not be written"):
        gone.flush(SCOPE, "r")
