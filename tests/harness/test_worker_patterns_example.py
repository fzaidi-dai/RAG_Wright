"""`examples/worker_patterns.py` is a working product: run here with a scripted model."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from tests.harness.fabric import scripted
from tests.harness.precedents import _call

EXAMPLE = Path(__file__).parents[2] / "examples" / "worker_patterns.py"


@pytest.fixture
def example(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("DESK_AGENT_MODEL", "deepseek-flash")
    monkeypatch.setenv("DESK_STRONG_MODEL", "qwen3.8-27b-or")
    spec = importlib.util.spec_from_file_location("worker_patterns_example", EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    # the desk's routing asks the decision model, which a scripted run has no use for
    module.DEFINITION = module.dataclasses.replace(module.DEFINITION, routing=None)
    return module


def _found(ticket: str, ident: str) -> AIMessage:
    return _call("FaultFindings", {"status": "done", "tickets": {"pump leaking": [ticket]}}, ident)


def test_A_TICKET_THE_DESK_DOES_NOT_HAVE_MOVES_THE_TASK_UP(example: Any) -> None:
    model = scripted(
        _call("task", {"description": example.QUESTION, "subagent_type": "orchestrator"}, "c1"),
        _call("task", {"description": "List the open tickets.", "subagent_type": "ticket_worker"}, "o1"),
        _call("list_open_tickets", {}, "w1"),
        _call("OpenTickets", {"status": "done", "open": ["pump P-3 leaking", "door sensor stuck"]}, "w2"),
        _call("task", {"description": "Compare: pump leaking.", "subagent_type": "fault_worker"}, "o2"),
        _call("find_similar_faults", {"symptom": "pump leaking"}, "f1"),
        _found("pump P-9 leaking", "f2"),  # no such ticket
        _found("pump P-7 leaking", "f3"),
        AIMessage(content="Two open; P-7 is alike."), AIMessage(content="Two are open, and P-7 leaked before."))

    run, (tickets, faults) = asyncio.run(example.ask(example.QUESTION, model=model))

    assert run.state["messages"][-1].content == "Two are open, and P-7 leaked before."
    assert [(a["member"], a["why"]) for a in tickets["attempts"]] == [("small", "a short brief: one lookup")]
    small, strong = faults["attempts"]
    assert "no record of ['pump P-9 leaking']" in small["not_accepted"]
    assert (strong["member"], strong["model_id"], strong["outcome"]) == ("strong", "qwen3.8-27b-or", "done")


def test_THE_ROUTE_SENDS_A_LONG_BRIEF_TO_THE_STRONG_MODEL(example: Any) -> None:
    task = example.RouteTask("ticket_worker", "x" * 700, ("small", "strong"), None, "r")
    assert example.by_length(task).member == "strong"
