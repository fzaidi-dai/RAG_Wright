"""The measurement of a second try (`eval/model_routing/second_try`): its checker tells right from wrong, neither limit can
be passed, and a rejected answer goes both ways with the engine's own words."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from eval.model_routing import second_try as st
from eval.model_routing.ledger import LimitReached
from eval.model_routing.terminal import scripted_model
from rag_wright.harness import Judge
from tests.harness.precedents import _call

pytestmark = pytest.mark.skipif(not st.DATA.exists(), reason="BFCL is not downloaded")


def _says(calls: list, ident: str) -> Any:
    return _call("Calls", {"status": "done", "calls": calls}, ident)


def _ledger(tmp_path: Path, calls: int = 50) -> st.Capped:
    return st.Capped(tmp_path / "l.db", 2.0, calls)


def test_THE_80_TASKS_ARE_THE_SAME_EACH_TIME_AND_THE_CHECKER_TELLS_RIGHT_FROM_WRONG() -> None:
    chosen = st.tasks()
    assert len(chosen) == len(set(chosen)) == 80
    for task in chosen:
        right = st.reference(task)
        assert st.grade(task, right)[0]
        assert not st.grade(task, [])[0] and not st.grade(task, right + right[:1])[0], task
        assert not st.grade(task, [{**right[0], "function": "another"}, *right[1:]])[0], task


def test_A_CALL_PAST_THE_NUMBER_AGREED_IS_REFUSED(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path, calls=2)
    ledger.hold("a", "m", 0.1), ledger.hold("a", "m", 0.1)
    with pytest.raises(LimitReached, match="2 calls"):
        ledger.hold("a", "m", 0.1)


def test_A_JUDGES_OWN_MODEL_HOLDS_ITS_COST_FIRST(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from rag_wright.harness import models

    monkeypatch.setenv("OPENROUTER_API_KEY", "none")
    ledger, plain = _ledger(tmp_path), models.agent_chat_model
    with st.judges_pay(ledger):
        made = models.agent_chat_model(None, "qwen4-35b")
    guard = next(c for c in made.callbacks if isinstance(c, st.PayFirst))
    assert guard.ledger is ledger and made.max_tokens == st.MAX_TOKENS and models.agent_chat_model is plain


def _one(tmp_path: Path, first: Any, second: Any = None, go_on: bool = True) -> tuple[dict, Any, Any]:
    task = st.tasks()[0]
    right = st.reference(task)

    def check(answer: Any) -> str | None:
        return None if [c.model_dump() for c in answer.report.calls] == right else "values: the size is wrong"

    cheap = scripted_model(_says(first or right, "a1"), _says(second or right, "a2"))
    strong = scripted_model(_says(right, "s1"))
    row = asyncio.run(st.one(task, "qwen4-35b", _ledger(tmp_path), may_go_on=lambda: go_on, made=cheap, strong=strong,
                             judge=Judge({"x": "y"}, check=check), decider=_Yes()))
    return row, cheap, strong


class _Yes:
    async def yes_no(self, run: str, state: Any, questions: dict) -> dict[str, float]:
        return dict.fromkeys(questions, 1.0)


WRONG = [{"function": "another", "arguments": {}}]


def test_AN_ACCEPTED_ANSWER_ENDS_THERE(tmp_path: Path) -> None:
    row, _cheap, _strong = _one(tmp_path, None)
    assert row["first"]["right"] and row["judged"]["accepted"] and "second" not in row and "strong" not in row


def test_A_REJECTED_ANSWER_GOES_BOTH_WAYS(tmp_path: Path) -> None:
    row, _cheap, _strong = _one(tmp_path, WRONG)
    assert not row["first"]["right"] and "size is wrong" in row["judged"]["why"]
    assert row["second"]["right"] and row["judged_again"]["accepted"] and row["strong"]["right"]
    said = st.report([row])
    assert "wrong rejected 1" in said and "second right 1" in said and "strong right 1" in said


def test_PAST_THE_NUMBER_AGREED_A_REJECTED_ANSWER_GOES_NO_FURTHER(tmp_path: Path) -> None:
    row, _cheap, _strong = _one(tmp_path, WRONG, go_on=False)
    assert not row["judged"]["accepted"] and "second" not in row and "strong" not in row


def test_THE_SAME_ANSWER_AGAIN_IS_NOT_JUDGED_AGAIN(tmp_path: Path) -> None:
    row, _cheap, _strong = _one(tmp_path, WRONG, WRONG)
    assert "judged_again" not in row and not row["second"]["right"] and "same again 1" in st.report([row])
