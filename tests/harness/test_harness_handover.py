"""Large results passed by reference (PS-96).

**Nothing piped one worker's result to the next.** A tool's result landed whole in the worker's context, the worker
wrote it out again in its report, the report stayed in the orchestrator's context for every later call, and whatever the
next worker needed was written out again in a brief and again as a tool's arguments: the same data through the models
three or four times, every value copied by a model that can change what it copies.

So a large result is held in the LangGraph store where it is produced, and models pass a reference to it: a tool
receives the value, exactly, put in by code; `read_result` shows a model the part it names; the person's answer carries
values. Driven through `build_chat_agent` with scripted models, as a product runs it.
"""

from __future__ import annotations

import asyncio
import dataclasses
import itertools
import json
from typing import Any

import pytest
from langchain.agents.middleware.types import ModelResponse
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from pydantic import Field

from rag_wright.harness import (
    CHAT_MANAGER_PROMPT,
    RecordTheContext,
    WorkerReport,
    build_chat_agent,
    forget_held,
    guessed_identifiers,
    start_run,
    worker_spec,
)
from rag_wright.harness import handover
from rag_wright.harness.handover import HELD_UNDER, held_namespace, selected
from tests.harness.fabric import _a_context, _fabric, _resources, _settings
from tests.harness.precedents import _call, _Script

LOTS = [{"lot_id": f"LT-26-{417 + i:04d}-{i:08x}", "gsm": round(150 + i * 3.17, 2), "composition": "95% cotton"}
        for i in range(30)]
IDS = [lot["lot_id"] for lot in LOTS]
#: What `find_lots` returned, held where it ran: the first result held in a run.
FOUND_REF = "@h0000000001"
#: The finder's report, held on the orchestrator: the second.
REPORT_REF = "@h0000000002"


@pytest.fixture(autouse=True)
def _ids_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reference ids drawn in order, so a scripted model can name the one a run will hold."""
    drawn = itertools.count(1)
    monkeypatch.setattr(handover, "_draw", lambda: f"h{next(drawn):010x}")


class Lots(WorkerReport):
    lots: list[dict] = Field(default_factory=list, description="Every lot found")


class Costs(WorkerReport):
    priced: int = Field(default=0, description="How many lots were priced")


class LotSurface:
    """Finds lots and prices them, and keeps what each price call received."""

    def __init__(self, *, summarised: bool = False) -> None:
        self.priced: list[Any] = []
        self.summarised = summarised

    def build(self, context: Any, resources: Any, *, only: Any = None) -> list[Any]:
        surface = self

        @tool
        def find_lots(enquiry: str) -> dict:
            """Find the stock lots matching an enquiry."""
            return {"result": f"30 lots match {enquiry}", "lots": LOTS} if surface.summarised else {"lots": LOTS}

        @tool
        def cost_lots(lot_ids: list[str]) -> dict:
            """Price stock lots by their lot ids."""
            surface.priced.append(lot_ids)
            return {"priced": len(lot_ids)}

        tools = {"lots.find": find_lots, "lots.cost": cost_lots}
        return [t for name, t in tools.items() if only is None or name in set(only)]

    @property
    def exposed_names(self) -> set[str]:
        return {"lots.find", "lots.cost"}


class Watching(GenericFakeChatModel):
    """One scripted model for every tier, keeping what each call was shown."""

    shown: list[list[Any]] = []

    def bind_tools(self, tools: Any, **_kwargs: Any) -> Any:
        return self

    def bind(self, **_kwargs: Any) -> Any:
        return self

    def _generate(self, messages: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any) -> Any:
        self.shown.append(list(messages))
        return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)


def _definition(surface: LotSurface, **changes: Any) -> Any:
    def finder(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("lot_finder", "Finds stock lots.", "You find lots.",
                           surface.build(context, resources, only=["lots.find"]), Lots, ledger=ledger,
                           definition=definition)

    def costing(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("costing_worker", "Prices stock lots.", "You price lots.",
                           surface.build(context, resources, only=["lots.cost"]), Costs, ledger=ledger,
                           definition=definition)

    definition = dataclasses.replace(
        _fabric(), surface=surface, workers=(finder, costing), routing=None,
        **{"hold_over": 1000, "repeatable": frozenset(), "question_argument": {}, **changes})
    return definition


def _task(description: str, worker: str, ident: str) -> AIMessage:
    return _call("task", {"description": description, "subagent_type": worker}, ident)


#: The chat-manager delegates; the orchestrator dispatches the finder, which finds 30 lots and reports them by reference.
FOUND = (_call("task", {"description": "Find the lots for ENQ-58 and price them.", "subagent_type": "orchestrator"},
               "d1"),
         _task("Find the lots for ENQ-58.", "lot_finder", "t1"),
         _call("find_lots", {"enquiry": "ENQ-58"}, "w1"),
         _call("Lots", {"status": "done", "lots": f"{FOUND_REF}.lots"}, "r1"))
#: The same, with the finder writing the lots out itself, as a worker shown them in full does.
WRITTEN_OUT = (*FOUND[:3], _call("Lots", {"status": "done", "lots": LOTS}, "r1"))

BRIEF = f"Price every lot in {REPORT_REF}.lots[].lot_id"
PRICE = _call("cost_lots", {"lot_ids": f"{REPORT_REF}.lots[].lot_id"}, "w2")


def _priced_with(*costing_turns: AIMessage, answer: str = "Priced 30 lots.") -> tuple[AIMessage, ...]:
    """The orchestrator dispatches the costing worker by reference; the worker's own turns; the answers up."""
    return (_task(BRIEF, "costing_worker", "t2"), *costing_turns,
            _call("Costs", {"status": "done", "priced": 30}, "r2"),
            AIMessage(content="Priced 30 lots."), AIMessage(content=answer))


