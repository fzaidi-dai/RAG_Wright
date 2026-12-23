"""What a run spent, tier by tier, and the run-wide budget each tier is held to (PS-80).

**A product could not see a worker's turns**: `run.state` is the chat-manager's conversation, so "how many calls did
that tier take?" was answered from traces after the fact. `WhatTheRunSpent` is the run's tally, read the way the
decision ledger is.

**The per-invocation caps never bounded a run**: each dispatch counts afresh, so a run with several dispatches had no
bound on its bill. `AgentDefinition.budget` is that bound, and each tier keeps a reserve for the tiers above it, so a
worker that spends all it may still leaves the orchestrator and the chat-manager the calls to compose. A worker's own
per-invocation caps are `worker_spec(model_calls=, tool_calls=)`.

Driven through `build_chat_agent` and `start_run` with one scripted model, shared by every tier.
"""

from __future__ import annotations

import asyncio
import dataclasses
from typing import Any

import pytest
from langchain.agents.middleware import ModelCallLimitMiddleware, ToolCallLimitMiddleware
from langchain_core.messages import AIMessage

from rag_wright.harness import (
    RunBudget,
    WhatTheRunSpent,
    build_chat_agent,
    start_run,
    thread_for,
    worker_spec,
)
from rag_wright.harness.errors import MODEL_CALLS_PER_INVOCATION, TOOL_CALLS_PER_INVOCATION
from tests.harness.fabric import FabricFindings, FabricToolSurface, _a_context, _fabric, _resources, _settings
from tests.harness.precedents import PrecedentSurface, _call, _delegate, recording

QUESTION = "Which earlier development is closest to SDF 3146?"


def _agent(*replies: Any, budget: RunBudget = RunBudget(), workers: tuple = ()) -> tuple[Any, WhatTheRunSpent, list]:
    workers = workers or (_worker,)
    definition = dataclasses.replace(
        _fabric(), surface=PrecedentSurface(), workers=workers, routing=None, repeatable=frozenset(), question_argument={}, budget=budget)
    model, offered = recording(*replies)
    spent = WhatTheRunSpent()
    agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=definition, model=model, spent=spent)
    return agent, spent, offered


def _spend(spent: WhatTheRunSpent, run: Any) -> Any:
    return spent.of(thread_for(_a_context(), run.run_id))


def test_EACH_TIER_IS_COUNTED_UNDER_ITS_OWN_NAME() -> None:
    # the orchestrator's own todo list: it is offered no product operation (PS-84), and one it calls never runs (PS-93)
    agent, spent, _ = _agent(_delegate(), _call("write_todos", {"todos": []}, "o1"),
                             AIMessage(content="SDF 3204 is the closest."), AIMessage(content="SDF 3204."))

    run = asyncio.run(start_run(agent, _a_context(), message=QUESTION))

    tiers = _spend(spent, run).tiers
    assert (tiers["chat-manager"].invocations, tiers["chat-manager"].model_calls, tiers["chat-manager"].tool_calls) \
        == (1, 2, 1), "delegated, then answered: one `task` call"
    assert (tiers["orchestrator"].invocations, tiers["orchestrator"].model_calls, tiers["orchestrator"].tool_calls) \
        == (1, 2, 1)
    assert not any(tier.stopped_by_budget for tier in tiers.values())


def test_TOKENS_ARE_COUNTED_FROM_EACH_REPLY() -> None:
    metered = AIMessage(content="420 GSM.", usage_metadata={"input_tokens": 1200, "output_tokens": 30,
                                                           "total_tokens": 1230})
    agent, spent, _ = _agent(metered)

    run = asyncio.run(start_run(agent, _a_context(), message="What GSM did SDF 3146 finish at?"))

    chat = _spend(spent, run).of("chat-manager")
    assert (chat.input_tokens, chat.output_tokens) == (1200, 30)


def _worker(context: Any, resources: Any, ledger: Any = None) -> dict:
    return worker_spec("composition_worker", "Finds fabric compositions matching a requirement set.",
                       "You match requirement sets to fabric compositions.",
                       PrecedentSurface().build(context, resources),
                       FabricFindings, ledger=ledger, definition=_fabric())


