"""A tool call written as text is not an answer (PS-94).

**TexWright's report**: a turn ended with `<tool_call><tool_call>{"function": "filter_trials", ...}</tool_call>` as the
person's whole answer; no tool ran and the run read as finished. Later runs gave three more forms: bare
`{"tool": ..., "arguments": ...}` JSON, a lone `</invoke>`, and `<tool_call> <function=NAME> <parameter=NAME>`. A
product holding the run sees only prose, so the harness is the one place that can tell.

**And the call the parser rejects**: langchain keeps a call whose arguments do not parse in `invalid_tool_calls`, which
the agent never routes (langchain 1.4.2 `factory.py`), so the reply has no call and, without text, nothing at all.

Either is asked once more, told nothing ran and to make the call as a tool call or answer in text; a second ends the
tier with what came back, and the run does not read back as complete.

Driven through `build_chat_agent` and `start_run` with one scripted model, shared by every tier.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from rag_wright.harness import RunBudget, RunOutcome, outcome_of, start_run
from tests.harness.fabric import _a_context
from tests.harness.precedents import _call, _delegate
from tests.harness.test_harness_unoffered_tools import DISPATCHED, WORKER, _agent, _reported

#: The four forms TexWright caught as a person's answer, as their traces show them.
FORMS = {
    "doubled_tag": 'Let me look at what the record holds.\n\n<tool_call>\n<tool_call>\n'
                   '{"function": "case_dossier", "args": {"case": "3146"}}\n</tool_call>',
    "bare_json": '{"tool": "case_dossier", "arguments": {"case": "3146"}}',
    "lone_close": "</invoke>",
    "function_parameter": '<tool_call> <function=case_dossier> <parameter=case> 3146',
}


def _told(model: Any, call: int) -> str:
    return [str(m.content) for m in model.shown[call] if isinstance(m, HumanMessage)][-1]


def _outcome(run: Any) -> RunOutcome:
    return outcome_of(SimpleNamespace(values=run.state, interrupts=()))


@pytest.mark.parametrize("form", FORMS.values(), ids=FORMS.keys())
def test_A_TOOL_CALL_WRITTEN_AS_TEXT_IS_ASKED_FOR_AGAIN_AND_NEVER_REACHES_THE_PERSON(form: str) -> None:
    agent, _, model = _agent(AIMessage(content=form), AIMessage(content="3146 finished at 420 GSM."))

    run = asyncio.run(start_run(agent, _a_context(), message="What GSM did 3146 finish at?"))

    assert run.state["messages"][-1].content == "3146 finished at 420 GSM."
    assert "as text" in _told(model, -1) and "did not run" in _told(model, -1), _told(model, -1)


def test_A_REASK_ANSWERED_WITH_A_REAL_CALL_RUNS_IT() -> None:
    """On the worker, which holds the product's tools (the chat-manager holds none): re-asked, it makes the real call."""
    agent, surface, _ = _agent(
        _delegate(), _call("task", {"description": "The GSM of 3146.", "subagent_type": WORKER}, "t1"),
        AIMessage(content=FORMS["doubled_tag"]), _call("case_dossier", {"case": "3146"}, "c1"),
        _call("FabricFindings", {"status": "done", "need": "", "swatches": ["3146"]}, "r1"),
        AIMessage(content="420 GSM."), AIMessage(content="3146 finished at 420 GSM."))

    run = asyncio.run(start_run(agent, _a_context(), message="What GSM did 3146 finish at?"))

    assert surface.ran == ["case_dossier"]
    assert run.state["messages"][-1].content == "3146 finished at 420 GSM."


def test_A_TOOL_CALL_WRITTEN_AS_TEXT_TWICE_ENDS_THE_TURN_AND_IT_DID_NOT_COMPLETE() -> None:
    agent, _, _ = _agent(AIMessage(content=FORMS["bare_json"]), AIMessage(content=FORMS["lone_close"]))

    run = asyncio.run(start_run(agent, _a_context(), message="What GSM did 3146 finish at?"))

    final = str(run.state["messages"][-1].content)
    assert "stops here" in final and "<" not in final and '"tool"' not in final, final
    assert _outcome(run) is RunOutcome.NOTHING_CAME_BACK


