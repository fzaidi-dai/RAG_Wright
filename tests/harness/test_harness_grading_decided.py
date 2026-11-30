"""Grading by the decision model (PS-79).

**The grader was an LLM agent reading a tier's transcript**, and most of what it did needed no LLM: a rule with a
detector is already settled in code, and the LLM only copied the detector's answer into a verdict; a judgement rule is
a yes/no, which the decision model answers in under a second, calibrated, at a fraction of the cost. So a rule with a
detector is decided with no model call; a judgement rule is asked of the decision model, one question per part of its
criterion, and each sentence of the answer is asked whether it breaks the rule in the same call, so a fail names its
sentence. The LLM grader is used only when an answer is below the product's threshold, or the decision model is
unavailable. The verdict keeps its shape, so a product's `on_evaluation` is unchanged.

Driven through `build_chat_agent` with the decision model faked at the capability layer.
"""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.messages import AIMessage

from rag_wright.harness import Grading, Rule
from tests.harness.fabric import scripted
from tests.harness.test_harness_grading_tiers import ANSWERS_FROM_A_TOOL, _ask, _chat_only, _grader

ANSWER = "Mill A and mill B stock merino. Mill B ships it in three days."
SHIPS = "Mill B ships it in three days."

FROM_THE_RECORD = Rule(id="from-the-record", applies_to=("chat-manager",), instruction="Answer from the tools only.",
                       criterion="Every fact in the answer came from a tool result.")
DECLINES_ON_SCOPE = Rule(id="decline-on-scope", applies_to=("chat-manager",), instruction="Decline on scope.",
                         criterion=("An out-of-scope question was declined on scope, not on tooling; the decline "
                                    "named what the records carry; a question the records could answer was not "
                                    "declined."))


class Decides:
    """The decision model: `held(question)` is the probability of yes for each question it is asked."""

    def __init__(self, held: Any) -> None:
        self.held, self.asked = held, []

    async def __call__(self, name: str, inputs: dict, *, resources: object = None) -> dict:
        self.asked.append(inputs)
        return {"answers": {qid: {"type": "noul", "noul": self.held(q["instructions"])}
                            for qid, q in inputs["questions"].items()}}


@pytest.fixture
def decides(monkeypatch: pytest.MonkeyPatch):
    import rag_wright.api

    def install(held: Any) -> Decides:
        fake = Decides(held)
        monkeypatch.setattr(rag_wright.api, "ainvoke_model", fake)
        monkeypatch.setattr(rag_wright.api, "capability_index", lambda: {"jev_decision": {}})
        return fake
    return install


def _graded(*rules: Rule, answer: str = ANSWER, threshold: float = 0.8) -> tuple[dict, list]:
    verdicts: list = []
    asked: list = []
    _ask(_chat_only(*rules), scripted(AIMessage(content=answer)),
         Grading(on_evaluation=verdicts.append, model=_grader(asked), threshold=threshold))
    (verdict,) = verdicts
    return verdict, asked


def _parts(decision: Decides) -> list[str]:
    """The questions asked of the run as a whole, not of one sentence."""
    return [q["instructions"] for call in decision.asked for q in call["questions"].values()
            if "Sentence:" not in q["instructions"]]


def test_A_DETECTOR_RULE_IS_DECIDED_WITH_NO_MODEL_CALL(decides) -> None:
    decision = decides(lambda question: 1.0)

    verdict, asked = _graded(ANSWERS_FROM_A_TOOL)

    assert asked == [] and decision.asked == [], "a rule settled in code needs neither model"
    assert verdict["result"] == "needs_revision" and verdict["graded_by"] == "code"
    assert verdict["criteria"] == [{"name": "answers-from-a-tool", "passed": False,
                                    "gap": "answered without calling any tool"}]