def _run(*replies: AIMessage, saver: Any = None, store: Any = None, surface: LotSurface | None = None,
         message: str = "Find the lots for ENQ-58 and price them.",
         **changes: Any) -> tuple[LotSurface, list[list[Any]], Any]:
    surface = surface or LotSurface()
    model, shown = Watching(messages=_Script(replies)), []
    model.shown = shown
    agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=_definition(surface, **changes),
                             model=model, checkpointer=saver or InMemorySaver(), store=store)
    run = asyncio.run(start_run(agent, _a_context(), message=message, run_id="run-1"))
    return surface, shown, run


def _after(shown: list[list[Any]], call_id: str) -> list[Any]:
    """The first call shown the result of `call_id`."""
    return next(messages for messages in shown
                if any(isinstance(m, ToolMessage) and m.tool_call_id == call_id for m in messages))


def _result(messages: list[Any], call_id: str) -> str:
    return next(str(m.content) for m in messages if isinstance(m, ToolMessage) and m.tool_call_id == call_id)


def _opening(shown: list[list[Any]], brief: str) -> list[Any]:
    """The first call of the worker given `brief`."""
    return next(messages for messages in shown
                if any(isinstance(m, HumanMessage) and str(m.content) == brief for m in messages))


def _held(store: Any) -> dict[str, Any]:
    return {item.key: item.value["value"] for item in store.search(HELD_UNDER, limit=100)}


# --- a large result is held where the tool runs -----------------------------------------------------------------


def test_A_LARGE_TOOL_RESULT_REACHES_THE_WORKER_AS_A_REFERENCE() -> None:
    _, shown, _ = _run(*FOUND, *_priced_with(PRICE))

    assert json.loads(_result(_after(shown, "w1"), "w1")) == {"$ref": FOUND_REF, "holds": "1 field: lots"}


def test_A_HELD_RESULT_IS_DESCRIBED_BY_ITS_OWN_SUMMARY() -> None:
    _, shown, _ = _run(*FOUND, *_priced_with(PRICE), surface=LotSurface(summarised=True))

    assert json.loads(_result(_after(shown, "w1"), "w1"))["holds"] == "30 lots match ENQ-58"


def test_A_TOOL_MARKED_IN_FULL_IS_SHOWN_IN_FULL() -> None:
    _, shown, _ = _run(*WRITTEN_OUT, *_priced_with(PRICE), shown_in_full=frozenset({"find_lots"}))

    assert json.loads(_result(_after(shown, "w1"), "w1")) == {"lots": LOTS}