def test_A_WORKER_STOPS_AT_THE_BUDGET_LESS_TWO_RESERVES_AND_THE_TIERS_ABOVE_STILL_ANSWER() -> None:
    """**TexWright's first property**: a tier cannot starve the tiers above it. Seven calls with a reserve of two: the
    worker may spend while the run is under three, the orchestrator under five, the chat-manager under seven."""
    dispatch = _call("task", {"description": "Match the poplin requirement.", "subagent_type": "composition_worker"},
                     "t1")
    agent, spent, _ = _agent(
        _delegate(), dispatch, _call("match_compositions", {"brief": "poplin"}, "w1"),
        AIMessage(content="The worker stopped; nothing matched in time."), AIMessage(content="Nothing matched yet."),
        budget=RunBudget(model_calls=7, tool_calls=100, reserve=2), workers=(_worker,))

    run = asyncio.run(start_run(agent, _a_context(), message=QUESTION))

    tiers = _spend(spent, run).tiers
    assert tiers["composition_worker"].stopped_by_budget and tiers["composition_worker"].model_calls == 1
    assert not tiers["orchestrator"].stopped_by_budget and not tiers["chat-manager"].stopped_by_budget
    assert run.state["messages"][-1].content == "Nothing matched yet."


def _look(n: int) -> AIMessage:
    """One of the chat-manager's own calls: it holds no product tool (ADR-0160), so its share is spent on its notes."""
    return _call("write_file", {"file_path": f"/memories/note-{n}.md", "content": "a note"}, f"c{n}")


def test_A_TIER_PAST_ITS_SHARE_OF_TOOL_CALLS_IS_CALLED_WITH_NO_TOOLS() -> None:
    agent, spent, offered = _agent(*[_look(n) for n in range(5)],
                                   AIMessage(content="Five dossiers read."),
                                   budget=RunBudget(model_calls=50, tool_calls=5, reserve=2))

    run = asyncio.run(start_run(agent, _a_context(), message="Read the dossiers of 3140 to 3144."))

    assert "write_file" in offered[4] and offered[5] == [], offered
    assert _spend(spent, run).of("chat-manager").stopped_by_budget
    assert run.state["messages"][-1].content == "Five dossiers read."


def test_A_TIER_PAST_ITS_SHARE_OF_MODEL_CALLS_ENDS_WITH_WHAT_IT_HAS() -> None:
    agent, spent, _ = _agent(*[_look(n) for n in range(10)],
                             budget=RunBudget(model_calls=5, tool_calls=100, reserve=2))

    run = asyncio.run(start_run(agent, _a_context(), message="Read every dossier."))

    chat = _spend(spent, run).of("chat-manager")
    assert chat.model_calls == 5 and chat.stopped_by_budget
    assert "budget" in run.state["messages"][-1].content


def test_A_WORKERS_OWN_CAPS_BOUND_THAT_WORKER_ALONE() -> None:
    def caps(spec: dict) -> tuple[int, int]:
        (model,) = [m for m in spec["middleware"] if isinstance(m, ModelCallLimitMiddleware)]
        (tools,) = [m for m in spec["middleware"] if isinstance(m, ToolCallLimitMiddleware)]
        return model.run_limit, tools.run_limit

    surface = FabricToolSurface().build(_a_context(), _resources(), only=["fabric.match_compositions"])
    capped = worker_spec("composition_worker", "d", "p", surface, FabricFindings, definition=_fabric(),
                         model_calls=6, tool_calls=9)
    default = worker_spec("composition_worker", "d", "p", surface, FabricFindings, definition=_fabric())

    assert caps(capped) == (6, 9)
    assert caps(default) == (MODEL_CALLS_PER_INVOCATION, TOOL_CALLS_PER_INVOCATION)


@pytest.mark.parametrize("budget", [dict(model_calls=4, reserve=2), dict(tool_calls=3, reserve=2), dict(reserve=0)])
def test_A_BUDGET_THAT_LEAVES_A_WORKER_NOTHING_IS_REFUSED(budget: dict) -> None:
    with pytest.raises(ValueError):
        RunBudget(**budget)


# --- per question, not per run (PS-88) -----------------------------------------------------------------------------


def _spend_the_chat_managers_share(budget: RunBudget) -> list[AIMessage]:
    """Replies that spend the chat-manager's whole share of model calls on one question: looks, then an answer."""
    reads = budget.model_calls - 1
    return [*[_look(n) for n in range(reads)], AIMessage(content="Read.")]


