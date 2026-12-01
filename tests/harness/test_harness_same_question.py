"""Two calls written differently that ask the same question (PS-97).

**A repeat was recognised only when it was written byte for byte the same.** TexWright paid for two that were not: a
`bulk-case-dossiers` call naming the same cases in a different order, and a `filter-trials` call differing only in its
page size, 50 then 20 then 8, when every page held all 8 matches. Each read as a new question and ran.

Whether a difference changes the answer is the product's to say, per tool, as which tools are repeatable is: an
argument whose order does not matter, and a page size with the product's own test of whether a result held every
match. Driven through `build_chat_agent` with scripted models, as a product runs it.
"""

from __future__ import annotations

import asyncio
import dataclasses
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field

from rag_wright.harness import SameQuestion, WorkerReport, build_chat_agent, start_run, worker_spec
from tests.harness.fabric import _a_context, _fabric, _resources, _settings
from tests.harness.test_harness_answered_by_dispatch import _call, _Script

IDS = [f"LT-{n}" for n in range(8)]
MATCHED = 8


class Done(WorkerReport):
    note: str = Field(default="", description="What was done")


class TrialSurface:
    """Prices lots and filters trials, and keeps every call that actually ran."""

    def __init__(self) -> None:
        self.ran: list[tuple[str, dict[str, Any]]] = []

    def build(self, context: Any, resources: Any, *, only: Any = None) -> list[Any]:
        surface = self

        @tool
        def cost_lots(lot_ids: list[str], currency: str = "USD") -> dict:
            """Price stock lots by their lot ids."""
            surface.ran.append(("cost_lots", {"lot_ids": lot_ids, "currency": currency}))
            return {"priced": len(lot_ids), "currency": currency}

        @tool
        def filter_trials(season: str, per_page: int) -> dict:
            """Filter the trials of a season, one page at a time."""
            surface.ran.append(("filter_trials", {"season": season, "per_page": per_page}))
            return {"matched": MATCHED, "trials": [f"T-{n}" for n in range(min(per_page, MATCHED))]}

        tools = {"trials.cost": cost_lots, "trials.filter": filter_trials}
        return [t for name, t in tools.items() if only is None or name in set(only)]

    @property
    def exposed_names(self) -> set[str]:
        return {"trials.cost", "trials.filter"}


class Scripted(GenericFakeChatModel):
    def bind_tools(self, tools: Any, **_kwargs: Any) -> Any:
        return self

    def bind(self, **_kwargs: Any) -> Any:
        return self


def _every_page_held(result: Any) -> bool:
    return isinstance(result, dict) and len(result.get("trials", [])) >= result.get("matched", 0)


SAME = {"cost_lots": SameQuestion(unordered=frozenset({"lot_ids"})),
        "filter_trials": SameQuestion(page_size="per_page", complete=_every_page_held)}


def _run(*worker_turns: AIMessage, same_question: Any = None) -> tuple[TrialSurface, list[Any]]:
    """The chat-manager delegates, the orchestrator dispatches one worker, which makes `worker_turns`."""
    surface = TrialSurface()

    def worker(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("trial_worker", "Prices lots and filters trials.", "You work on trials.",
                           surface.build(context, resources), Done, ledger=ledger, definition=definition)

    definition = dataclasses.replace(
        _fabric(), surface=surface, planning={"trials.cost": "a worker's", "trials.filter": "a worker's"},
        workers=(worker,), routing=None, repeatable=frozenset({"cost_lots", "filter_trials"}), question_argument={},
        same_question=SAME if same_question is None else same_question)
    replies = (_call("task", {"description": "Work on the trials.", "subagent_type": "orchestrator"}, "d1"),
               _call("task", {"description": "Work on the trials.", "subagent_type": "trial_worker"}, "t1"),
               *worker_turns, _call("Done", {"status": "done", "note": "done"}, "r1"),
               AIMessage(content="Done."), AIMessage(content="Done."))
    shown: list[Any] = []

    class Watching(Scripted):
        def _generate(self, messages: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any) -> Any:
            shown.append(list(messages))
            return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)

    agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=definition,
                             model=Watching(messages=_Script(replies)), checkpointer=InMemorySaver())
    asyncio.run(start_run(agent, _a_context(), message="Work on the trials.", run_id="same-question"))
    return surface, shown


def _said(shown: list[Any], call_id: str) -> str:
    return next(str(m.content) for messages in shown for m in messages
                if isinstance(m, ToolMessage) and m.tool_call_id == call_id)


# --- an argument whose order does not matter --------------------------------------------------------------------


def test_THE_SAME_IDS_IN_A_DIFFERENT_ORDER_ARE_THE_SAME_QUESTION() -> None:
    surface, shown = _run(_call("cost_lots", {"lot_ids": IDS}, "w1"),
                          _call("cost_lots", {"lot_ids": list(reversed(IDS))}, "w2"))

    assert [name for name, _ in surface.ran] == ["cost_lots"], surface.ran
    assert "the order of lot_ids" in _said(shown, "w2"), _said(shown, "w2")


