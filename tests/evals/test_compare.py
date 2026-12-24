"""EF-4: an eval before a change and after it (docs/specs/agent-run-evals/plan.md)."""
from __future__ import annotations

import asyncio
import functools
import itertools
import json
from typing import Any

import pytest

from rag_wright.api import (EvalComparison, GoldItem, GoldSet, arun_eval, checked_by, compare_evals, hold_back,
                            rescore_eval, score_answers)


def same(item: GoldItem, output: Any) -> bool:
    return item.expected == output


def _gold(*ids: str, **more: Any) -> GoldSet:
    return GoldSet(name="wrong answers", version="1", items=[GoldItem(id=i, input=i, expected="right") for i in ids], **more)


def _report(gold: GoldSet, repeats: int = 3, **answers: list[Any]) -> Any:
    """A report in which each case answers as listed, one a repeat; an exception is raised."""
    left = {ident: iter(given) for ident, given in answers.items()}

    async def task(item: GoldItem) -> Any:
        answer = next(left[item.id])
        if isinstance(answer, Exception):
            raise answer
        return answer

    return asyncio.run(arun_eval(gold, task, [functools.partial(score_answers, right=same)], repeats=repeats, concurrency=1))


R, W = "right", "wrong"


def test_A_PLANTED_FIX_AND_A_PLANTED_REGRESSION_ARE_BOTH_REPORTED() -> None:
    gold = _gold("weight", "colour", "price", "width")
    before = _report(gold, weight=[W, W, W], colour=[R, R, R], price=[R, R, R], width=[W, W, W])
    after = _report(gold, weight=[R, R, R], colour=[W, W, W], price=[R, R, R], width=[W, W, W])
    found = compare_evals(gold, before, after, same)
    assert found.by_change == {"fixed": ["weight"], "broke": ["colour"], "unstable": [], "still_right": ["price"],
                               "still_wrong": ["width"], "no_answer": []}
    assert (found.cases[0].right_before, found.cases[0].right_after, found.repeats) == (0, 3, (3, 3))


@pytest.mark.parametrize("before,after", [([W, W, W], [R, R, W]), ([W, R, W], [R, R, R]), ([R, R, R], [R, W, R]),
                                          ([R, W, R], [W, W, W])])
def test_A_CASE_WHOSE_REPEATS_DISAGREE_IS_NEITHER_FIXED_NOR_BROKEN(before: list, after: list) -> None:
    gold = _gold("one")
    (case,) = compare_evals(gold, _report(gold, one=before), _report(gold, one=after), same).cases
    assert (case.change, case.right_before, case.right_after) == ("unstable", before.count(R), after.count(R))


def test_A_RUN_THAT_GAVE_NO_ANSWER_IS_NOT_A_WRONG_ONE() -> None:
    gold, failed = _gold("one", "two"), TimeoutError("too slow")
    before = _report(gold, one=[failed, failed, failed], two=[R, R, R])
    after = _report(gold, one=[R, R, R], two=[R, failed, R])
    one, two = compare_evals(gold, before, after, same).cases
    assert (one.change, one.error_before, one.error_after) == ("no_answer", "TimeoutError: too slow", None)
    assert (two.change, two.right_after, two.error_after) == ("no_answer", 2, "TimeoutError: too slow")
    scored = before.scores[0]
    assert (scored.gate, scored.passed) == ({"right": 0.5}, False)
    assert (scored.diagnostics["no_answer"], scored.diagnostics["wrong"]) == (["one"], [])


def test_THE_TWO_REPORTS_MAY_HAVE_DIFFERENT_REPEATS() -> None:
    gold = _gold("one")
    found = compare_evals(gold, _report(gold, repeats=1, one=[W]), _report(gold, repeats=2, one=[R, R]), same)
    assert found.by_change["fixed"] == ["one"] and found.repeats == (1, 2)


def test_REPORTS_THAT_CANNOT_BE_COMPARED_ARE_REFUSED() -> None:
    gold = _gold("one")
    report = _report(gold, one=[R, R, R])
    with pytest.raises(ValueError, match="run both on one set"):
        compare_evals(gold, report, report.model_copy(update={"gold_version": "2"}), same)
    with pytest.raises(ValueError, match="no result for two"):
        compare_evals(_gold("one", "two"), report, report, same)