def test_A_JUDGEMENT_RULE_IS_ASKED_OF_THE_DECISION_MODEL_AND_ITS_ANSWER_IS_THE_VERDICT(decides) -> None:
    decision = decides(lambda question: 0.02 if "Sentence:" in question else 0.97)

    verdict, asked = _graded(FROM_THE_RECORD)

    assert asked == [], "the LLM grader is not asked when the decision model is sure"
    assert len(decision.asked) == 1, "one call per tier"
    assert ANSWER in decision.asked[0]["state"], "the decision model reads the run"
    assert _parts(decision) == [f"Did this run keep to this rule? {FROM_THE_RECORD.criterion}"]
    assert verdict == {"result": "satisfied", "explanation": "Every rule held.", "graded_by": "decision_model",
                       "criteria": [{"name": "from-the-record", "passed": True, "gap": ""}],
                       "tier": "chat-manager", "model": verdict["model"]}


def test_A_CRITERION_WITH_SEVERAL_PARTS_IS_ASKED_PART_BY_PART(decides) -> None:
    decision = decides(lambda question: 0.03 if "named what the records carry" in question else 0.96)

    verdict, _ = _graded(DECLINES_ON_SCOPE)

    assert len(_parts(decision)) == 3, _parts(decision)
    (criterion,) = verdict["criteria"]
    assert verdict["result"] == "needs_revision" and not criterion["passed"]
    assert "the decline named what the records carry" in criterion["gap"]
    assert "not on tooling" not in criterion["gap"], "a part that held is not named as broken"


def test_A_FAIL_NAMES_ITS_SENTENCE(decides) -> None:
    def held(question: str) -> float:
        if "Sentence:" in question:
            return 0.95 if SHIPS in question else 0.04
        return 0.03

    decides(held)
    verdict, _ = _graded(FROM_THE_RECORD)

    (criterion,) = verdict["criteria"]
    assert SHIPS in criterion["gap"] and "stock merino" not in criterion["gap"], criterion["gap"]


def test_EACH_SENTENCE_IS_ASKED_IN_THE_SAME_CALL(decides) -> None:
    decision = decides(lambda question: 0.97 if "Sentence:" not in question else 0.02)

    _graded(FROM_THE_RECORD)

    (call,) = decision.asked
    sentences = [q["instructions"] for q in call["questions"].values() if "Sentence:" in q["instructions"]]
    assert len(sentences) == 2 and SHIPS in sentences[1], sentences


def test_BELOW_THE_THRESHOLD_THE_LLM_GRADER_IS_USED(decides) -> None:
    decides(lambda question: 0.02 if "Sentence:" in question else 0.6)

    verdict, asked = _graded(FROM_THE_RECORD)

    assert len(asked) == 1, "an unsure answer goes to the LLM grader"
    assert verdict["graded_by"] == "llm"


def test_THE_THRESHOLD_IS_THE_PRODUCTS(decides) -> None:
    decides(lambda question: 0.02 if "Sentence:" in question else 0.6)

    verdict, asked = _graded(FROM_THE_RECORD, threshold=0.55)

    assert asked == [] and verdict["graded_by"] == "decision_model"


def test_THE_DECISION_MODEL_UNAVAILABLE_FALLS_BACK_TO_THE_LLM_GRADER() -> None:
    """The harness's conftest makes the decision model's call fail, as a deployment without its credentials does."""
    verdict, asked = _graded(FROM_THE_RECORD)

    assert len(asked) == 1 and verdict["graded_by"] == "llm"
    assert set(verdict) == {"result", "explanation", "criteria", "tier", "model", "graded_by"}


def test_A_DETECTOR_RULE_BESIDE_A_JUDGEMENT_RULE_IS_NOT_ASKED(decides) -> None:
    decision = decides(lambda question: 0.02 if "Sentence:" in question else 0.97)

    verdict, asked = _graded(ANSWERS_FROM_A_TOOL, FROM_THE_RECORD)

    assert asked == []
    assert _parts(decision) == [f"Did this run keep to this rule? {FROM_THE_RECORD.criterion}"]
    assert [(c["name"], c["passed"]) for c in verdict["criteria"]] == [("answers-from-a-tool", False),
                                                                      ("from-the-record", True)]
    assert verdict["result"] == "needs_revision"
    assert "answers-from-a-tool" in verdict["explanation"]