def test_AN_ORCHESTRATORS_REPORT_WRITTEN_AS_A_TOOL_CALL_IS_ASKED_FOR_AGAIN() -> None:
    markup = '<tool_call> <function=write_todos> <parameter=todos> [{"content": "Search all record types"}]'
    agent, _, _ = _agent(*DISPATCHED, AIMessage(content=markup), AIMessage(content="The closest precedent is 3204."),
                         AIMessage(content="3204."))

    run = asyncio.run(start_run(agent, _a_context(), message="The precedents of 3146, please."))

    assert _reported(run) == "The closest precedent is 3204."


def test_A_CALL_THAT_COULD_NOT_BE_READ_IS_TOLD_SO() -> None:
    unreadable = AIMessage(content="", invalid_tool_calls=[
        {"type": "invalid_tool_call", "name": "case_dossier", "args": '{"case": "31', "id": "c1",
         "error": "Expecting value"}])
    agent, _, model = _agent(unreadable, AIMessage(content="3146 finished at 420 GSM."))

    run = asyncio.run(start_run(agent, _a_context(), message="What GSM did 3146 finish at?"))

    assert run.state["messages"][-1].content == "3146 finished at 420 GSM."
    assert "`case_dossier`" in _told(model, -1) and "could not be read" in _told(model, -1), _told(model, -1)


def test_AN_ANSWER_THAT_QUOTES_DATA_IS_AN_ANSWER() -> None:
    answer = 'Its spec reads {"weight": "420 GSM", "function": "lining"}; the tool returned it as <b>final</b>.'
    agent, _, model = _agent(AIMessage(content=answer))

    run = asyncio.run(start_run(agent, _a_context(), message="What is the spec of 3146?"))

    assert run.state["messages"][-1].content == answer
    assert len(model.shown) == 1 and _outcome(run) is RunOutcome.COMPLETE


SPENT_MARKUP = '<tool_call>\n<function=write_todos>\n<parameter=todos>\n[{"content": "Dispatch the workers"}]'


def test_A_SPENT_ORCHESTRATOR_IS_TOLD_IT_HAS_NO_TOOLS_NOT_TO_MAKE_THE_CALL() -> None:
    """**Measured live**: offered no tools, a spent orchestrator wrote `write_todos` as text, and told to "make it as a
    tool call" it wrote it again. A tier with no tools is told so."""
    agent, _, model = _agent(*DISPATCHED, AIMessage(content=SPENT_MARKUP), AIMessage(content="The closest is 3204."),
                             AIMessage(content="3204."), budget=RunBudget(dispatches=1))

    asyncio.run(start_run(agent, _a_context(), message="The precedents of 3146, please."))

    told = _told(model, -2)
    assert "no tools" in told and "as a tool call" not in told, told


def test_A_STOP_HANDS_UP_WHAT_CAME_BACK_NOT_THE_DISPATCHES_IT_REFUSED() -> None:
    """**Measured live, twice**: a stop listed the refused dispatches' "(none yet ...)" and the spent signpost beside
    the worker's report, and the chat-manager told the person that report was "a leftover artifact, not a real
    result"."""
    three = AIMessage(content="", tool_calls=[
        {"name": "task", "args": {"description": f"The precedents of 314{n}.", "subagent_type": WORKER},
         "id": f"t{n}", "type": "tool_call"} for n in range(3)])
    agent, _, _ = _agent(_delegate(), three, *DISPATCHED[2:], AIMessage(content=SPENT_MARKUP),
                         AIMessage(content=SPENT_MARKUP), AIMessage(content="3204."), budget=RunBudget(dispatches=1))

    run = asyncio.run(start_run(agent, _a_context(), message="The precedents of 3146, please."))

    report = _reported(run)
    assert "3204" in report and "stands" in report, report
    assert "none yet" not in report and "You have dispatched" not in report, report


def test_A_BUDGET_STOP_IS_NOT_AN_ANSWER_EITHER() -> None:
    """One rule for every stop: a chat-manager stopped by the run's budget on its model calls reads back as cut off,
    not as answered. Its calls here are filesystem calls it is signposted away from, since it holds no product tool
    (ADR-0160); a signposted call runs nothing, so it spends model calls and no tool share."""
    calls = [_call("ls", {"path": f"/notes{n}"}, f"c{n}") for n in range(6)]
    agent, _, _ = _agent(*calls, budget=RunBudget(model_calls=5, tool_calls=50, reserve=2))

    run = asyncio.run(start_run(agent, _a_context(), message="Read the dossiers of 3140 to 3145."))
    assert "budget ran out" in str(run.state["messages"][-1].content), run.state["messages"][-1].content
    assert _outcome(run) is RunOutcome.PARTIAL
