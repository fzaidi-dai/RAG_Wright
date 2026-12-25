"""WP-7 live: three models vote on one task, and one model votes with itself at a raised temperature, its answers in prose
compared by meaning; and each other way a vote ends, forced by members told to report different things (about 50 calls,
under $0.10)."""

from __future__ import annotations

import pytest

from rag_wright.harness import Judge, RunOutcome, Same, Vote, WorkerReport, worker_spec
from tests.harness.fabric import FabricToolSurface, _a_context, _fabric, _resources
from tests.harness.test_harness_cascade_live import _ask

pytestmark = pytest.mark.model

MODELS = {"flash": "deepseek-flash", "qwen": "qwen4-35b", "older": "deepseek-v4.1-flash"}


class Finding(WorkerReport):
    #: One sentence.
    finding: str


def test_THREE_MODELS_VOTE() -> None:
    run, spent = _ask(None, "worker", "Match: cotton poplin, 120 gsm.",
                      pattern=Vote(MODELS, same=Same(exact={"swatches": sorted}), repeat_safe=True))

    (record,) = spent.patterns
    assert run.outcome is RunOutcome.COMPLETE and run.state["structured_response"].swatches, record
    assert len(record.agreed) == 2 and {a.model_id for a in record.attempts} <= set(MODELS.values())
    assert all(a.outcome == "done" and a.model_calls >= 2 for a in record.attempts), "each looked for itself"


def test_ONE_MODEL_VOTES_WITH_ITSELF_UNDER_AN_ORCHESTRATOR() -> None:
    run, spent = _ask(None, "orchestrator", "Which one swatch matches cotton poplin at 120 gsm? Name its id.", report=Finding,
                      pattern=Vote({"flash": MODELS["flash"]}, same=Same(meaning=("finding",)), times=3, temperature=0.7,
                                   repeat_safe=True))

    (record,) = spent.patterns
    assert run.outcome is RunOutcome.COMPLETE and len(record.agreed) >= 2, record
    assert "poplin" in str(run.state["messages"][-1].content).lower()


def _says(finding: str, model: str) -> dict:
    """A member that looks as the others do and reports this, whatever it found."""
    return worker_spec("matcher", "Finds fabric compositions.", "Call match_compositions with the requirement once, then "
                       f"report `finding` as exactly this and nothing else: {finding}",
                       FabricToolSurface().build(_a_context(), _resources()), Finding, definition=_fabric(),
                       model_id=MODELS[model])


def _voted(findings: tuple[str, str, str], judge: Judge | None = None) -> tuple:
    members = {name: _says(finding, name) for name, finding in zip(MODELS, findings, strict=True)}
    run, spent = _ask(None, "worker", "Match: cotton poplin, 120 gsm.", report=Finding,
                      pattern=Vote(members, same=Same(exact=("finding",)), judge=judge, repeat_safe=True))
    (record,) = spent.patterns
    assert [a.outcome for a in record.attempts] == ["done"] * 3, record
    return run, record


def test_THE_THIRD_ATTEMPT_SETTLES_A_VOTE_THE_FIRST_TWO_DID_NOT() -> None:
    run, record = _voted(("cotton-poplin-120gsm", "wool-felt", "cotton-poplin-120gsm"))
    assert run.outcome is RunOutcome.COMPLETE and run.state["structured_response"].finding == "cotton-poplin-120gsm"
    assert record.agreed == (1, 3)


def test_WITH_NO_MAJORITY_THERE_IS_NO_ANSWER_AND_THE_COMPETING_ONES_ARE_TOLD() -> None:
    run, record = _voted(("cotton-poplin-120gsm", "wool-felt", "silk-satin"))
    said = str(run.state["messages"][-1].content)
    assert run.outcome is RunOutcome.PARTIAL and run.state["structured_response"] is None and record.agreed == ()
    assert all(one in said for one in ("cotton-poplin-120gsm", "wool-felt", "silk-satin")), said


def test_THE_JUDGE_CHOOSES_BY_THE_EVIDENCE_WHEN_THERE_IS_NO_MAJORITY() -> None:
    judge = Judge({"supported": "The fabric id in `finding` is one that a tool's result returned as a match."},
                  model_id="qwen3.8-27b-or")
    run, record = _voted(("wool-felt", "silk-satin", "cotton-poplin-120gsm"), judge)
    assert run.outcome is RunOutcome.COMPLETE and run.state["structured_response"].finding == "cotton-poplin-120gsm"
    assert "the judge chose attempt 3" in record.settled and all(a.judged for a in record.attempts)