def test_A_FAILURE_IS_NEVER_HELD() -> None:
    """**A failure is the model's to read**, however long it is."""
    from langchain.tools.tool_node import ToolCallRequest

    failed = ToolMessage(content="x" * 5000, tool_call_id="w1", name="find_lots", status="error")
    request = ToolCallRequest(tool_call={"name": "find_lots", "args": {}, "id": "w1"}, tool=None, state={},
                              runtime=None)
    shelf = handover.Shelf(InMemoryStore(), "t")

    assert handover.PassByReference(over=1000, product=frozenset({"find_lots"}))._hold(request, failed, shelf) is failed


def test_A_SMALL_RESULT_IS_SHOWN_AS_IT_IS() -> None:
    _, shown, _ = _run(*FOUND, *_priced_with(PRICE))

    assert json.loads(_result(_after(shown, "w2"), "w2")) == {"priced": 30}


def test_HOLDING_TURNED_OFF_SHOWS_EVERY_RESULT_IN_FULL() -> None:
    _, shown, _ = _run(*WRITTEN_OUT, AIMessage(content="Found."), AIMessage(content="Found."), hold_over=None)

    assert json.loads(_result(_after(shown, "w1"), "w1")) == {"lots": LOTS}
    assert json.loads(_result(_after(shown, "t1"), "t1"))["lots"] == LOTS


# --- a report carries references, and the orchestrator is shown references --------------------------------------


def test_A_REPORT_THAT_NAMES_A_HELD_RESULT_IS_READ_WITH_ITS_VALUE() -> None:
    """**A field typed as a list accepts the reference**: the report is read with the value the reference names."""
    store = InMemoryStore()
    _run(*FOUND, *_priced_with(PRICE), store=store)

    assert _held(store)[REPORT_REF[1:]] == {"status": "done", "need": "", "lots": LOTS}


def test_A_LARGE_FIELD_OF_A_REPORT_REACHES_THE_ORCHESTRATOR_AS_A_REFERENCE() -> None:
    _, shown, _ = _run(*FOUND, *_priced_with(PRICE))

    report = json.loads(_result(_after(shown, "t1"), "t1"))

    assert report["status"] == "done", "a report's small fields are shown as they are"
    assert report["lots"] == {"$ref": f"{REPORT_REF}.lots", "holds": "30 items, each with composition, gsm, lot_id"}
    assert not any(lot_id in json.dumps(report) for lot_id in IDS), "the lots themselves reached the orchestrator"


def test_A_SMALL_REPORT_IS_SHOWN_WHOLE() -> None:
    _, shown, _ = _run(*FOUND, *_priced_with(PRICE))

    assert json.loads(_result(_after(shown, "t2"), "t2")) == {"status": "done", "need": "", "priced": 30}


def test_A_MODEL_IS_TOLD_A_REFERENCE_COUNTS_AS_GIVEN() -> None:
    _, shown, _ = _run(*FOUND, *_priced_with(PRICE))

    system = str(next(m for m in _after(shown, "t1") if isinstance(m, SystemMessage)).content)

    assert "read_result" in system and "counts as given" in system, system[-800:]


# --- the next worker is handed the reference, and its tool the value ---------------------------------------------


def test_A_REFERENCE_PASSED_AS_A_TOOLS_ARGUMENT_IS_THE_VALUE_EXACTLY() -> None:
    surface, _, _ = _run(*FOUND, *_priced_with(PRICE))

    assert surface.priced == [IDS], surface.priced


def test_THE_NEXT_WORKER_IS_SHOWN_THE_REFERENCE_NOT_THE_DATA() -> None:
    _, shown, _ = _run(*FOUND, *_priced_with(PRICE))

    opening = _opening(shown, BRIEF)

    assert not any(lot_id in " ".join(str(m.content) for m in opening) for lot_id in IDS)
    assert "counts as given" in str(opening[0].content), "the worker is not told how to use the reference it was handed"


def test_READ_RESULT_SHOWS_ONLY_THE_PART_ASKED_FOR() -> None:
    _, shown, _ = _run(*FOUND, *_priced_with(_call("read_result", {"reference": f"{REPORT_REF}.lots[2].gsm"}, "w2")))

    assert json.loads(_result(_after(shown, "w2"), "w2")) == LOTS[2]["gsm"]


