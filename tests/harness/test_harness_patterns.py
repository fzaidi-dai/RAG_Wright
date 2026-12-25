"""WP-2: a worker declares how its attempts are arranged, and `Route` is the first way (worker-patterns plan).

A routed worker is one worker to everything above it: one name, one description, one report. Below, one of its members
runs, the same worker on a chosen model or a specialist with its own prompt and tools, as a full engine worker. Driven
through the real builders at both entries, with scripted models.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool

from rag_wright.harness import (AgentDoor, Chosen, Route, RunBudget, RunOutcome, WorkerReport, build_orchestrator,
                                thread_for, worker_spec)
from tests.harness.fabric import FabricFindings, _a_context, _fabric, _resources, _settings
from tests.harness.precedents import PrecedentSurface, _call, recording

DISPATCH = _call("task", {"description": "Match poplin.", "subagent_type": "matcher"}, "t1")
MODELS = {"small": "deepseek-flash", "large": "qwen3.8-27b-modal"}


def _reports(*swatches: str, ident: str = "r1") -> AIMessage:
    return _call("FabricFindings", {"status": "done", "swatches": list(swatches)}, ident)


def _matcher(pattern: Any, tools: list | None = None, **policy: Any) -> Any:
    def worker(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("matcher", "Matches compositions.", "You match.",
                           PrecedentSurface().build(context, resources) if tools is None else tools, FabricFindings,
                           ledger=ledger, definition=_fabric(), pattern=pattern, **policy)
    return worker


def _door(pattern: Any, *script: AIMessage, entry: str = "worker", tools: list | None = None, surface: Any = None,
          budget: RunBudget = RunBudget(), policy: dict | None = None) -> AgentDoor:
    definition = dataclasses.replace(_fabric(), surface=surface or PrecedentSurface(),
                                     workers=(_matcher(pattern, tools, **(policy or {})),), routing=None, repeatable=frozenset(),
                                     question_argument={}, budget=budget)
    return AgentDoor(definition=definition, settings=_settings(), resources_for=lambda _context: _resources(),
                     entry=entry, model=_metered(script), **({"worker": "matcher"} if entry == "worker" else {}))


def _ask(door: AgentDoor, message: str = "Match poplin.", run_id: str = "r") -> tuple[Any, Any]:
    """The run's result and its tally (held here: a finished run's is dropped by the door)."""
    door._agent(_a_context(), run_id)
    thread = thread_for(_a_context(), run_id)
    spent = door._carried[thread]["spent"].of(thread)
    return asyncio.run(door.ask(_a_context(), message, run_id=run_id)), spent


def _metered(script: tuple) -> Any:
    """The scripted model, its calls recorded as the engine's own models record theirs."""
    from rag_wright.models.usage import record_usage

    model, _offered = recording(*script)

    class Metered(type(model)):
        def _generate(self, *args: Any, **kwargs: Any) -> Any:
            reply = super()._generate(*args, **kwargs)
            record_usage("scripted", input_tokens=10, output_tokens=1, cost=0.001)
            return reply

    return Metered(messages=model.messages, disable_streaming=True)


def _always(member: str) -> Any:
    return lambda task: Chosen(member, "the test's choice")


# --- one member runs, at both entries -------------------------------------------------------------------------------


def test_A_ROUTED_WORKER_IS_ONE_WORKER_TO_THE_ORCHESTRATOR() -> None:
    door = _door(Route(MODELS, default="small", choose=_always("large")), DISPATCH, _call("case_dossier", {"case": "1"}, "c1"),
                 _reports("poplin"), AIMessage(content="Poplin matches."), entry="orchestrator")

    run, spent = _ask(door)

    (handed,) = [m.content for m in run.state["messages"] if isinstance(m, ToolMessage) and m.name == "task"]
    assert '"poplin"' in handed and run.state["messages"][-1].content == "Poplin matches."
    assert spent.tiers["matcher/large"].model_calls == 2 and spent.tiers["matcher/large"].tool_calls >= 1
    assert "matcher/small" not in spent.tiers and "matcher" not in spent.tiers, spent.tiers


def test_A_ROUTED_WORKER_CAN_BE_THE_WHOLE_AGENT() -> None:
    door = _door(Route(MODELS, default="small", choose=_always("large")), _call("case_dossier", {"case": "1"}, "c1"),
                 _reports("poplin"))

    run, spent = _ask(door)

    assert run.outcome is RunOutcome.COMPLETE and run.state["structured_response"].swatches == ["poplin"]
    assert list(spent.tiers) == ["matcher/large"]