def test_THE_NEXT_QUESTION_IN_A_RUN_HAS_THE_BUDGET_AGAIN() -> None:
    """**Measured live (PS-87)**: with one `run_id` for a conversation, the budget was the conversation's -- once the
    first questions spent it, every later turn's hand-off came back with the budget message."""
    budget = RunBudget(model_calls=5, tool_calls=100, reserve=2)
    agent, spent, _ = _agent(*_spend_the_chat_managers_share(budget), AIMessage(content="SDF 3204 is the closest."),
                             budget=budget)

    asyncio.run(start_run(agent, _a_context(), message="Read the dossiers of 3140 to 3143.", run_id="r1"))
    run = asyncio.run(start_run(agent, _a_context(), message=QUESTION, run_id="r1"))

    assert run.state["messages"][-1].content == "SDF 3204 is the closest."


def test_THE_TALLY_STAYS_THE_RUNS() -> None:
    """The budget is per question; the bill is the run's."""
    budget = RunBudget(model_calls=5, tool_calls=100, reserve=2)
    agent, spent, _ = _agent(*_spend_the_chat_managers_share(budget), AIMessage(content="SDF 3204."), budget=budget)

    asyncio.run(start_run(agent, _a_context(), message="Read the dossiers of 3140 to 3143.", run_id="r1"))
    run = asyncio.run(start_run(agent, _a_context(), message=QUESTION, run_id="r1"))

    assert _spend(spent, run).of("chat-manager").model_calls == 6


def test_AN_ANSWER_TO_A_QUESTION_CONTINUES_THE_QUESTION_IT_ANSWERS() -> None:
    """A clarification is part of the question, not a new one: its budget is not reset by the person's answer."""
    from rag_wright.harness import resume_run

    budget = RunBudget(model_calls=5, tool_calls=100, reserve=2)
    replies = [*_spend_the_chat_managers_share(budget)[:-1], _call("ask_the_user", {"question": "Which season?"}, "q1"),
               AIMessage(content="never reached")]
    agent, spent, _ = _agent(*replies, budget=budget)

    run = asyncio.run(start_run(agent, _a_context(), message="Read every dossier.", run_id="r1"))
    assert run.waiting_on is not None, "the scripted question did not pause the run"
    run = asyncio.run(resume_run(agent, _a_context(), answer="SS26.", run_id="r1"))

    assert "budget" in run.state["messages"][-1].content


# --- a stop on the budget carries what came back (PS-88) ------------------------------------------------------------


def _stopped(tier: str, depth: int, *messages: Any, answered_needs: tuple[str, ...] = ()) -> str:
    """The message a tier ends with when its share of this question's model calls is already spent."""
    from types import SimpleNamespace

    from rag_wright.harness.budget import SpendTheRunBudget

    spent = WhatTheRunSpent()
    spent.of("run-1").of("other").model_calls = 10
    request = SimpleNamespace(messages=list(messages), state={"answered_needs": list(answered_needs)},
                              runtime=SimpleNamespace(config={"configurable": {"thread_id": "run-1"}}))
    _, stop = SpendTheRunBudget(spent, RunBudget(model_calls=10), tier=tier, depth=depth)._held(request)
    return stop.content


def _dispatched(report: str, call: str = "t1") -> tuple[AIMessage, Any]:
    from langchain_core.messages import ToolMessage

    return (AIMessage(content="", tool_calls=[{"name": "task", "args": {}, "id": call}]),
            ToolMessage(content=report, tool_call_id=call))


def test_A_TIER_STOPPED_BY_THE_BUDGET_HANDS_ON_WHAT_CAME_BACK() -> None:
    """**Measured live, three times (PS-87, PS-88)**: the orchestrator stopped on the budget returned only "stops here
    with what it has", with none of it -- and the chat-manager, reading no findings, said it had no ticket tool, looked
    on its filesystem and asked the person for a ticket system."""
    from langchain_core.messages import HumanMessage

    content = _stopped("orchestrator", 1, HumanMessage(content="Find pump leaks."),
                       *_dispatched('{"tickets": {"pump leaking": ["pump P-3 leaking"]}}'))

    assert "pump P-3 leaking" in content and "budget" in content, content