def test_A_REFERENCE_THAT_NAMES_NOTHING_IS_SIGNPOSTED_AND_THE_TOOL_DOES_NOT_RUN() -> None:
    surface, shown, _ = _run(*FOUND, *_priced_with(_call("cost_lots", {"lot_ids": "@h00000000ff.lots[].lot_id"},
                                                         "w2")))

    said = _result(_after(shown, "w2"), "w2")

    assert surface.priced == [], "a tool ran on a reference that names nothing"
    assert "@h00000000ff" in said and FOUND_REF in said and REPORT_REF in said, said


def test_A_REPEAT_THROUGH_A_DIFFERENT_REFERENCE_TO_THE_SAME_VALUES_IS_SERVED_FROM_THE_RECORD() -> None:
    """**Suppression compares what the tool receives**: the finder's result and its report name the same ids."""
    again = _call("cost_lots", {"lot_ids": f"{FOUND_REF}.lots[].lot_id"}, "w3")
    surface, shown, _ = _run(*FOUND, *_priced_with(PRICE, again), repeatable=frozenset({"cost_lots"}))

    assert surface.priced == [IDS], "the same question ran twice"
    assert "already made this exact call" in _result(_after(shown, "w3"), "w3")


# --- the person sees values ---------------------------------------------------------------------------------------


def test_A_REFERENCE_LEFT_IN_THE_ANSWER_IS_REPLACED_WITH_ITS_VALUE() -> None:
    _, _, run = _run(*FOUND, *_priced_with(PRICE, answer=f"Priced these lots:{REPORT_REF}.lots[].lot_id"))

    answer = str(run.state["messages"][-1].content)

    assert answer == "Priced these lots:\n" + "\n".join(f"- {lot_id}" for lot_id in IDS), answer


# --- where it is kept ---------------------------------------------------------------------------------------------


def test_EACH_HELD_RESULT_IS_ITS_OWN_ITEM_IN_THE_STORE() -> None:
    store = InMemoryStore()
    _run(*FOUND, *_priced_with(PRICE), store=store)

    assert _held(store) == {FOUND_REF[1:]: {"lots": LOTS},
                            REPORT_REF[1:]: {"status": "done", "need": "", "lots": LOTS}}


def test_A_REFERENCE_FROM_AN_EARLIER_TURN_STILL_RESOLVES() -> None:
    """**Kept with the thread**: a follow-up, on an agent built afresh on the run's checkpointer and store."""
    saver, store, surface = InMemorySaver(), InMemoryStore(), LotSurface()
    _run(*FOUND, AIMessage(content="Found 30 lots."), AIMessage(content="Found 30 lots."), saver=saver, store=store,
         surface=surface)

    _run(_call("task", {"description": "Price those lots.", "subagent_type": "orchestrator"}, "d2"),
         *_priced_with(PRICE), saver=saver, store=store, surface=surface, message="Now price them.")

    assert surface.priced == [IDS], surface.priced


def test_A_DURABLE_RUN_WITH_NO_STORE_IS_REFUSED() -> None:
    class Durable(BaseCheckpointSaver):
        """A checkpointer that is not the in-memory one."""

    with pytest.raises(ValueError, match="hold_over=None"):
        build_chat_agent(_a_context(), _resources(), _settings(), definition=_definition(LotSurface()),
                         model=Watching(messages=iter([])), checkpointer=Durable())

    build_chat_agent(_a_context(), _resources(), _settings(), definition=_definition(LotSurface(), hold_over=None),
                     model=Watching(messages=iter([])), checkpointer=Durable())


def test_A_THREADS_HELD_RESULTS_ARE_REMOVED_WITH_IT() -> None:
    store = InMemoryStore()
    for n in range(3):
        store.put(held_namespace("thread-a"), f"h{n:010x}", {"value": n, "holds": ""})
    store.put(held_namespace("thread-b"), "h00000000ff", {"value": 9, "holds": ""})

    assert forget_held(store, "thread-a") == 3
    assert store.search(held_namespace("thread-a")) == [] and len(store.search(held_namespace("thread-b"))) == 1


# --- workers dispatched side by side -----------------------------------------------------------------------------


