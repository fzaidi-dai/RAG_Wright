"""WP-8 live: three members' answers marked by a judge on another model, and one model's three under an orchestrator (about
60 calls, under $0.10)."""

from __future__ import annotations

import pytest

from rag_wright.harness import BestOf, Judge, RunOutcome, worker_spec
from tests.harness.fabric import FabricToolSurface, _a_context, _fabric, _resources
from tests.harness.test_harness_cascade_live import _ask
from tests.harness.test_harness_vote_live import MODELS, Finding

pytestmark = pytest.mark.model

JUDGE = Judge({"supported": "Every fabric and figure named in `finding` is in a tool's result.",
               "answers": "`finding` names the fabric that matches what the task asks for.",
               "weight": "`finding` states the weight of the fabric it names."}, model_id="qwen3.8-27b-or")


def _is_the_best_marked(record: object) -> bool:
    marks = {a.number: sum(f.met is True for f in a.judged.findings) for a in record.attempts if a.judged}
    return f"attempt {max(marks, key=marks.get)} met {max(marks.values())} of 3" in record.settled


def test_THE_ANSWER_THAT_LEAVES_SOMETHING_OUT_LOSES_THOUGH_ITS_MEMBER_IS_NAMED_FIRST() -> None:
    terse = worker_spec("matcher", "Finds fabric compositions.", "Call match_compositions with the requirement, then report "
                        "in `finding` the matching id only as 'the cotton poplin', with no weight and no other number.",
                        FabricToolSurface().build(_a_context(), _resources()), Finding, definition=_fabric(),
                        model_id=MODELS["qwen"])
    run, spent = _ask(None, "worker", "Match: cotton poplin, 120 gsm.", report=Finding,
                      pattern=BestOf({"terse": terse, "flash": MODELS["flash"], "older": MODELS["older"]}, judge=JUDGE,
                                     required=("answers",), repeat_safe=True))

    (record,) = spent.patterns
    assert run.outcome is RunOutcome.COMPLETE and "120" in run.state["structured_response"].finding, record
    assert len(record.attempts) == 3 and _is_the_best_marked(record) and spent.tiers["matcher/judge"].model_calls >= 3
    (weight,) = [f for f in record.attempts[0].judged.findings if f.criterion == "weight"]
    assert weight.met is not True and "attempt 1" not in record.settled


def test_ONE_MODEL_TRIES_THREE_TIMES_UNDER_AN_ORCHESTRATOR() -> None:
    run, spent = _ask(None, "orchestrator", "Which swatch matches cotton poplin at 120 gsm?", report=Finding,
                      pattern=BestOf({"flash": MODELS["flash"]}, judge=JUDGE, required=("supported", "answers"), times=3,
                                     temperature=0.7, repeat_safe=True))

    (record, *_more) = spent.patterns
    assert run.outcome is RunOutcome.COMPLETE and "poplin" in str(run.state["messages"][-1].content).lower()
    assert len(record.attempts) == 3 and _is_the_best_marked(record)


#: No tool returns a delivery date, so no honest answer meets it.
UNMEETABLE = Judge({"answers": JUDGE.criteria["answers"],
                    "delivery": "`finding` states the date the mill can deliver, and that date is in a tool's result."},
                   model_id="qwen3.8-27b-or")


def test_WHEN_NO_ANSWER_IS_GOOD_ENOUGH_THE_RUN_SAYS_WHY_AND_RETURNS_NONE() -> None:
    run, spent = _ask(None, "worker", "Match: cotton poplin, 120 gsm.", report=Finding,
                      pattern=BestOf({"flash": MODELS["flash"], "qwen": MODELS["qwen"]}, judge=UNMEETABLE, repeat_safe=True))

    (record,) = spent.patterns
    said = str(run.state["messages"][-1].content)
    assert run.outcome is RunOutcome.PARTIAL and run.state["structured_response"] is None, record
    assert "no answer met every criterion it must" in record.settled and "delivery" in said and "not to be relied on" in said
    assert [a.outcome for a in record.attempts] == ["done", "done"]


def test_A_BLOCKED_ATTEMPTS_QUESTION_GOES_TO_THE_PERSON_WHEN_NO_ANSWER_IS_GOOD_ENOUGH() -> None:
    asks = worker_spec("matcher", "Finds fabric compositions.", "You need the season to do this task. When the task does not "
                       "name one, call no tool: report `status` blocked, and in `need` ask which season it is for.",
                       FabricToolSurface().build(_a_context(), _resources()), Finding, definition=_fabric(),
                       model_id=MODELS["qwen"])
    run, spent = _ask(None, "worker", "Match: cotton poplin, 120 gsm.", report=Finding,
                      pattern=BestOf({"flash": MODELS["flash"], "asks": asks}, judge=UNMEETABLE, repeat_safe=True))

    (record,) = spent.patterns
    assert [a.outcome for a in record.attempts] == ["done", "blocked"], record
    assert "attempt 2 asks the person" in record.settled
    report = run.state["structured_response"]  # a worker run by itself is complete on any report; its status says blocked
    assert report.status == "blocked" and "season" in report.need.lower() and run.outcome is RunOutcome.COMPLETE
