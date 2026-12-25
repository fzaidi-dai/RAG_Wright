"""WP-10 live: cheap models vote and a stronger one takes over, with each way it can end forced (about 50 calls, under
$0.10)."""

from __future__ import annotations

from typing import Any

import pytest

from rag_wright.harness import Cascade, RunOutcome, Same, Vote
from tests.harness.test_harness_best_of_live import JUDGE, UNMEETABLE
from tests.harness.test_harness_cascade_live import _ask
from tests.harness.test_harness_cascade_tries_live import MISTAKEN, PLAIN, TASK, _told
from tests.harness.test_harness_vote_live import MODELS, Finding, _says

pytestmark = pytest.mark.model

POPLIN = "The match is cotton-poplin-120gsm, at 120 gsm."


def _voted(first: str | dict, second: str | dict, strong: Any = MODELS["flash"], entry: str = "worker", check: Any = JUDGE) -> tuple:
    """Two cheap models told what to report (or given whole), and the stronger one left to do the task."""
    vote = Vote({"a": _says(first, "qwen") if isinstance(first, str) else first,
                 "b": _says(second, "older") if isinstance(second, str) else second},
                same=Same(exact={"finding": lambda finding: "silk" in finding.lower()}))
    run, spent = _ask(None, entry, TASK, report=Finding,
                      pattern=Cascade({"cheap": vote, "strong": strong}, check=check, repeat_safe=True))
    (cascade,), (held,) = [r for r in spent.patterns if not r.within], [r for r in spent.patterns if r.within]
    return run, cascade, held


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_AN_ANSWER_THEY_AGREE_ON_AND_THE_JUDGE_ACCEPTS_COSTS_NO_STRONG_MODEL(entry: str) -> None:
    run, cascade, held = _voted(POPLIN, POPLIN, entry=entry)
    assert run.outcome is RunOutcome.COMPLETE and "poplin" in str(run.state["messages"][-1].content).lower(), cascade
    assert held.agreed == (1, 2) and [a.member for a in cascade.attempts] == ["cheap"] and cascade.attempts[0].judged.accepted


def test_A_MISTAKE_THEY_ALL_MAKE_IS_CAUGHT_BY_THE_JUDGE_AND_CORRECTED_BY_THE_STRONG_MODEL() -> None:
    run, cascade, held = _voted(_told(MISTAKEN, "older"), _told(MISTAKEN, "older"))
    assert held.agreed == (1, 2) and [a.member for a in cascade.attempts] == ["cheap", "strong"], cascade
    assert "silk" in cascade.attempts[0].not_accepted.lower()
    assert run.outcome is RunOutcome.COMPLETE and "poplin" in run.state["structured_response"].finding.lower()


def test_MODELS_THAT_DISAGREE_HAND_THE_TASK_TO_THE_STRONG_ONE() -> None:
    run, cascade, held = _voted(POPLIN, "The match is raw silk, at 90 gsm.")
    assert held.agreed == () and [a.member for a in cascade.attempts] == ["cheap", "strong"], cascade
    assert run.outcome is RunOutcome.COMPLETE and "poplin" in run.state["structured_response"].finding.lower()


def test_WHEN_THE_STRONG_ONE_IS_REJECTED_TOO_THE_RUN_IS_PARTIAL() -> None:
    run, cascade, _held = _voted(POPLIN, POPLIN, strong=_told(PLAIN, "flash"), check=UNMEETABLE)
    assert run.outcome is RunOutcome.PARTIAL and run.state["structured_response"] is None, cascade
    assert len(cascade.attempts) == 2 and "`delivery`" in cascade.settled


def test_THE_STRONG_ONES_QUESTION_GOES_TO_THE_PERSON() -> None:
    asks = _told("You need the season to do this task. When the task does not name one, call no tool: report `status` blocked, "
                 "and in `need` ask which season it is for.", "flash")
    run, cascade, _held = _voted(POPLIN, "The match is raw silk, at 90 gsm.", strong=asks)
    assert cascade.attempts[-1].outcome == "blocked" and "season" in run.state["structured_response"].need.lower(), cascade
