"""WP-7 live: three models vote on one task, and one model votes with itself at a raised temperature, its answers in prose
compared by meaning (about 25 calls, under $0.05)."""

from __future__ import annotations

import pytest

from rag_wright.harness import RunOutcome, Same, Vote, WorkerReport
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
