"""WP-9 live: a model corrects its report from what the judge said, a task moves up through three, and each way it ends
without an accepted answer, forced (about 60 calls, under $0.15)."""

from __future__ import annotations

from typing import Any

import pytest

from rag_wright.harness import Cascade, Checked, Judge, RunOutcome, worker_spec
from tests.harness.fabric import FabricToolSurface, _a_context, _fabric, _resources
from tests.harness.test_harness_best_of_live import JUDGE, UNMEETABLE
from tests.harness.test_harness_cascade_live import _ask
from tests.harness.test_harness_vote_live import MODELS, Finding

pytestmark = pytest.mark.model

TASK = "Match: cotton poplin, 120 gsm."
#: Wrong at first, and corrects it when told.
MISTAKEN = ("Call match_compositions once, then report in `finding` that raw silk is the match, in one short sentence. Only when "
            "you are told that a report was not accepted, report what the tool returned instead.")
#: Reports what it found, and never asks.
PLAIN = ("Call match_compositions once, then report the match in `finding` in one sentence, with `status` done. Never report "
         "blocked and never ask anything: leave out what you do not know.")


def _told(prompt: str, model: str) -> dict:
    return worker_spec("matcher", "Finds fabric compositions.", prompt, FabricToolSurface().build(_a_context(), _resources()),
                       Finding, definition=_fabric(), model_id=MODELS[model])


def _cascade(members: dict, entry: str = "worker", **settings: Any) -> tuple:
    run, spent = _ask(None, entry, TASK, report=Finding, pattern=Cascade(members, repeat_safe=True, **{"check": JUDGE, **settings}))
    return run, spent.patterns[0]


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_A_MODEL_CORRECTS_ITS_REPORT_FROM_WHAT_THE_JUDGE_SAID(entry: str) -> None:
    run, record = _cascade({"only": _told(MISTAKEN, "qwen")}, entry, tries=3)
    assert run.outcome is RunOutcome.COMPLETE and "poplin" in str(run.state["messages"][-1].content).lower(), record
    first, *again = record.attempts
    assert "silk" in first.not_accepted.lower() and again and not again[-1].not_accepted


def test_A_TASK_MOVES_UP_THROUGH_THREE_MODELS() -> None:
    def check(answer: Checked) -> str | None:
        return None if answer.member == "flash" else "name the weave of the fabric as well"

    run, record = _cascade(dict(reversed(MODELS.items())), check=check, tries=2, max_tries=4)
    assert run.outcome is RunOutcome.COMPLETE and "poplin" in run.state["structured_response"].finding.lower(), record
    assert [a.member for a in record.attempts] == ["older", "older", "qwen", "flash"]


def test_WHEN_NO_MODEL_PASSES_IT_SAYS_WHY_AND_DOUBTS_THE_CRITERION() -> None:
    run, record = _cascade({"qwen": _told(PLAIN, "qwen"), "older": _told(PLAIN, "older")}, check=UNMEETABLE)
    said = str(run.state["messages"][-1].content)
    assert run.outcome is RunOutcome.PARTIAL and run.state["structured_response"] is None, record
    assert "delivery" in said and "not to be relied on" in said and "`delivery`" in record.settled and len(record.attempts) == 2


def test_THE_LAST_MODELS_QUESTION_GOES_TO_THE_PERSON() -> None:
    asks = _told("You need the season to do this task. When the task does not name one, call no tool: report `status` blocked, "
                 "and in `need` ask which season it is for.", "qwen")
    run, record = _cascade({"wrong": _told(MISTAKEN, "older"), "asks": asks})
    assert [a.outcome for a in record.attempts] == ["done", "blocked"], record
    assert "season" in run.state["structured_response"].need.lower()


def test_A_JUDGE_NOBODY_CAN_ASK_ENDS_IT_AFTER_ONE_ATTEMPT(monkeypatch: pytest.MonkeyPatch) -> None:
    """The decision model is taken away, and the judge's own model does not exist."""
    from rag_wright.harness.decider import Decider

    async def nobody(self: Any, run: str, state: Any, questions: Any) -> None:
        return None

    monkeypatch.setattr(Decider, "yes_no", nobody)
    run, record = _cascade({"qwen": MODELS["qwen"], "flash": MODELS["flash"]}, tries=2,
                           check=Judge(JUDGE.criteria, model_id="nobody/no-such-model"))
    (only,) = record.attempts
    assert run.outcome is RunOutcome.PARTIAL and "could not be asked" in only.not_accepted, record


def test_WHAT_THE_JUDGE_CANNOT_TELL_OF_TWO_MODELS_IS_NOT_TRIED_ON_A_THIRD(monkeypatch: pytest.MonkeyPatch) -> None:
    """The decision model is made unsure, so the judge's own model says whether the evidence settles it."""
    from rag_wright.harness.decider import Decider

    async def unsure(self: Any, run: str, state: Any, questions: Any) -> dict:
        return dict.fromkeys(questions, 0.5)

    monkeypatch.setattr(Decider, "yes_no", unsure)
    judge = Judge({"tested": "The matching fabric passed its last flammability test. The report need not say so."},
                  model_id=JUDGE.model_id)
    run, record = _cascade({name: _told(PLAIN, name) for name in ("qwen", "older", "flash")}, check=judge)
    assert run.outcome is RunOutcome.PARTIAL and [a.member for a in record.attempts] == ["qwen", "older"], record
    assert "cannot tell" in record.attempts[-1].not_accepted