def test_DIFFERENT_IDS_ARE_A_DIFFERENT_QUESTION() -> None:
    surface, _ = _run(_call("cost_lots", {"lot_ids": IDS}, "w1"),
                      _call("cost_lots", {"lot_ids": IDS[:-1]}, "w2"))

    assert len(surface.ran) == 2, surface.ran


def test_ANOTHER_ARGUMENT_THAT_DIFFERS_IS_STILL_A_DIFFERENT_QUESTION() -> None:
    surface, _ = _run(_call("cost_lots", {"lot_ids": IDS, "currency": "USD"}, "w1"),
                      _call("cost_lots", {"lot_ids": list(reversed(IDS)), "currency": "EUR"}, "w2"))

    assert len(surface.ran) == 2, surface.ran


def test_ORDER_MATTERS_WHERE_THE_PRODUCT_DID_NOT_SAY_IT_DOES_NOT() -> None:
    surface, _ = _run(_call("cost_lots", {"lot_ids": IDS}, "w1"),
                      _call("cost_lots", {"lot_ids": list(reversed(IDS))}, "w2"), same_question={})

    assert len(surface.ran) == 2, surface.ran


def test_THE_SAME_IDS_IN_ANOTHER_ORDER_IN_ONE_TURN_ARE_ASKED_ONCE() -> None:
    """**Calls in one turn run side by side**, so neither is in the record when the other is checked (live, PS-97)."""
    both = AIMessage(content="", tool_calls=[
        {"name": "cost_lots", "args": {"lot_ids": IDS}, "id": "w1", "type": "tool_call"},
        {"name": "cost_lots", "args": {"lot_ids": list(reversed(IDS))}, "id": "w2", "type": "tool_call"}])
    surface, _ = _run(both)

    assert len(surface.ran) == 1, surface.ran


def test_TWO_PAGE_SIZES_IN_ONE_TURN_BOTH_RUN() -> None:
    """**No page has come back yet** to say it held every match."""
    both = AIMessage(content="", tool_calls=[
        {"name": "filter_trials", "args": {"season": "SS26", "per_page": 50}, "id": "w1", "type": "tool_call"},
        {"name": "filter_trials", "args": {"season": "SS26", "per_page": 20}, "id": "w2", "type": "tool_call"}])
    surface, _ = _run(both)

    assert len(surface.ran) == 2, surface.ran


# --- a page size ----------------------------------------------------------------------------------------------------


def test_A_SMALLER_PAGE_AFTER_ONE_THAT_HELD_EVERY_MATCH_IS_THE_SAME_QUESTION() -> None:
    surface, shown = _run(_call("filter_trials", {"season": "SS26", "per_page": 50}, "w1"),
                          _call("filter_trials", {"season": "SS26", "per_page": 20}, "w2"),
                          _call("filter_trials", {"season": "SS26", "per_page": 8}, "w3"))

    assert surface.ran == [("filter_trials", {"season": "SS26", "per_page": 50})], surface.ran
    assert "the page size" in _said(shown, "w3"), _said(shown, "w3")


def test_A_LARGER_PAGE_AFTER_ONE_THAT_WAS_CUT_RUNS() -> None:
    surface, _ = _run(_call("filter_trials", {"season": "SS26", "per_page": 5}, "w1"),
                      _call("filter_trials", {"season": "SS26", "per_page": 20}, "w2"))

    assert [args["per_page"] for _, args in surface.ran] == [5, 20], surface.ran


def test_A_PAGE_OF_ANOTHER_SEASON_RUNS() -> None:
    surface, _ = _run(_call("filter_trials", {"season": "SS26", "per_page": 50}, "w1"),
                      _call("filter_trials", {"season": "AW26", "per_page": 20}, "w2"))

    assert len(surface.ran) == 2, surface.ran


def test_A_COMPLETENESS_TEST_THAT_FAILS_RUNS_THE_CALL() -> None:
    """**Never a reason a run fails**: a product's test that raises means "not known to be complete"."""
    def broken(result: Any) -> bool:
        raise KeyError("matched")

    surface, _ = _run(_call("filter_trials", {"season": "SS26", "per_page": 50}, "w1"),
                      _call("filter_trials", {"season": "SS26", "per_page": 20}, "w2"),
                      same_question={"filter_trials": SameQuestion(page_size="per_page", complete=broken)})

    assert len(surface.ran) == 2, surface.ran


def test_A_PAGE_SIZE_NEEDS_ITS_COMPLETENESS_TEST() -> None:
    with pytest.raises(ValueError, match="complete"):
        SameQuestion(page_size="per_page")


def test_A_TOOL_NOT_REPEATABLE_CANNOT_BE_DECLARED_THE_SAME_QUESTION() -> None:
    with pytest.raises(ValueError, match="repeatable"):
        dataclasses.replace(_fabric(), repeatable=frozenset(), same_question=SAME)