def test_EVERY_DISPATCH_LEAVES_A_RECORD() -> None:
    asked: list = []

    async def choose(task: Any) -> str:
        asked.append(task)
        return "large"

    _run, spent = _ask(_door(Route(MODELS, default="small", choose=choose), _reports("poplin")))

    (record,) = spent.patterns
    (attempt,) = record.attempts
    assert (record.worker, record.pattern, record.members) == ("matcher", "route", ("small", "large"))
    assert (attempt.member, attempt.model_id, attempt.outcome) == ("large", MODELS["large"], "done"), attempt
    assert attempt.why and (attempt.model_calls, attempt.input_tokens, attempt.cost_usd) == (1, 10, 0.001), attempt
    (task,) = asked
    assert (task.worker, task.brief, task.members) == ("matcher", "Match poplin.", ("small", "large"))
    assert task.context == _a_context()


# --- how the member is chosen ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(("answer", "chosen"), [(("large", 0.9), "large"), (("large", 0.4), "small"), (None, "small")],
                         ids=["sure", "unsure", "unavailable"])
def test_WITH_NO_FUNCTION_THE_DECISION_MODEL_CHOOSES_AND_THE_DEFAULT_RUNS_WHEN_IT_CANNOT(
        answer: Any, chosen: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from rag_wright.harness.decider import Decider, Routed

    offered: list = []

    async def choose(self: Any, run: str, state: str, instructions: str, options: Any) -> Any:
        offered.append((state, dict(options)))
        return None if answer is None else Routed(*answer)

    monkeypatch.setattr(Decider, "choose", choose)
    when = {"small": "One lookup.", "large": "Several lookups compared."}
    _run, spent = _ask(_door(Route(MODELS, default="small", when=when, threshold=0.5), _reports("poplin")))

    assert offered == [("Match poplin.", when)]
    assert list(spent.tiers) == [f"matcher/{chosen}"], spent.patterns


@pytest.mark.parametrize("choose", [lambda task: 1 / 0, lambda task: "huge", lambda task: None],
                         ids=["raises", "names no member", "declines"])
def test_A_CHOICE_THAT_CANNOT_BE_USED_RUNS_THE_DEFAULT_AND_SAYS_WHY(choose: Any) -> None:
    run, spent = _ask(_door(Route(MODELS, default="small", choose=choose), _reports("poplin")))

    assert run.outcome is RunOutcome.COMPLETE and list(spent.tiers) == ["matcher/small"]
    assert "default" in spent.patterns[0].attempts[0].why, spent.patterns


def test_A_FOLLOW_UP_STAYS_WITH_THE_MEMBER_THAT_HOLDS_THE_CONVERSATION() -> None:
    members = iter(["large", "small"])
    door = _door(Route(MODELS, default="small", choose=lambda task: next(members)), _reports("poplin"),
                 _reports("twill", ident="r2"))

    _ask(door)
    run, spent = _ask(door, "And twill?")

    assert run.state["structured_response"].swatches == ["twill"]
    assert list(spent.tiers) == ["matcher/large"], spent.tiers


# --- each member is a full worker -----------------------------------------------------------------------------------


def test_EACH_MEMBER_RUNS_ON_ITS_OWN_MODEL(monkeypatch: pytest.MonkeyPatch) -> None:
    from rag_wright.harness import workers

    built: list[str] = []

    def model_of(settings: Any, model_id: str) -> Any:
        built.append(model_id)
        return recording(_reports(model_id), _reports(model_id))[0]

    monkeypatch.setattr(workers, "agent_chat_model", model_of)
    door = _door(Route(MODELS, default="small", choose=_always("large")))
    door.model = None

    run, _spent = _ask(door)

    assert set(MODELS.values()) <= set(built)
    assert run.state["structured_response"].swatches == [MODELS["large"]], "the chosen member's model answered"


def test_A_MEMBER_MAY_BE_A_SPECIALIST_WITH_ITS_OWN_PROMPT_AND_TOOLS() -> None:
    dossiers, precedents = PrecedentSurface().build(None, None)
    specialist = worker_spec("precedent_reader", "Finds precedents.", "You find precedents.", [precedents],
                             FabricFindings, definition=_fabric())
    pattern = Route({"reader": MODELS["small"], "finder": specialist}, default="reader", choose=_always("finder"))
    door = _door(pattern, DISPATCH, _call("find_precedents", {"case": "1"}, "c1"), _reports("poplin"),
                 AIMessage(content="Found."), entry="orchestrator", tools=[dossiers])

    run, spent = _ask(door)  # the surface's `find_precedents` is held by the specialist alone, and is not refused

    assert spent.tiers["matcher/finder"].tool_calls >= 1 and run.outcome is RunOutcome.COMPLETE
    spec = _matcher(pattern, [dossiers])(_a_context(), _resources())
    assert "case_dossier" in spec["description"] and "find_precedents" in spec["description"]
    decided = door._carried  # dropped with the finished run; what it recorded is under the worker's own name
    assert decided == {} or all("precedent_reader" not in str(v) for v in decided.values())


# --- pausing, resuming, streaming -----------------------------------------------------------------------------------


@tool
def ask_the_mill(mill: str) -> str:
    """Ask a person at the mill."""
    from langgraph.types import interrupt

    return f"{mill} says {interrupt({'question': f'Does {mill} have poplin?', 'kind': 'mill'})}"


class NoOperations:
    exposed_names: set[str] = set()

    def build(self, context: Any, resources: Any, *, only: Any = None) -> list:
        return []


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_A_TOOLS_QUESTION_PAUSES_AND_RESUMES_INSIDE_THE_MEMBER(entry: str) -> None:
    chosen: list = []

    def choose(task: Any) -> str:
        chosen.append(task.brief)
        return "large"

    around = ([DISPATCH], [AIMessage(content="Asked.")]) if entry == "orchestrator" else ([], [])
    door = _door(Route(MODELS, default="small", choose=choose), *around[0], _call("ask_the_mill", {"mill": "Brightloom"}, "a1"),
                 _reports("poplin"), *around[1], entry=entry, tools=[ask_the_mill], surface=NoOperations())

    paused, spent = _ask(door)
    assert paused.waiting_on is not None and "Brightloom" in paused.waiting_on.question
    assert spent.patterns[0].attempts[0].outcome == "waiting", spent.patterns
    done = asyncio.run(door.answer(_a_context(), "r", "yes"))

    assert done.outcome is RunOutcome.COMPLETE and len(chosen) == 1, "the choice is made once"
    (record,) = spent.patterns
    assert (record.attempts[0].outcome, record.attempts[0].model_calls) == ("done", 2), record
    assert spent.tiers["matcher/large"].model_calls == 2


def _told(door: AgentDoor, message: str = "Match.", run_id: str = "r") -> list:
    seen: list = []
    asyncio.run(door.ask(_a_context(), message, run_id=run_id, on_event=seen.append))
    return seen


ABOUT_MEMBERS = {"member", "dispatch"}


def test_A_CLIENT_SEES_THE_SAME_EVENTS_AS_FROM_A_PLAIN_WORKER_BESIDES_THOSE_ABOUT_ITS_MEMBERS() -> None:
    def events(pattern: Any) -> list:
        door = _door(pattern, _call("case_dossier", {"case": "1"}, "c1"), _reports("poplin"))
        return [(e.name, e.data) for e in _told(door) if e.name not in ABOUT_MEMBERS]

    plain = events(None)
    assert plain and events(Route(MODELS, default="small", choose=_always("large"))) == plain


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_A_CLIENT_IS_TOLD_WHICH_MEMBER_IS_WORKING_AND_CAN_PLACE_ITS_EVENTS(entry: str) -> None:
    """WP-3. The `member` event carries the namespace the member's own events come under."""
    around = ([DISPATCH], [AIMessage(content="Matched.")]) if entry == "orchestrator" else ([], [])
    events = _told(_door(Route(MODELS, default="small", choose=_always("large")), *around[0],
                         _call("case_dossier", {"case": "1"}, "c1"), _reports("poplin"), *around[1], entry=entry))

    (member,) = [e for e in events if e.name == "member"]
    assert member.data == {"worker": "matcher", "member": "large", "model_id": MODELS["large"],
                           "why": "the test's choice", "attempt": 1}
    (dossier,) = [e for e in events if e.name == "tool" and e.data["tool"] == "case_dossier"]
    assert member.namespace and dossier.namespace == member.namespace
    assert events.index(member) < events.index(dossier)


def test_A_DISPATCHS_RECORD_IS_TOLD_WHEN_ITS_ATTEMPT_ENDS() -> None:
    """WP-3. The door drops a finished run's tally, so the record leaves as an event: plain data, nothing of the scope."""
    events = _told(_door(Route(MODELS, default="small", choose=_always("large")), _reports("poplin")))

    (told,) = [json.loads(json.dumps(e.data)) for e in events if e.name == "dispatch"]
    (attempt,) = told.pop("attempts")
    assert told == {"worker": "matcher", "pattern": "route", "members": ["small", "large"], "refused": "", "settled": "",
                    "agreed": [], "within": ""}
    assert (attempt["member"], attempt["outcome"], attempt["model_calls"], attempt["cost_usd"]) == ("large", "done", 1, 0.001)


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_A_PAUSED_DISPATCH_IS_TOLD_AS_WAITING_AND_AGAIN_WHEN_IT_IS_DONE(entry: str) -> None:
    around = ([DISPATCH], [AIMessage(content="Asked.")]) if entry == "orchestrator" else ([], [])
    door = _door(Route(MODELS, default="small", choose=_always("large")), *around[0],
                 _call("ask_the_mill", {"mill": "Brightloom"}, "a1"), _reports("poplin"), *around[1], entry=entry,
                 tools=[ask_the_mill], surface=NoOperations())
    before = _told(door)
    after: list = []
    asyncio.run(door.answer(_a_context(), "r", "yes", on_event=after.append))

    def ended(events: list) -> list:
        return [(e.namespace, e.data["attempts"][0]["outcome"], e.data["attempts"][0]["model_calls"])
                for e in events if e.name == "dispatch"]

    assert [e.name for e in before if e.name == "waiting"] == ["waiting"]
    ((where, *paused),), ((there, *done),) = ended(before), ended(after)
    assert (paused, done) == (["waiting", 1], ["done", 2]) and where == there, "one dispatch, told twice"
    assert [e.namespace for e in before if e.name == "member"] == [e.namespace for e in after if e.name == "member"]


def test_A_DISPATCH_THAT_FAILS_IS_TOLD_TOO(monkeypatch: pytest.MonkeyPatch) -> None:
    door = _door(Route(MODELS, default="small", choose=_always("large")), surface=NoOperations(), tools=[])
    seen: list = []
    with pytest.raises(Exception):  # noqa: B017 - the script is empty: the member's first model call fails
        asyncio.run(door.ask(_a_context(), "Match.", run_id="r", on_event=seen.append))

    assert [e.data["attempts"][0]["outcome"] for e in seen if e.name == "dispatch"] == ["failed"]


# --- what is refused ------------------------------------------------------------------------------------------------


def test_A_PATTERN_THAT_CANNOT_WORK_IS_REFUSED_WHEN_IT_IS_WRITTEN() -> None:
    with pytest.raises(ValueError, match="default"):
        Route(MODELS, default="medium", choose=_always("large"))
    with pytest.raises(ValueError, match="two"):
        Route({"small": "deepseek-flash"}, default="small", choose=_always("small"))
    with pytest.raises(ValueError, match="when"):
        Route(MODELS, default="small")  # nothing says what each model is for, so nothing can choose
    other = worker_spec("other", "d", "p", [], WorkerReport, definition=_fabric())
    with pytest.raises(ValueError, match="report"):
        _matcher(Route({"small": "deepseek-flash", "other": other}, default="small", choose=_always("small")))(None, None)
    nested = _matcher(Route(MODELS, default="small", choose=_always("small")))(None, None)
    with pytest.raises(ValueError, match="pattern"):
        Route({"small": "deepseek-flash", "nested": nested}, default="small", choose=_always("small"))


def test_BUILDING_ONE_AGENT_FROM_A_WORKER_WITH_A_PATTERN_IS_REFUSED() -> None:
    """The library would ignore the pattern, and one unrouted agent would look like the worker."""
    from rag_wright.harness import build_worker

    spec = _matcher(Route(MODELS, default="small", choose=_always("small")))(_a_context(), _resources())
    with pytest.raises(ValueError, match="pattern"):
        build_worker(spec, _settings(), model=recording()[0])


def test_A_WORKER_WITH_NO_PATTERN_IS_HANDED_TO_THE_LIBRARY_AS_BEFORE() -> None:
    spec = _matcher(None)(_a_context(), _resources())
    assert "pattern" not in spec
    model, _ = recording(AIMessage(content="x"))
    build_orchestrator(_a_context(), _resources(), _settings(), model=model,
                       definition=dataclasses.replace(_fabric(), surface=PrecedentSurface(), workers=(_matcher(None),)))


def test_A_PERSONS_ANSWER_GOES_TO_THE_MEMBER_THAT_ASKED_AND_NOT_THROUGH_THE_ROUTE_AGAIN() -> None:
    """The answer arrives as a new dispatch with another brief, which the route could give to a member that never asked."""
    def again(what: str, ident: str) -> AIMessage:
        return _call("task", {"description": what, "subagent_type": "matcher"}, ident)

    asks = _call("FabricFindings", {"status": "blocked", "need": "Which season?", "swatches": []}, "b1")
    door = _door(Route(MODELS, default="small", choose=lambda task: "large" if "summer" not in task.brief else "small"),
                 DISPATCH, asks, again("Match poplin, for summer.", "t2"), _reports("poplin"),
                 again("Match twill, for summer.", "t3"), _reports("twill", ident="r3"), AIMessage(content="Matched."),
                 entry="orchestrator")
    paused, spent = _ask(door)
    assert paused.waiting_on.question == "Which season?"
    asyncio.run(door.answer(_a_context(), "r", "Summer"))

    assert [(p.attempts[0].member, p.attempts[0].why) for p in spent.patterns][1:] == [
        ("large", "it asked the person"), ("small", "chosen by the product's function")]
