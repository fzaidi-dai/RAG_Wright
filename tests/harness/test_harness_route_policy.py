"""MR-6: `RoutePolicy`, a route's choice declared by kind of task and checked in code (model-routing plan)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from rag_wright.api import ModelProfile, register_model_profile
from rag_wright.harness import Cascade, Refused, Route, RoutePolicy, RunOutcome, TaskKind
from tests.harness.fabric import _a_context
from tests.harness.test_harness_cascade import _around, _blocked
from tests.harness.test_harness_patterns import DISPATCH, _ask, _call, _door, _reports, _told

TEXT, SEES = frozenset({"text"}), frozenset({"text", "image"})
MEMBERS = {"plain": "t-plain", "reader": "t-reader", "eyes": "t-eyes"}


@pytest.fixture(autouse=True)
def profiles(monkeypatch: pytest.MonkeyPatch) -> None:
    from rag_wright.models import profiles as registered

    monkeypatch.setattr(registered, "PROFILES", dict(registered.PROFILES))
    for name, kinds, context in (("t-plain", TEXT, 8_000), ("t-reader", TEXT, 1_000_000), ("t-eyes", SEES, 200_000),
                                 ("t-strong", SEES, 1_000_000), ("t-strong-blind", TEXT, 1_000_000), ("t-unknown", None, None)):
        register_model_profile(ModelProfile(model_id=name, backend="openrouter", input_kinds=kinds, context_tokens=context))


KINDS = {"lookup": TaskKind(when="One lookup.", prefer=("plain",)),
         "long": TaskKind(when="Long documents.", prefer=("plain", "reader"), context_tokens=500_000),
         "photo": TaskKind(when="A photo.", prefer=("reader", "eyes"), input_kinds=frozenset({"image"}))}


def _policy(kind: Any, **kw: Any) -> RoutePolicy:
    return RoutePolicy(**{"kinds": KINDS, "kind_of": kind if callable(kind) else lambda task: kind, **kw})


def _route(kind: Any, members: dict = MEMBERS, default: str = "plain", **kw: Any) -> Route:
    return Route(members, default=default, choose=_policy(kind, **kw))


def _tried(pattern: Any, *script: Any, message: Any = "Match poplin.") -> tuple[Any, Any]:
    run, spent = _ask(_door(pattern, *(script or (_reports("poplin"),))), message)
    (record,) = spent.patterns
    return run, record


# --- the choice ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("kind", "member", "says"), [
    ("lookup", "plain", "lookup"),
    ("long", "reader", "500000"),
    ("photo", "eyes", "image"),
    (None, "plain", "no kind"),
    ("unheard of", "plain", "unheard of"),
], ids=["preferred", "too small a context", "cannot see", "no kind", "not a kind"])
def test_A_TASK_RUNS_ON_THE_FIRST_MEMBER_ITS_KIND_PREFERS_THAT_CAN_DO_IT(kind: Any, member: str, says: str) -> None:
    run, record = _tried(_route(kind))
    (tried,) = record.attempts
    assert tried.member == member and says in tried.why, tried
    assert run.outcome is RunOutcome.COMPLETE


def test_A_KIND_THAT_CANNOT_BE_TOLD_RUNS_THE_DEFAULT() -> None:
    def broken(task: Any) -> str:
        raise KeyError("x")

    _run, record = _tried(_route(broken))
    assert record.attempts[0].member == "plain" and "KeyError" in record.attempts[0].why


@pytest.mark.parametrize(("answer", "member"), [(("photo", 0.9), "eyes"), (("photo", 0.3), "plain"), (None, "plain")],
                         ids=["sure", "unsure", "unavailable"])
def test_WITH_NO_FUNCTION_THE_DECISION_MODEL_TELLS_THE_KIND(answer: Any, member: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from rag_wright.harness.decider import Decider, Routed

    asked: list = []

    async def choose(self: Any, run: str, state: str, instructions: str, options: Any) -> Any:
        asked.append(dict(options))
        return None if answer is None else Routed(*answer)

    monkeypatch.setattr(Decider, "choose", choose)
    _run, record = _tried(_route(None, kind_of=None))
    assert record.attempts[0].member == member and asked == [{name: kind.when for name, kind in KINDS.items()}]


def test_WHAT_THE_TASK_ITSELF_CARRIES_IS_CHECKED_WHATEVER_ITS_KIND_SAYS() -> None:
    photo = [HumanMessage([{"type": "text", "text": "What is this?"}, {"type": "image", "url": "http://x/a.png"}])]
    from rag_wright.harness.policy import carried_by

    assert carried_by(photo).input_kinds == {"text", "image"}
    assert carried_by([HumanMessage("word " * 40_000)]).context_tokens > 40_000
    _run, record = _tried(_route("lookup"), message="word " * 40_000)
    assert record.attempts[0].member == "reader", "the preferred member's 8,000 tokens cannot hold it"


def test_WHAT_A_PROFILE_DOES_NOT_SAY_IS_NOT_READ_AS_ABLE() -> None:
    _run, record = _tried(_route("photo", {"plain": "t-unknown", "reader": "t-unknown", "eyes": "t-eyes"}))
    assert record.attempts[0].member == "eyes"


# --- quality ------------------------------------------------------------------------------------------------------


def test_A_MEMBER_BELOW_THE_FLOOR_OR_NOT_MEASURED_IS_NOT_CHOSEN() -> None:
    kinds = {"lookup": TaskKind(prefer=("plain", "reader", "eyes"), quality={"plain": 0.5, "eyes": 0.9})}
    _run, record = _tried(_route("lookup", kinds=kinds, floor=0.8))
    assert record.attempts[0].member == "eyes" and "0.50" in record.attempts[0].why and "not measured" in record.attempts[0].why


def test_THE_FLOOR_SAYS_NOTHING_OF_A_TASK_WITH_NO_KIND() -> None:
    kinds = {"lookup": TaskKind(prefer=("eyes",), quality={"eyes": 0.9})}
    _run, record = _tried(_route(None, kinds=kinds, floor=0.8))
    assert record.attempts[0].member == "plain", "quality is measured by kind: without one there is nothing to compare"


# --- none qualifies -----------------------------------------------------------------------------------------------

BLIND = {"plain": "t-plain", "reader": "t-reader"}
SIGHT = {"photo": TaskKind(prefer=("reader",), input_kinds=frozenset({"image"}))}


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_WHEN_NONE_QUALIFIES_THE_TASK_IS_REFUSED_AND_NO_MEMBER_RUNS(entry: str) -> None:
    before, after = _around(entry, last="It could not be done.")
    run, spent = _ask(_door(_route("photo", BLIND, kinds=SIGHT), *before, *after, entry=entry))

    (record,) = spent.patterns
    assert not record.attempts and "image" in record.refused and not any(t.startswith("matcher") for t in spent.tiers)
    if entry == "worker":
        assert run.outcome is RunOutcome.NOTHING_CAME_BACK and "image" in run.state["messages"][-1].content
        assert run.state.get("structured_response") is None
    else:
        (told,) = [m.content for m in run.state["messages"] if isinstance(m, ToolMessage) and m.name == "task"]
        assert "image" in told and "again" in told


def test_A_PRODUCT_MAY_RUN_THE_DEFAULT_INSTEAD() -> None:
    _run, record = _tried(_route("photo", BLIND, kinds=SIGHT, when_none_fits="default"))
    assert record.attempts[0].member == "plain" and "none qualifies" in record.attempts[0].why and not record.refused


def test_A_PRODUCTS_OWN_FUNCTION_MAY_REFUSE_TOO() -> None:
    _run, record = _tried(Route(BLIND, default="plain", choose=lambda task: Refused("not today")), AIMessage(content="-"))
    assert record.refused == "not today" and not record.attempts


def test_A_CLIENT_IS_TOLD_OF_A_REFUSAL() -> None:
    events = _told(_door(_route("photo", BLIND, kinds=SIGHT), _reports("poplin")))
    (told,) = [json.loads(json.dumps(e.data)) for e in events if e.name == "dispatch"]
    assert "image" in told["refused"] and not [e for e in events if e.name == "member"]


# --- in a cascade -------------------------------------------------------------------------------------------------


def _cascade(kind: str, strong: str, **kw: Any) -> Cascade:
    return Cascade({"cheap": _route(kind, BLIND, kinds={**KINDS, **SIGHT, "long": KINDS["long"]}, **kw), "strong": strong})


def test_WHEN_NO_CHEAP_MEMBER_CAN_DO_IT_THE_STRONGER_ONE_STARTS() -> None:
    _run, record = _tried(_cascade("photo", "t-strong"))
    (tried,) = record.attempts
    assert tried.member == "strong" and "image" in tried.why


def test_A_TASK_THE_STRONGER_ONE_CANNOT_DO_EITHER_IS_REFUSED() -> None:
    _run, record = _tried(_cascade("photo", "t-strong-blind"))
    assert not record.attempts and "strong" in record.refused


def test_A_TASK_DOES_NOT_MOVE_UP_TO_A_MEMBER_THAT_CANNOT_DO_IT() -> None:
    kinds = {"photo": TaskKind(prefer=("eyes",), input_kinds=frozenset({"image"}))}
    pattern = Cascade({"cheap": _route("photo", kinds=kinds), "strong": "t-strong-blind"})
    run, record = _tried(pattern, _blocked())
    (tried,) = record.attempts
    assert tried.member == "eyes" and "image" in tried.not_accepted and run.state["structured_response"].need


# --- a later turn -------------------------------------------------------------------------------------------------


def test_A_CONVERSATION_LEAVES_A_MEMBER_THAT_CANNOT_READ_ITS_NEXT_MESSAGE() -> None:
    door = _door(_route("lookup"), _reports("poplin"), _reports("twill", ident="r2"), _reports("voile", ident="r3"))
    _ask(door)
    _run, kept = _ask(door, "And twill?")
    assert [(a.member, a.why) for a in kept.patterns[0].attempts] == [("plain", "it holds this conversation")]
    _run, spent = _ask(door, "word " * 40_000)
    (tried,) = spent.patterns[0].attempts
    assert tried.member == "reader" and "plain is not known to hold" in tried.why


def test_A_REFUSED_TURN_DOES_NOT_READ_AS_THE_LAST_TURNS_ANSWER() -> None:
    door = _door(Route({"plain": "t-plain", "other": "t-plain"}, default="plain",
                       choose=_policy("lookup", kinds={"lookup": TaskKind(prefer=("plain",))})), _reports("poplin"))
    _ask(door)
    run, spent = _ask(door, "word " * 40_000)
    assert spent.patterns[0].refused and run.outcome is not RunOutcome.COMPLETE and not run.state.get("structured_response")


def test_A_TASK_ANSWERED_BY_A_PERSON_IS_STILL_CHECKED_BEFORE_IT_MOVES_UP() -> None:
    kinds = {"photo": TaskKind(prefer=("eyes",), input_kinds=frozenset({"image"}))}
    pattern = Cascade({"cheap": _route("photo", kinds=kinds), "strong": "t-strong-blind"}, blocked_moves_up=False)
    door = _door(pattern, DISPATCH, _blocked(), _call("task", {"description": "For summer.", "subagent_type": "matcher"}, "t2"),
                 RuntimeError("down"), AIMessage(content="It failed."), entry="orchestrator")
    _paused, spent = _ask(door)
    with pytest.raises(RuntimeError, match="down"):
        asyncio.run(door.answer(_a_context(), "r", "Summer"))
    (tried,) = spent.patterns[1].attempts
    assert tried.member == "eyes" and "does not move up" in tried.not_accepted and "image" in tried.not_accepted


# --- what follows the chosen model, and what is refused when written ----------------------------------------------


def test_THE_CHOICES_MADE_WHEN_A_MEMBER_IS_BUILT_FOLLOW_ITS_OWN_MODEL(monkeypatch: pytest.MonkeyPatch) -> None:
    """A member is compiled on its own profile, so one whose model may not act by code is not given the interpreter."""
    from rag_wright.harness import CodeActing, build_worker, worker_spec
    from rag_wright.harness.patterns import members_of
    from tests.harness.fabric import FabricFindings, _settings

    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test")
    register_model_profile(ModelProfile(model_id="t-coder", backend="openrouter", code_modes=frozenset({"react", "ptc"})))
    spec = worker_spec("matcher", "d", "p", [], FabricFindings, code=CodeActing(mode="ptc"),
                       pattern=Route({"coder": "t-coder", "plain": "t-plain"}, default="plain", choose=lambda task: None))
    tools = {name: set(build_worker(member, _settings()).nodes["tools"].bound.tools_by_name)
             for name, member in members_of(spec).items()}
    assert "eval" in tools["coder"] and "eval" not in tools["plain"]


@pytest.mark.parametrize(("build", "says"), [
    (lambda: _route("lookup", BLIND), "eyes"),
    (lambda: RoutePolicy(kinds={}), "kind"),
    (lambda: RoutePolicy(kinds={"a": TaskKind(), "b": TaskKind(when="B.")}), "when"),
    (lambda: _policy("lookup", floor=1.5), "floor"),
    (lambda: _policy("lookup", when_none_fits="guess"), "when_none_fits"),
], ids=["prefers no member", "no kinds", "nothing to tell kinds by", "floor", "when none fits"])
def test_A_POLICY_THAT_CANNOT_WORK_IS_REFUSED_WHEN_IT_IS_WRITTEN(build: Any, says: str) -> None:
    with pytest.raises(ValueError, match=says):
        build()
