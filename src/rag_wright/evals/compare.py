"""One eval before a change and after it: which cases it fixed, which it broke, and which cannot be told.

**A case is judged by `right(item, output)`**, the product's own function, or its named checks (`checked_by`); a model's
output is never compared with another's. **A difference counts only when every repeat agrees**: a case that is right in one
repeat and wrong in the next, before or after, is unstable, since the difference may be chance. A call that failed is
no answer, so its case is neither fixed nor broken.

**A change made while looking at cases can fit those cases and nothing else**, so `hold_back` sets some aside to compare on
once it is finished.
"""
from __future__ import annotations

import hashlib
from typing import Any, Callable, Mapping, Optional

from rag_wright.contracts.evals import (CaseChange, Change, EvalComparison, EvalReport, GoldItem, GoldSet, ItemResult,
                                        ScorerResult)

#: `(item, output) -> bool`: whether the output is right for the item.
Right = Callable[[GoldItem, Any], bool]


def checked_by(checks: Mapping[str, Right], otherwise: Optional[Right] = None) -> Right:
    """The check each item names in `metadata["check"]`, as the function that judges it; `otherwise` judges the items that
    name none, against what they expect."""
    def right(item: GoldItem, output: Any) -> bool:
        name = item.metadata.get("check")
        check = checks.get(name) if name else otherwise
        if check is None:
            raise ValueError(f"case {item.id}: " + (f"no check is named {name!r}" if name else
                             "it names no check, and there is no `otherwise` to compare it with what it expects"))
        return check(item, output)

    return right


def score_answers(gold: GoldSet, predictions: Mapping[str, Any], *, right: Right, share: float = 1.0) -> ScorerResult:
    """A scorer of any answers `right` can judge. Gate: the share of cases that are right, at least `share`. A case with no
    answer is not right. Diagnostics: the ids of the wrong ones, and of those with no answer."""
    unanswered = [item.id for item in gold.items if item.id not in predictions]
    wrong = [item.id for item in gold.items if item.id in predictions and not _judged(right, item, predictions[item.id])]
    got = 1 - (len(wrong) + len(unanswered)) / len(gold.items)
    return ScorerResult(scorer="answers", passed=got >= share, gate={"right": got}, thresholds={"right": share},
                        diagnostics={"n": len(gold.items), "wrong": wrong, "no_answer": unanswered})


def hold_back(gold: GoldSet, share: float = 0.3) -> tuple[GoldSet, GoldSet]:
    """`gold` in two: the cases to work with, and about `share` of them to keep unseen until the change is finished. Items
    of one `group` stay together. A case is always on the same side, however many are added later.

    Raises `ValueError` when a side would be empty, as one can be with a handful of groups."""
    if not 0 < share < 1:
        raise ValueError(f"share={share!r} is not between 0 and 1")

    def held(item: GoldItem) -> bool:
        digest = hashlib.sha256(f"held back:{item.group or item.id}".encode()).digest()
        return int.from_bytes(digest[:8], "big") < share * 2**64

    sides = [[item for item in gold.items if held(item) is wanted] for wanted in (False, True)]
    if not all(sides):
        raise ValueError(f"{len(gold.items)} cases in {len(gold.groups())} groups leave one side empty at share={share}: "
                         "add cases, or choose another share")
    work, unseen = sides
    return (gold.model_copy(update={"items": work}),
            gold.model_copy(update={"items": unseen, "name": f"{gold.name} (held back)"}))


def compare_evals(gold: GoldSet, before: EvalReport, after: EvalReport, right: Right) -> EvalComparison:
    """What changed for each case of `gold` between two reports. The reports may hold more cases, so two runs of the whole
    set can be compared on each part of `hold_back`; neither calls the task again. Raises `ValueError` for reports of two
    different sets or versions, or with a case of `gold` missing."""
    if (before.gold_set, before.gold_version) != (after.gold_set, after.gold_version):
        raise ValueError(f"the reports are of {before.gold_set!r} {before.gold_version} and {after.gold_set!r} "
                         f"{after.gold_version}: run both on one set")
    was, now = ({result.item_id: result for result in report.items} for report in (before, after))
    if missing := [item.id for item in gold.items if item.id not in was or item.id not in now]:
        raise ValueError(f"no result for {', '.join(missing[:10])}")
    return EvalComparison(gold_set=gold.name, gold_version=gold.version, repeats=(before.repeats, after.repeats),
                          cases=[_change(item, was[item.id], now[item.id], right) for item in gold.items])


def _change(item: GoldItem, was: ItemResult, now: ItemResult, right: Right) -> CaseChange:
    counts = [sum(_judged(right, item, output) for output, error in zip(result.outputs, result.errors) if error is None)
              for result in (was, now)]
    errors = [next((error for error in result.errors if error is not None), None) for result in (was, now)]
    change: Change
    if any(errors):
        change = "no_answer"
    elif any(0 < count < len(result.outputs) for count, result in zip(counts, (was, now))):
        change = "unstable"
    else:
        change = {(False, True): "fixed", (True, False): "broke", (True, True): "still_right",
                  (False, False): "still_wrong"}[counts[0] > 0, counts[1] > 0]
    return CaseChange(item_id=item.id, change=change, right_before=counts[0], right_after=counts[1],
                      error_before=errors[0], error_after=errors[1])


def _judged(right: Right, item: GoldItem, output: Any) -> bool:
    """**Only a bool is taken**: a check that returns why an answer is wrong would read as right."""
    said = right(item, output)
    if not isinstance(said, bool):
        raise TypeError(f"case {item.id}: a check says True or False, not {said!r}")
    return said
