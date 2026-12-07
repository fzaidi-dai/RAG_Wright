"""The routing gold sets measure the harness's own decisions on a product built from it (HD-1).

**A gold label that is not an option the tier actually holds measures nothing.** So every D1 label is checked against
the tools Loom's chat-manager is really built with, every D2 label against Loom's roster, and every set is balanced
per option, because the gate is each option's floor (`score_classification`), not overall accuracy.
"""

from __future__ import annotations

import re
from collections import Counter


from rag_wright.api import GoldItem, GoldSet
from rag_wright.harness import worker_operations
from tests.harness.fabric import _a_context
from tests.harness.gold import gold
from tests.harness.gold.loom import D1_OPTIONS, WORKERS, loom
from tests.harness.gold.scoring import accepted, score_choice

#: Words that would mean an item came from another product or a client's data rather than being authored here.
NOT_LOOM = re.compile(r"\b(rulewright|texwright|escorts|contract|clause|matter|indemnit\w*|liabilit\w*)\b", re.I)


def test_D1_OPTIONS_ARE_WHAT_THE_CHAT_MANAGER_ROUTES_BETWEEN() -> None:
    """ADR-0160: the chat-manager holds no product tool, so D1 is asking, delegating or replying, whatever the variant."""
    assert set(D1_OPTIONS) == {"ask_the_user", "delegate", "reply"}


def test_D1_LABELS_ARE_OPTIONS_AND_EVERY_OPTION_IS_SEEN() -> None:
    """Not balanced since the relabelling (a direct tool became `delegate`): the gate is each label's floor, and the
    smaller label keeps every item it had."""
    items = gold("d1").items
    counts = Counter(accepted(i.expected)[0] for i in items)

    assert set(counts) == set(D1_OPTIONS), counts
    assert min(counts.values()) >= 6, counts
    for item in items:
        labels = accepted(item.expected)
        assert set(labels) <= set(D1_OPTIONS), f"{item.id}: {labels}"
        assert len(labels) == len(set(labels)), item.id


def test_D2_LABELS_ARE_THE_ROSTER_AND_EACH_WORKER_IS_SEEN_BOTH_WAYS() -> None:
    items = gold("d2").items
    # the roster's workers hold every operation Loom exposes (ADR-0160)
    assert worker_operations(loom(), _a_context()) == loom().surface.exposed_names
    for item in items:
        assert set(item.expected) <= set(WORKERS), item.id
    for worker in WORKERS:
        needed = sum(worker in i.expected for i in items)
        # the record reads were the orchestrator's own "none" briefs before ADR-0160: four of them
        least = 4 if worker == "records_worker" else 10
        assert needed >= least and len(items) - needed >= 10, f"{worker}: {needed} of {len(items)}"


def test_B1_IS_BALANCED_AND_EVERY_REFERS_BACK_ITEM_HAS_EARLIER_TURNS() -> None:
    items = gold("b1").items
    counts = Counter(i.expected for i in items)

    assert counts == {"self_contained": 10, "refers_back": 10}
    assert all(i.input["turns"] for i in items if i.expected == "refers_back")


def test_NO_ITEM_COMES_FROM_ANOTHER_PRODUCT_OR_A_CLIENT() -> None:
    for name in ("d1", "d2", "b1"):
        for item in gold(name).items:
            assert not NOT_LOOM.search(str(item.input)), f"{item.id}: {item.input}"


def test_THE_GUARD_CATCHES_A_PLANTED_FOREIGN_ITEM() -> None:
    """Planted, because the real sets comply and would prove nothing about the pattern."""
    assert NOT_LOOM.search("Which clause caps liability in this matter?")
    assert not NOT_LOOM.search("Which mills can we order from?")


def _planted() -> GoldSet:
    """Planted, so each rule of the scorer is shown on a case built to exercise it."""
    return GoldSet(name="planted", version="1", items=[
        GoldItem(id="own", input="", expected="read_order"),
        GoldItem(id="alternative", input="", expected=["read_lab_report", "delegate"]),
        GoldItem(id="wrong", input="", expected=["read_lab_report", "delegate"]),
        GoldItem(id="missing", input="", expected="read_order"),
    ])


def test_AN_ACCEPTABLE_ALTERNATIVE_IS_CORRECT_AND_COUNTED_UNDER_THE_ITEMS_OWN_LABEL() -> None:
    result = score_choice(_planted(), {"own": "read_order", "alternative": "delegate", "wrong": "answer"}, floor=0.5)

    assert result.diagnostics["per_label"] == {"read_order": {"n": 2, "accuracy": 0.5},
                                               "read_lab_report": {"n": 2, "accuracy": 0.5}}
    assert result.diagnostics["alternatives"] == 1
    assert result.diagnostics["accuracy"] == 0.5


def test_A_WRONG_CHOICE_IS_A_CONFUSION_AND_A_MISSING_ONE_AN_ERROR() -> None:
    result = score_choice(_planted(), {"own": "read_order", "alternative": "delegate", "wrong": "answer"}, floor=0.5)

    assert result.diagnostics["errors"] == 1
    assert {"own": "read_lab_report", "chose": "answer", "count": 1} in result.diagnostics["confusions"]
    assert {"own": "read_order", "chose": "None", "count": 1} in result.diagnostics["confusions"]


def test_THE_GATE_IS_THE_WEAKEST_LABEL() -> None:
    every = {"own": "read_order", "alternative": "delegate", "wrong": "delegate", "missing": "answer"}

    assert score_choice(_planted(), every, floor=0.5).passed
    assert not score_choice(_planted(), every, floor=0.6).passed
    assert score_choice(_planted(), every, floor=0.6).gate == {"min_label_accuracy": 0.5}
