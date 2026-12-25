"""`examples/harness_quickstart.py` is a working product, not a sketch: run here with a scripted model (PS-69)."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path

from langchain_core.messages import AIMessage

from tests.harness.fabric import scripted

EXAMPLE = Path(__file__).parents[2] / "examples" / "harness_quickstart.py"


def _example():
    spec = importlib.util.spec_from_file_location("harness_quickstart", EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # a dataclass resolves its annotations through its module
    spec.loader.exec_module(module)
    return module


def _call(name: str, args: dict, ident: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": ident, "type": "tool_call"}])


def test_THE_EXAMPLE_PRODUCT_DELEGATES_AND_RELAYS_ITS_WORKERS_ANSWER() -> None:
    """One scripted model for every tier: the chat-manager delegates, the orchestrator dispatches the ticket worker,
    which reads and reports, and the answer is relayed. (A tool binding the run's scope inside a nested tier is
    `test_harness_tiers.py`'s.)"""
    example = _example()
    model = scripted(
        _call("task", {"description": "Which tickets are open?", "subagent_type": "orchestrator"}, "c1"),
        _call("task", {"description": "List the open tickets.", "subagent_type": "ticket_worker"}, "o1"),
        _call("list_open_tickets", {}, "w1"),
        _call("OpenTickets", {"status": "done", "open": ["pump P-3 leaking", "door sensor stuck"]}, "w2"),
        AIMessage(content="Two tickets are open at site-1: pump P-3 leaking, door sensor stuck."),
        AIMessage(content="Two tickets are open at site-1: pump P-3 leaking and door sensor stuck."),
    )

    run = asyncio.run(example.ask("Which tickets are open?", organisation="acme", site="site-1", model=model))

    assert run.state["messages"][-1].content == "Two tickets are open at site-1: pump P-3 leaking and door sensor stuck."


def test_THE_EXAMPLE_WORKERS_HOLD_EVERY_OPERATION() -> None:
    from rag_wright.harness import worker_operations

    example = _example()

    assert worker_operations(example.DEFINITION, example.DeskContext("acme", "site-1")) == set(example.OPERATIONS)


def test_A_SYMPTOM_AS_A_PERSON_SAYS_IT_FINDS_THE_SIMILAR_TICKETS() -> None:
    """**PS-81**: requiring every word of the symptom found nothing for "pump P-3 leaking at the seal", and a model
    told "nothing" searched again and again: six worker dispatches in one live run, fourteen rephrasings in the next."""
    example = _example()
    resources = example.DeskResources(tickets={"site-1": ["pump P-3 leaking", "door sensor stuck"],
                                               "site-2": ["pump P-7 leaking"]})
    (search,) = example.DeskSurface().build(example.DeskContext(organisation="acme", site="site-1"), resources,
                                           only=["desk.find_similar_faults"])

    found = search.invoke({"symptom": "Pump P-3 leaking at the seal"})

    # by site (PS-120): the desk's skill on escalating asks for the sites, and a model that cannot see them asks a person
    assert found["similar"] == {"site-1": ["pump P-3 leaking"], "site-2": ["pump P-7 leaking"]}
    assert search.invoke({"symptom": "door sensor"})["similar"] == {"site-1": ["door sensor stuck"]}


def test_THE_WORKERS_REPORT_KEEPS_WHICH_TICKET_MATCHED_WHICH_SYMPTOM() -> None:
    """**PS-86**: the report is all the orchestrator sees of a worker. A flat list for an eight-symptom question lost
    which ticket matched which symptom, and the orchestrator re-dispatched one worker five times for one symptom."""
    example = _example()

    report = example.FaultFindings(status="done", tickets={
        "pump leaking": {"site-1": ["pump P-3 leaking"], "site-2": ["pump P-7 leaking"]}, "belt slipping": {}})

    assert report.tickets["pump leaking"] == {"site-1": ["pump P-3 leaking"], "site-2": ["pump P-7 leaking"]}
    assert report.tickets["belt slipping"] == {}


def test_A_QUESTION_THE_RUN_STOPS_ON_IS_SHOWN() -> None:
    """**PS-120**: a run that stopped to ask printed an empty line, so the person never saw the question."""
    example = _example()
    model = scripted(_call("ask_the_user", {"question": "Which pump?"}, "c1"))

    run = asyncio.run(example.ask("Is it leaking again?", organisation="acme", site="site-1", model=model))

    assert example.said(run) == "It asks: Which pump?"