def test_WITH_NOTHING_BACK_IT_SAYS_THE_BUDGET_RAN_OUT_NOT_THAT_A_TOOL_IS_MISSING() -> None:
    """Its own filesystem's replies are not findings: a signpost passed on reads as a missing tool."""
    from langchain_core.messages import HumanMessage, ToolMessage

    looked = AIMessage(content="", tool_calls=[{"name": "ls", "args": {}, "id": "l1"}])
    content = _stopped("orchestrator", 1, HumanMessage(content="Find pump leaks."), looked,
                       ToolMessage(content="Tickets are not files.", tool_call_id="l1", name="ls"))

    assert "Tickets are not files" not in content and "budget" in content and "nothing" in content.lower(), content


def test_THE_CHAT_MANAGER_HANDS_ON_ONLY_WHAT_CAME_BACK_FOR_THIS_QUESTION() -> None:
    from langchain_core.messages import HumanMessage

    content = _stopped("chat-manager", 0, HumanMessage(content="Pump leaks?"), *_dispatched("P-3 and P-7.", "t1"),
                       AIMessage(content="P-3 and P-7."), HumanMessage(content="Fans?"), *_dispatched("F-2.", "t2"))

    assert "F-2." in content and "P-3 and P-7." not in content, content


# --- a need the person answered is handed on answered (PS-92) ---------------------------------------------------------

BLOCKED = '{"status":"blocked","need":"Which season?","swatches":[]}'
DONE = '{"status":"done","need":"","swatches":["b-1"]}'


def test_A_NEED_THE_PERSON_ANSWERED_IS_HANDED_ON_WITH_THE_ANSWER_NOT_AS_OUTSTANDING() -> None:
    """**Measured live on Qwen**: an orchestrator stopped on the budget after the person answered its worker's need
    handed up the old `blocked` report beside the new `done` one, and the chat-manager told the person the step was
    still blocked on a season they had already given."""
    from langchain_core.messages import HumanMessage

    from rag_wright.harness.batch import ANSWERS

    content = _stopped("orchestrator", 1, HumanMessage(content="Three steps."), *_dispatched(BLOCKED, "t1"),
                       HumanMessage(content=f"<{ANSWERS}>\nWhich season?\n\nThey answered: SS26\n</{ANSWERS}>"),
                       *_dispatched(DONE, "t2"), answered_needs=("t1",))

    assert '"blocked"' not in content, content
    assert "They answered: SS26" in content and '"b-1"' in content, content


def test_AN_ANSWER_TO_THE_TIERS_OWN_QUESTION_IS_HANDED_ON_WITH_ITS_QUESTION() -> None:
    """The person's reply alone ("SS26") says nothing to the tier reading it: what it answers goes with it."""
    from langchain_core.messages import HumanMessage, ToolMessage

    asked = AIMessage(content="", tool_calls=[{"name": "ask_the_user", "args": {"question": "Which season?"},
                                               "id": "q1"}])
    content = _stopped("orchestrator", 1, HumanMessage(content="Three steps."), asked,
                       ToolMessage(content="SS26", tool_call_id="q1", name="ask_the_user"), *_dispatched(DONE, "t2"))

    assert "Which season?" in content and "SS26" in content, content


def test_A_STOPPED_ORCHESTRATOR_RESUMED_AFTER_A_NEED_HANDS_UP_THE_ANSWERED_STEP_AS_DONE() -> None:
    """**End to end**: a worker blocks, the person answers, the step is re-run and done, and the orchestrator's budget
    runs out before it writes its own report. What the chat-manager is handed is what the run found."""
    from langchain_core.messages import ToolMessage

    from rag_wright.harness import resume_run, worker_spec

    surface = PrecedentSurface()

    def worker(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("w", "Finds precedents.", "You find precedents.",
                           surface.build(context, resources), FabricFindings,
                           ledger=ledger, definition=definition)

    definition = dataclasses.replace(
        _fabric(), surface=surface, workers=(worker,),
        routing=None, repeatable=frozenset(), question_argument={}, budget=RunBudget(model_calls=8, reserve=1))
    dispatch = lambda brief, ident: _call("task", {"description": brief, "subagent_type": "w"}, ident)  # noqa: E731
    report = lambda status, ident, **kw: _call("FabricFindings", {"status": status, **kw}, ident)  # noqa: E731
    # The orchestrator keeps dispatching after step B is done, as it did live, until its share is spent.
    model, _ = recording(_delegate(), dispatch("Step B.", "t1"), report("blocked", "r1", need="Which season?"),
                         dispatch("Step B in SS26.", "t2"), report("done", "r2", swatches=["b-1"]),
                         dispatch("Step C.", "t3"), dispatch("Step D.", "t4"), AIMessage(content="B: b-1."))
    agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=definition, model=model)
    started = asyncio.run(start_run(agent, _a_context(), message="Steps B, C and D."))
    assert started.waiting_on is not None and started.waiting_on.kind == "batched_needs"

    run = asyncio.run(resume_run(agent, _a_context(), answer="SS26", run_id=started.run_id))

    (handed,) = [str(m.content) for m in run.state["messages"] if isinstance(m, ToolMessage) and m.name == "task"]
    assert "budget" in handed and '"b-1"' in handed and "They answered: SS26" in handed, handed
    assert '"blocked"' not in handed, handed


