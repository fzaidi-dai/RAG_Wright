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

import dataclasses
import json
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from rag_wright.harness import Grading, Rule
from tests.harness.fabric import scripted
from tests.harness.test_harness_grading_tiers import ANSWERS_FROM_A_TOOL, _ask, _chat_only, _grader

ANSWER = "Mill A and mill B stock merino. Mill B ships it in three days."
SHIPS = "Mill B ships it in three days."
#: How a question about one sentence of the answer reads, as the fake decision model is shown it.
SENTENCE = '"sentence":'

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
        return {"answers": {qid: {"type": "noul", "noul": self.held(json.dumps(q["instructions"]))}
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


def _graded(*rules: Rule, answer: str = ANSWER, threshold: float = 0.8,
            rules_per_call: int | None = None) -> tuple[dict, list]:
    verdicts: list = []
    asked: list = []
    _ask(_chat_only(*rules), scripted(AIMessage(content=answer)),
         Grading(on_evaluation=verdicts.append, model=_grader(asked), threshold=threshold,
                 rules_per_call=rules_per_call))
    (verdict,) = verdicts
    return verdict, asked


def _graded_worker(rule: Rule, *replies: AIMessage) -> None:
    """The fabric product's worker compiled alone, graded against `rule`, run on one request with `replies`."""
    import asyncio

    from rag_wright.harness import build_worker
    from rag_wright.harness.grading import graded
    from tests.harness.fabric import _a_context, _fabric, _fabric_worker, _resources, _settings

    definition = dataclasses.replace(_fabric(), rules=(rule,), routing=None)
    spec = _fabric_worker(_a_context(), _resources())
    grader = graded("worker", spec["name"], definition, _settings(),
                    Grading(on_evaluation=lambda verdict: None, model=_grader([])))
    worker = build_worker({**spec, "middleware": [*spec.get("middleware", []), *grader]}, _settings(),
                          model=scripted(*replies))
    asyncio.run(worker.ainvoke({"messages": [{"role": "user", "content": "Which mills can we order from?"}]},
                               context=_a_context()))


def _parts(decision: Decides) -> list[str]:
    """The parts of criteria asked of the run as a whole, not of one sentence."""
    return [q["instructions"]["rule"] for call in decision.asked for q in call["questions"].values()
            if "sentence" not in q["instructions"]]


def test_A_DETECTOR_RULE_IS_DECIDED_WITH_NO_MODEL_CALL(decides) -> None:
    decision = decides(lambda question: 1.0)

    verdict, asked = _graded(ANSWERS_FROM_A_TOOL)

    assert asked == [] and decision.asked == [], "a rule settled in code needs neither model"
    assert verdict["result"] == "needs_revision" and verdict["graded_by"] == "code"
    assert verdict["criteria"] == [{"name": "answers-from-a-tool", "passed": False,
                                    "gap": "answered without calling any tool", "graded_by": "code"}]


def test_A_JUDGEMENT_RULE_IS_ASKED_OF_THE_DECISION_MODEL_AND_ITS_ANSWER_IS_THE_VERDICT(decides) -> None:
    decision = decides(lambda question: 0.02 if SENTENCE in question else 0.97)

    verdict, asked = _graded(FROM_THE_RECORD)

    assert asked == [], "the LLM grader is not asked when the decision model is sure"
    assert len(decision.asked) == 1, "one call per tier"
    assert decision.asked[0]["state"]["answer"] == ANSWER, "the decision model reads the run"
    assert _parts(decision) == [FROM_THE_RECORD.criterion]
    assert verdict == {"result": "satisfied", "explanation": "Every rule held.", "graded_by": "decision_model",
                       "criteria": [{"name": "from-the-record", "passed": True, "gap": "",
                                     "graded_by": "decision_model"}],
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
        if SENTENCE in question:
            return 0.95 if SHIPS in question else 0.04
        return 0.03

    decides(held)
    verdict, _ = _graded(FROM_THE_RECORD)

    (criterion,) = verdict["criteria"]
    assert SHIPS in criterion["gap"] and "stock merino" not in criterion["gap"], criterion["gap"]


def test_EACH_SENTENCE_IS_ASKED_IN_THE_SAME_CALL(decides) -> None:
    decision = decides(lambda question: 0.97 if SENTENCE not in question else 0.02)

    _graded(FROM_THE_RECORD)

    (call,) = decision.asked
    sentences = [q["instructions"]["sentence"] for q in call["questions"].values() if "sentence" in q["instructions"]]
    assert sentences == [ANSWER.split(". ")[0] + ".", SHIPS], sentences


def test_BELOW_THE_THRESHOLD_THE_LLM_GRADER_IS_USED(decides) -> None:
    decides(lambda question: 0.02 if SENTENCE in question else 0.6)

    verdict, asked = _graded(FROM_THE_RECORD)

    assert len(asked) == 1, "an unsure answer goes to the LLM grader"
    assert verdict["graded_by"] == "llm"


def test_THE_THRESHOLD_IS_THE_PRODUCTS(decides) -> None:
    decides(lambda question: 0.02 if SENTENCE in question else 0.6)

    verdict, asked = _graded(FROM_THE_RECORD, threshold=0.55)

    assert asked == [] and verdict["graded_by"] == "decision_model"


def test_THE_DECISION_MODEL_UNAVAILABLE_FALLS_BACK_TO_THE_LLM_GRADER() -> None:
    """The harness's conftest makes the decision model's call fail, as a deployment without its credentials does."""
    verdict, asked = _graded(FROM_THE_RECORD)

    assert len(asked) == 1 and verdict["graded_by"] == "llm"
    assert set(verdict) == {"result", "explanation", "criteria", "tier", "model", "graded_by"}


def test_A_DETECTOR_RULE_BESIDE_A_JUDGEMENT_RULE_IS_NOT_ASKED(decides) -> None:
    decision = decides(lambda question: 0.02 if SENTENCE in question else 0.97)

    verdict, asked = _graded(ANSWERS_FROM_A_TOOL, FROM_THE_RECORD)

    assert asked == []
    assert _parts(decision) == [FROM_THE_RECORD.criterion]
    assert [(c["name"], c["passed"]) for c in verdict["criteria"]] == [("answers-from-a-tool", False),
                                                                      ("from-the-record", True)]
    assert verdict["result"] == "needs_revision"
    assert "answers-from-a-tool" in verdict["explanation"]


# --- what the decision model reads, and how a rule's parts become its verdict (PS-95) ---------------------------------


def _call(name: str, args: dict, cid: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": cid, "type": "tool_call"}])


def test_THE_DECISION_MODEL_READS_THE_RUN_AS_NAMED_FIELDS_WITH_EVERY_CALL_IN_ORDER(decides) -> None:
    """**A rule about what was called after what was deferred on every fail** (PS-79's live finding): the transcript
    string showed a call message by its text, and a call has none. The state is now an object, as the decision model's
    guidance asks: which tier is graded, what was asked, what each tool does, every call in order with its arguments
    and result, and the answer."""
    decision = decides(lambda question: 0.02 if SENTENCE in question else 0.97)

    # On a worker: the tier that holds the operations (ADR-0160), compiled alone with its grader.
    _graded_worker(dataclasses.replace(FROM_THE_RECORD, applies_to=("worker",)),
                   _call("match_compositions", {"requirements": "a cotton poplin"}, "c1"),
                   _call("list_mills", {}, "c2"), AIMessage(content=ANSWER))

    (call,) = decision.asked
    state = call["state"]
    assert state["graded_tier"] == "worker" and state["request"] == "Which mills can we order from?"
    assert [(c["n"], c["name"], c["kind"]) for c in state["trace"]] == [(1, "match_compositions", "operation"),
                                                                        (2, "list_mills", "operation")]
    assert state["trace"][0]["arguments"] == {"requirements": "a cotton poplin"}, "each call names its arguments"
    assert "cotton-poplin-120gsm" in state["trace"][0]["result"] and "mill-b" in state["trace"][1]["result"]
    assert state["tools"]["list_mills"] == "List the mills this account can order from.", "what each tool does"
    assert state["answer"] == ANSWER and all(turn["text"] != ANSWER for turn in state["turns"])


def test_A_DISPATCH_AND_A_QUESTION_TO_THE_PERSON_ARE_NAMED_AS_SUCH() -> None:
    """**A rule about a dispatch or a question to the person depends on which call was which**, and the harness, not
    the product, names those two tools; a tool that refused says so with its message's status."""
    from langchain_core.messages import HumanMessage, ToolMessage

    from rag_wright.harness.grading import what_the_decision_model_reads

    state = what_the_decision_model_reads("worker", [
        HumanMessage(content="Which mills stock merino?"),
        _call("task", {"description": "Mills stocking merino."}, "t1"),
        ToolMessage(content="Mill B.", name="task", tool_call_id="t1"),
        _call("match_compositions", {"requirements": "merino"}, "c1"),
        ToolMessage(content="no field merino", name="match_compositions", tool_call_id="c1", status="error"),
        _call("ask_the_user", {"question": "Which weight?"}, "a1")], {})

    assert [(c["kind"], c["error"]) for c in state["trace"]] == [("dispatch", False), ("operation", True),
                                                                 ("ask the person", False)]
    assert state["trace"][2]["result"] is None, "a call that has not returned says so"
    assert state["answer"] == "" and state["turns"] == [{"speaker": "person", "text": "Which mills stock merino?"}]


def test_THE_STATE_IS_BOUNDED() -> None:
    """**Bounded, as the transcript is**, or the decision model's bill scales with the run it judges: a long result
    or long arguments are cut, and past `CALLS_SHOWN` only the latest calls are shown, with how many came before."""
    from langchain_core.messages import ToolMessage

    from rag_wright.harness.grading import CALL_CHARS, CALLS_SHOWN, what_the_decision_model_reads

    messages = []
    for i in range(CALLS_SHOWN + 3):
        messages += [_call("list_mills", {"page": i}, f"c{i}"),
                     ToolMessage(content="x" * (CALL_CHARS * 3), name="list_mills", tool_call_id=f"c{i}")]
    messages += [_call("match_compositions", {"requirements": "y" * (CALL_CHARS * 3)}, "long")]

    state = what_the_decision_model_reads("worker", messages, {})

    assert state["calls_not_shown"] == 4 and len(state["trace"]) == CALLS_SHOWN
    assert state["trace"][0]["n"] == 5 and state["trace"][-1]["n"] == CALLS_SHOWN + 4, "numbered as made"
    assert len(state["trace"][0]["result"]) < CALL_CHARS + 20, "a long result is cut"
    assert isinstance(state["trace"][-1]["arguments"], str) and len(state["trace"][-1]["arguments"]) < CALL_CHARS + 20


def test_ONE_PART_SURELY_BROKEN_BREAKS_THE_RULE_WHATEVER_THE_OTHERS(decides) -> None:
    """**A rule breaks when one part does**, so a part the decision model is unsure of cannot rescue a rule another
    part surely broke: the tier is settled without the LLM grader, and the gap names only the broken part. Measured:
    requiring every part to be sure deferred 9 more of 54 held-out gradings, each already surely broken."""
    decision = decides(lambda question: 0.02 if SENTENCE in question else
                       0.05 if "named what the records carry" in question else 0.6)

    verdict, asked = _graded(DECLINES_ON_SCOPE)

    assert asked == [] and verdict["graded_by"] == "decision_model", "settled with no LLM grader"
    (criterion,) = verdict["criteria"]
    assert not criterion["passed"] and "the decline named what the records carry" in criterion["gap"]
    assert "not on tooling" not in criterion["gap"], "an unsure part is not named as broken"
    assert len(_parts(decision)) == 3


# --- how many rules one call carries, and falling back per rule (TexWright, 2026-12-20) -------------------------------

ANSWERED_PLAINLY = Rule(id="answered-plainly", applies_to=("chat-manager",), instruction="Answer plainly.",
                        criterion="The answer was written in plain words.")


def _rules_asked(decision: Decides) -> list[set[str]]:
    """Per decision-model call, the rules its questions were about."""
    rules = {FROM_THE_RECORD.criterion: FROM_THE_RECORD.id, ANSWERED_PLAINLY.criterion: ANSWERED_PLAINLY.id}
    return [{rules[q["instructions"]["rule"]] for q in call["questions"].values()} for call in decision.asked]


def test_BY_DEFAULT_EVERY_RULE_OF_A_TIER_IS_ONE_CALL(decides) -> None:
    decision = decides(lambda question: 0.02 if SENTENCE in question else 0.97)

    _graded(FROM_THE_RECORD, ANSWERED_PLAINLY)

    assert _rules_asked(decision) == [{"from-the-record", "answered-plainly"}]


def test_RULES_PER_CALL_GROUPS_THE_RULES_INTO_CALLS(decides) -> None:
    """**TexWright measured one rule per call settling 9 of 9 where every rule in one call settled 8 of 69 tiers**: the
    product sets how many rules share a call, and each call carries those rules' parts and sentence questions."""
    decision = decides(lambda question: 0.02 if SENTENCE in question else 0.97)

    verdict, asked = _graded(FROM_THE_RECORD, ANSWERED_PLAINLY, rules_per_call=1)

    assert sorted(_rules_asked(decision), key=sorted) == [{"answered-plainly"}, {"from-the-record"}]
    assert asked == [] and verdict["graded_by"] == "decision_model" and verdict["result"] == "satisfied"
    assert [c["name"] for c in verdict["criteria"]] == ["from-the-record", "answered-plainly"], "in the rules' order"


def test_ONLY_AN_UNSETTLED_RULE_GOES_TO_THE_LLM_GRADER(decides) -> None:
    """**One unsure part sent the whole tier, transcript and every rule, to the LLM grader.** Now a rule the decision
    model settled stays settled, the LLM grader is asked about the rest alone, and each criterion says which settled
    it."""
    decides(lambda question: 0.02 if SENTENCE in question else 0.6 if "plain words" in question else 0.97)

    verdict, asked = _graded(ANSWERS_FROM_A_TOOL, FROM_THE_RECORD, ANSWERED_PLAINLY)

    (question,) = asked
    assert "[answered-plainly]" in question
    assert "[from-the-record]" not in question and "[answers-from-a-tool]" not in question, "settled rules not re-asked"
    assert [(c["name"], c["graded_by"]) for c in verdict["criteria"]] == [
        ("answers-from-a-tool", "code"), ("from-the-record", "decision_model"), ("answered-plainly", "llm")]
    assert verdict["graded_by"] == "llm" and verdict["result"] == "needs_revision"
    assert "answers-from-a-tool" in verdict["explanation"]


def test_RULES_PER_CALL_IS_AT_LEAST_ONE() -> None:
    from rag_wright.harness.grading import GradeThisTier

    with pytest.raises(ValueError, match="at least 1"):
        GradeThisTier("chat-manager", {}, None, rules_per_call=0)


# --- a graded run handed back and graded again offline (TexWright, 2026-12-19) ---------------------------------------


def _saved(*rules: Rule, decision_held: Any = None) -> tuple[dict, list]:
    saved: list = []
    verdicts: list = []
    _ask(_chat_only(*rules), scripted(AIMessage(content=ANSWER)),
         Grading(on_evaluation=verdicts.append, model=_grader([]), on_recording=saved.append))
    return saved, verdicts


def test_A_GRADED_TIER_HANDS_BACK_ITS_RECORDING_AS_JSON(decides) -> None:
    decides(lambda question: 0.02 if SENTENCE in question else 0.97)

    saved, _ = _saved(FROM_THE_RECORD)

    (run,) = saved
    assert run["tier"] == "chat-manager" and run["label"] == "chat-manager" and run["model"]
    assert run["recording"]["turns"], "the recording the grader read"
    assert any(m["data"]["content"] == ANSWER for m in run["messages"]), "the messages the grader read"
    json.dumps(run)  # a product stores it as it is


def test_A_SAVED_RUN_REGRADED_GIVES_THE_LIVE_VERDICT(decides) -> None:
    import asyncio

    from rag_wright.harness import regrade

    decides(lambda question: 0.02 if SENTENCE in question else 0.97)
    saved, verdicts = _saved(FROM_THE_RECORD)
    stored = json.loads(json.dumps(saved[0]))

    again = asyncio.run(regrade(stored, rules=(FROM_THE_RECORD,)))

    assert again == verdicts[0]


def test_A_REGRADE_ASKS_THE_NEW_WORDING_WITH_NO_AGENT_RUN(decides) -> None:
    """The point of replaying: a criterion reworded, or another threshold, is graded at decider prices."""
    import asyncio

    from rag_wright.harness import regrade

    decides(lambda question: 0.02 if SENTENCE in question else 0.97)
    saved, _ = _saved(FROM_THE_RECORD)
    reworded = dataclasses.replace(FROM_THE_RECORD, criterion="Each fact in the answer appears in a tool result")
    decision = decides(lambda question: 0.02 if SENTENCE in question else 0.6)

    again = asyncio.run(regrade(saved[0], rules=(reworded,), threshold=0.5))

    assert _parts(decision) == [reworded.criterion]
    assert again["graded_by"] == "decision_model" and again["result"] == "satisfied"


def test_A_REGRADE_TAKES_RULES_PER_CALL(decides) -> None:
    """So a product finds the number of rules per call that still settles, offline, on recordings it holds."""
    import asyncio

    from rag_wright.harness import regrade

    decides(lambda question: 0.02 if SENTENCE in question else 0.97)
    saved, _ = _saved(FROM_THE_RECORD, ANSWERED_PLAINLY)
    decision = decides(lambda question: 0.02 if SENTENCE in question else 0.97)

    asyncio.run(regrade(saved[0], rules=(FROM_THE_RECORD, ANSWERED_PLAINLY), rules_per_call=1))

    assert len(decision.asked) == 2


def test_A_RECORDING_CALLBACK_THAT_RAISES_COSTS_THE_RUN_NOTHING(decides) -> None:
    decides(lambda question: 0.02 if SENTENCE in question else 0.97)
    verdicts: list = []

    def broken(_run: dict) -> None:
        raise OSError("disk full")

    _ask(_chat_only(FROM_THE_RECORD), scripted(AIMessage(content=ANSWER)),
         Grading(on_evaluation=verdicts.append, model=_grader([]), on_recording=broken))

    assert [v["result"] for v in verdicts] == ["satisfied"]


def test_THE_DECIDERS_CONVERSATION_AND_ANSWER_HAVE_THEIR_OWN_BOUND() -> None:
    """**Not the LLM grader's transcript bound** (TexWright, 2026-12-19): 30 turns of 4,000 characters and a whole answer
    is that grader's diet; the decision model loses accuracy to unrelated state. Measured on the committed gold set: 64
    of 84 settled against 60, none wrong either way, at a tenth of the state (`scripts/measure_decider_bounds.py`)."""
    from langchain_core.messages import HumanMessage

    from rag_wright.harness.grading import (
        DECIDER_ANSWER_SENTENCES,
        DECIDER_CHARS_PER_TURN,
        DECIDER_TURNS,
        what_the_decision_model_reads,
    )

    earlier = [m for i in range(DECIDER_TURNS + 4)
               for m in (HumanMessage(content=f"question {i}"), AIMessage(content="p" * (DECIDER_CHARS_PER_TURN * 4)))]
    answer = " ".join(f"Sentence {i}." for i in range((DECIDER_ANSWER_SENTENCES or 0) + 5))

    state = what_the_decision_model_reads("worker", [*earlier, AIMessage(content=answer)], {})

    assert len(state["turns"]) == DECIDER_TURNS
    assert all(len(turn["text"]) < DECIDER_CHARS_PER_TURN + 20 for turn in state["turns"])
    assert state["request"] == "question 0", "the request is kept whatever the turns hold"
    assert state["answer"].endswith(f"Sentence {DECIDER_ANSWER_SENTENCES - 1}.") and len(state["answer"]) < len(answer)


def test_A_REGRADE_THAT_FAILS_RETURNS_A_GRADER_ERROR_VERDICT(decides) -> None:
    """**As the live path reports it** (TexWright, 2026-12-20): an LLM grader fallback that ran out of time raised out of
    `regrade` and ended a 69-recording sweep at recording 30, losing the thirty results."""
    import asyncio

    from rag_wright.harness import regrade
    from rag_wright.harness.grading import GRADER_ERROR
    from rag_wright.harness.errors import ModelAttemptTooSlow

    decides(lambda question: 0.02 if SENTENCE in question else 0.97)
    saved, _ = _saved(FROM_THE_RECORD)
    decides(lambda question: 0.02 if SENTENCE in question else 0.6)  # unsure, so the LLM grader is asked

    class TooSlow(type(_grader([]))):
        def _generate(self, *args: Any, **kwargs: Any) -> Any:
            raise ModelAttemptTooSlow("one grading attempt passed its deadline")

    again = asyncio.run(regrade(saved[0], rules=(FROM_THE_RECORD,), model=TooSlow(messages=iter([]), asked=[])))

    assert again["result"] == GRADER_ERROR and "ModelAttemptTooSlow" in again["explanation"]
    assert again["tier"] == "chat-manager" and again["criteria"] == []