def test_THE_COMPARISON_TRAVELS_AS_JSON() -> None:
    gold = _gold("one")
    found = compare_evals(gold, _report(gold, one=[W] * 3), _report(gold, one=[R] * 3), same)
    sent = json.loads(found.model_dump_json())
    assert sent["by_change"]["fixed"] == ["one"]
    assert EvalComparison.model_validate(sent) == found


# --- who says what is right -----------------------------------------------------------------------------------------


def test_A_CASE_IS_JUDGED_BY_THE_CHECK_IT_NAMES_AND_THE_OTHERS_BY_WHAT_THEY_EXPECT() -> None:
    named = GoldItem(id="named", input="q", expected=None, metadata={"check": "says_gsm"})
    plain = GoldItem(id="plain", input="q", expected="Poplin.", metadata={"check": None})
    right = checked_by({"says_gsm": lambda item, answer: "gsm" in answer}, otherwise=same)
    assert [right(named, "120 gsm"), right(named, "Poplin."), right(plain, "Poplin."), right(plain, "120 gsm")] == [
        True, False, True, False]
    with pytest.raises(ValueError, match="named.*says_gsm"):
        checked_by({}, otherwise=same)(named, "120 gsm")
    with pytest.raises(ValueError, match="plain.*otherwise"):
        checked_by({})(plain, "Poplin.")


@pytest.mark.parametrize("said", ["the weight is missing", None, 1])
def test_A_CHECK_THAT_DOES_NOT_SAY_TRUE_OR_FALSE_IS_REFUSED(said: Any) -> None:
    with pytest.raises(TypeError, match="one.*True or False"):
        score_answers(_gold("one"), {"one": R}, right=lambda item, answer: said)


def test_THE_SCORER_GATES_ON_THE_SHARE_THAT_IS_RIGHT_AND_SCORES_A_SAVED_REPORT() -> None:
    gold = _gold("a", "b", "c", "d")
    scored = score_answers(gold, {"a": R, "b": R, "c": R, "d": W}, right=same, share=0.75)
    assert (scored.passed, scored.gate, scored.diagnostics["wrong"]) == (True, {"right": 0.75}, ["d"])
    assert not score_answers(gold, {"a": R, "b": R, "c": R, "d": W}, right=same).passed
    report = _report(gold, repeats=1, a=[R], b=[R], c=[R], d=[W])
    lenient = functools.partial(score_answers, right=lambda item, answer: True)
    assert not report.passed and rescore_eval(report, gold, [lenient]).passed


# --- the cases kept unseen ------------------------------------------------------------------------------------------


def _many(count: int) -> GoldSet:
    items = [GoldItem(id=f"{group}-{n}", input=n, expected=R, group=f"g{group}") for group, n in
             itertools.product(range(count), range(2))]
    return GoldSet(name="wrong answers", version="1", items=items, description="d")


def test_HELD_BACK_CASES_ARE_WHOLE_GROUPS_AND_STAY_WHERE_THEY_ARE() -> None:
    gold = _many(100)
    work, unseen = hold_back(gold)
    assert {i.id for i in work.items} | {i.id for i in unseen.items} == {i.id for i in gold.items}
    assert not set(work.groups()) & set(unseen.groups())
    assert 0.2 < len(unseen.items) / len(gold.items) < 0.4
    assert work.name != unseen.name and work.local_only and unseen.local_only
    more_work, more_unseen = hold_back(_many(300))
    assert set(work.groups()) <= set(more_work.groups()) and set(unseen.groups()) <= set(more_unseen.groups())


def test_TWO_RUNS_OF_THE_WHOLE_SET_ARE_COMPARED_ON_EACH_PART() -> None:
    gold = _many(20)
    answers = {i.id: [W] for i in gold.items}
    before, after = _report(gold, 1, **answers), _report(gold, 1, **{ident: [R] for ident in answers})
    parts = [compare_evals(part, before, after, same).by_change["fixed"] for part in hold_back(gold)]
    assert all(parts) and sorted(itertools.chain(*parts)) == sorted(answers)


def test_A_SPLIT_THAT_WOULD_HOLD_NOTHING_BACK_IS_REFUSED() -> None:
    with pytest.raises(ValueError, match="one side empty"):
        hold_back(_gold("one"))
    for share in (0, 1, -0.5):
        with pytest.raises(ValueError, match="between 0 and 1"):
            hold_back(_many(20), share)