# --- calls in flight are counted (WP-1) -----------------------------------------------------------------------------


def _one_left() -> tuple[Any, Any, Any]:
    """A worker tier with one model call left of its share, a request of that run, and the run's tally."""
    from types import SimpleNamespace

    from rag_wright.harness.budget import SpendTheRunBudget

    spent = WhatTheRunSpent()
    spent.of("run-1").of("other").model_calls = 2
    request = SimpleNamespace(messages=[], state={}, tools=[],
                              runtime=SimpleNamespace(config={"configurable": {"thread_id": "run-1"}}))
    return SpendTheRunBudget(spent, RunBudget(model_calls=7, reserve=2), tier="w", depth=2), request, spent.of("run-1")


def test_CALLS_MADE_TOGETHER_CANNOT_ALL_TAKE_THE_LAST_ONE() -> None:
    """**Measured in the worker-patterns research**: with one call left, three parallel members each made one, since a
    call was counted only when its reply came back."""
    budget, request, run = _one_left()
    made: list = []

    async def model(_request: Any) -> AIMessage:
        made.append(1)
        await asyncio.sleep(0.01)
        return AIMessage(content="done")

    async def together() -> list:
        return await asyncio.gather(*(budget.awrap_model_call(request, model) for _ in range(3)))

    replies = asyncio.run(together())

    assert len(made) == 1 and run.of("w").model_calls == 1, (made, run)
    assert sum("budget" in reply.content for reply in replies) == 2


def test_A_CALL_THAT_FAILED_IS_GIVEN_BACK() -> None:
    """As before: a failed call costs the tier nothing, so its retry may be made."""
    budget, request, run = _one_left()

    async def fails(_request: Any) -> AIMessage:
        raise TimeoutError("the provider went quiet")

    with pytest.raises(TimeoutError):
        asyncio.run(budget.awrap_model_call(request, fails))
    assert run.of("w").model_calls == 0

    with pytest.raises(TimeoutError):
        budget.wrap_model_call(request, lambda _request: (_ for _ in ()).throw(TimeoutError()))
    assert run.of("w").model_calls == 0


def test_TWO_WORKERS_DISPATCHED_TOGETHER_STAY_WITHIN_THE_SHARE() -> None:
    from tests.harness.fabric import slow_from

    def named(name: str) -> Any:
        return lambda context, resources, ledger=None: worker_spec(
            name, "Finds fabric compositions.", "You match requirement sets.",
            PrecedentSurface().build(context, resources), FabricFindings, ledger=ledger, definition=_fabric())

    both = AIMessage(content="", tool_calls=[
        {"name": "task", "id": f"t{n}", "type": "tool_call",
         "args": {"description": f"Match requirement {n}.", "subagent_type": f"worker_{n}"}} for n in (1, 2)])
    report = _call("FabricFindings", {"status": "done", "swatches": ["poplin"]}, "r1")
    definition = dataclasses.replace(
        _fabric(), surface=PrecedentSurface(), workers=(named("worker_1"), named("worker_2")), routing=None,
        repeatable=frozenset(), question_argument={}, budget=RunBudget(model_calls=7, tool_calls=100, reserve=2))
    spent = WhatTheRunSpent()
    model = slow_from(None, 0.02, _delegate(), both, report, AIMessage(content="One matched."),
                      AIMessage(content="Poplin."))
    agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=definition, model=model, spent=spent)

    run = asyncio.run(start_run(agent, _a_context(), message=QUESTION))

    workers = [_spend(spent, run).of(name) for name in ("worker_1", "worker_2")]
    assert sum(w.model_calls for w in workers) == 1, workers
    assert sum(w.stopped_by_budget for w in workers) == 1, workers
    assert run.state["messages"][-1].content == "Poplin."