class ByWhatItWasShown(GenericFakeChatModel):
    """A model whose reply depends on what it was shown, so workers running side by side cannot take each other's."""

    def bind_tools(self, tools: Any, **_kwargs: Any) -> Any:
        return self

    def bind(self, **_kwargs: Any) -> Any:
        return self

    def _generate(self, messages: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any) -> Any:
        from langchain_core.outputs import ChatGeneration, ChatResult

        last, system = messages[-1], str(messages[0].content)
        if "You find lots." in system:
            reply = (_call("Lots", {"status": "done", "lots": LOTS}, f"r-{last.tool_call_id}")
                     if isinstance(last, ToolMessage) else _call("find_lots", {"enquiry": str(last.content)}, "w"))
        elif isinstance(last, HumanMessage) and CHAT_MANAGER_PROMPT.split(".")[0] not in system:
            # the orchestrator, handed the person's first message verbatim
            # **The same call id twice**, as a provider that does not make them unique gives.
            reply = AIMessage(content="", tool_calls=[
                {"name": "task", "args": {"description": f"Lots for ENQ-{n}.", "subagent_type": "lot_finder"},
                 "id": "p1", "type": "tool_call"} for n in (1, 2)])
        elif isinstance(last, HumanMessage):
            reply = _call("task", {"description": "Find lots for two enquiries.", "subagent_type": "orchestrator"}, "d1")
        else:
            reply = AIMessage(content="Both found.")
        return ChatResult(generations=[ChatGeneration(message=reply)])


def test_WORKERS_DISPATCHED_SIDE_BY_SIDE_ARE_HELD_UNDER_THEIR_OWN_REFERENCES() -> None:
    """**Even when the provider gives both dispatches one call id**: a reference id is drawn, not derived from it."""
    store = InMemoryStore()
    agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=_definition(LotSurface()),
                             model=ByWhatItWasShown(messages=iter([])), checkpointer=InMemorySaver(), store=store)
    asyncio.run(start_run(agent, _a_context(), message="Find lots for two enquiries.", run_id="side-by-side"))

    reports = [ref for ref, value in _held(store).items() if "status" in value]

    assert len(reports) == 2, _held(store).keys()


# --- the recording keeps both halves, and the detector reads them ------------------------------------------------


def _recorded(args: dict[str, Any]) -> dict[str, Any]:
    """One turn's recording of a `cost_lots` call, made by the recorder against a store holding the finder's result."""
    store = InMemoryStore()
    store.put(held_namespace("t"), FOUND_REF[1:], {"value": {"lots": LOTS}, "holds": ""})
    turn: dict[str, Any] = {"n": 1, "messages": [], "said": []}
    response = ModelResponse(result=[AIMessage(content="", tool_calls=[
        {"name": "cost_lots", "args": args, "id": "x", "type": "tool_call"}])])
    RecordTheContext({}, "worker")._reply(turn, response, (store, {"configurable": {"thread_id": "t"}}))
    return {"dispatches": [f"Price every lot in {FOUND_REF}.lots"], "system_prompt": "", "turns": [turn]}


def test_THE_RECORDING_KEEPS_WHAT_THE_MODEL_WROTE_AND_WHAT_THE_TOOL_RECEIVED() -> None:
    call = _recorded({"lot_ids": f"{FOUND_REF}.lots[].lot_id"})["turns"][0]["said"][0]["tool_calls"][0]

    assert call["args"] == {"lot_ids": f"{FOUND_REF}.lots[].lot_id"} and call["received"] == {"lot_ids": IDS}


def test_AN_ID_PASSED_BY_REFERENCE_IS_NOT_A_GUESSED_ONE() -> None:
    """**A narrowed reference** is not in the brief as written, and code supplied every id it names."""
    guessed = guessed_identifiers({"cost_lots": "lot_ids"})

    assert guessed(_recorded({"lot_ids": f"{FOUND_REF}.lots[].lot_id"})) is None
    assert guessed(_recorded({"lot_ids": ["LT-99-9999"]})) is not None, "an id nobody supplied is still reported"


# --- what a reference selects -------------------------------------------------------------------------------------


def test_A_REFERENCE_SELECTS_A_FIELD_AN_ITEM_OR_A_FIELD_OF_EVERY_ITEM() -> None:
    held = {"h0000000001": {"status": "done", "lots": LOTS}}

    assert selected(held, "@h0000000001") == {"status": "done", "lots": LOTS}
    assert selected(held, "@h0000000001.lots[].lot_id") == IDS
    assert selected(held, "@h0000000001.lots[3]") == LOTS[3]
    assert selected(held, "@h0000000001.lots[3].gsm") == LOTS[3]["gsm"]
