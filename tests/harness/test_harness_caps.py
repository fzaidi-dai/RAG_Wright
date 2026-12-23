"""A tier stopped by its per-invocation cap was cut off, and says so (WP-1c).

LangChain's call-limit middlewares end the agent with an ordinary AI message ("Model call limits exceeded: run limit
(25/25)"). Nothing told it from an answer, so the run read back `complete`, and what the tier's tools had found was not
in it. A cap now stops a tier as the run's budget does: marked as a stop, carrying what came back.
"""

from __future__ import annotations

import asyncio
import dataclasses
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from rag_wright.harness import AgentDoor, RunBudget, RunOutcome, worker_spec
from rag_wright.harness.errors import MODEL_CALLS_PER_INVOCATION
from tests.harness.fabric import FabricFindings, _a_context, _fabric, _resources, _settings
from tests.harness.precedents import PrecedentSurface, _call, recording

DONE = _call("FabricFindings", {"status": "done", "swatches": ["poplin"]}, "r1")


def _match(n: int) -> AIMessage:
    return _call("case_dossier", {"case": f"poplin {n}"}, f"m{n}")


def _door(entry: str, *script: AIMessage, **caps: int) -> AgentDoor:
    def worker(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("matcher", "Matches compositions.", "You match.",
                           PrecedentSurface().build(context, resources), FabricFindings, ledger=ledger,
                           definition=_fabric(), **caps)

    definition = dataclasses.replace(_fabric(), surface=PrecedentSurface(), workers=(worker,), routing=None,
                                     repeatable=frozenset(), question_argument={},
                                     budget=RunBudget(model_calls=100, tool_calls=200))
    model, _offered = recording(*script)
    return AgentDoor(definition=definition, settings=_settings(), resources_for=lambda _context: _resources(),
                     entry=entry, model=model, **({"worker": "matcher"} if entry == "worker" else {}))


def _run(door: AgentDoor, message: str = "Match poplin.") -> Any:
    return asyncio.run(door.ask(_a_context(), message))


@pytest.mark.parametrize("caps", [{"model_calls": 2}, {"tool_calls": 2}], ids=["model calls", "tool calls"])
def test_A_WORKER_STOPPED_BY_ITS_CAP_READS_BACK_AS_CUT_OFF_WITH_WHAT_CAME_BACK(caps: dict) -> None:
    run = _run(_door("worker", *(_match(n) for n in range(5)), **caps))
    last = run.state["messages"][-1].content

    found = [m.content for m in run.state["messages"] if isinstance(m, ToolMessage) and m.status != "error"]
    assert len(found) == 2 and run.outcome is RunOutcome.PARTIAL, (run.outcome, last)
    assert all(result in last for result in found) and "calls (2)" in last, last


def test_A_WORKER_THAT_REPORTS_ON_ITS_LAST_CALL_IS_COMPLETE() -> None:
    run = _run(_door("worker", _match(1), DONE, model_calls=2))

    assert run.outcome is RunOutcome.COMPLETE and run.state["structured_response"].swatches == ["poplin"]


def test_THE_TIER_ABOVE_A_CAPPED_WORKER_IS_HANDED_WHAT_IT_FOUND() -> None:
    run = _run(_door("orchestrator", _call("task", {"description": "Match.", "subagent_type": "matcher"}, "t1"),
                     _match(1), _match(2), AIMessage(content="Matched some."), model_calls=2))

    (handed,) = [str(m.content) for m in run.state["messages"] if isinstance(m, ToolMessage) and m.name == "task"]
    assert "limit of model calls (2)" in handed and "What came back before it did" in handed, handed
    assert run.outcome is RunOutcome.COMPLETE, "the orchestrator answered; only its worker was cut off"


def test_A_CHAT_MANAGER_STOPPED_BY_ITS_CAP_HAS_NOT_ANSWERED() -> None:
    looks = [_call("write_file", {"file_path": f"/n{n}.md", "content": "x"}, f"c{n}")
             for n in range(MODEL_CALLS_PER_INVOCATION + 1)]
    run = _run(_door("chat_manager", *looks))

    assert run.outcome is RunOutcome.PARTIAL, run.state["messages"][-1].content


def test_A_CAPPED_CHAT_MANAGER_HANDS_ON_ONLY_THIS_QUESTIONS_RESULTS() -> None:
    from rag_wright.harness.caps import ModelCallCap

    def asked(question: str, found: str) -> list:
        return [HumanMessage(content=question), _call("task", {}, found), ToolMessage(content=found, tool_call_id=found)]

    state = {"messages": [*asked("Pumps?", "P-3"), *asked("Fans?", "F-2")], "run_model_call_count": 4}
    told = {top: ModelCallCap(4, top=top).before_model(state, None)["messages"][-1].content for top in (True, False)}

    assert "F-2" in told[True] and "P-3" not in told[True] and "P-3" in told[False], told
