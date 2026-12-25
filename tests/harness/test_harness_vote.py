"""WP-7: `Vote`, several independent attempts at one task and the answer most of them give; and a worker's temperature.

Driven through the real builders at both entries. Attempts run together, so each scripted model answers by which attempt
is asking (`_Voters`), never by whose call arrives first.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from rag_wright.harness import Judge, Judgement, Finding, Route, RunBudget, RunOutcome, Same, Vote, thread_for
from rag_wright.harness.opened import this_attempt
from tests.harness.fabric import _a_context, _resources, _settings
from tests.harness.precedents import _call
from tests.harness.test_harness_patterns import (DISPATCH, MODELS, NoOperations, _ask, _door, _reports, _told, ask_the_mill)

SAME = Same(exact={"swatches": sorted})
THREE = {"a": "deepseek-flash", "b": "qwen4-35b", "c": "qwen/qwen3.7-plus"}


def _blocked(need: str = "Which season?") -> AIMessage:
    return _call("FabricFindings", {"status": "blocked", "need": need, "swatches": []}, "b1")


def _vote_door(pattern: Vote, scripts: dict[int, list], entry: str = "worker", above: tuple = (), **more: Any) -> Any:
    """A door whose attempts each follow a script of their own, by number; `above` is the orchestrator's."""
    from rag_wright.models.usage import record_usage

    door = _door(pattern, *above, entry=entry, **more)
    kind, left = type(door.model), {number: list(script) for number, script in scripts.items()}
    plain, asked = kind._generate, []

    class Voters(kind):
        def _generate(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
            number = int(this_attempt().removeprefix("#") or 0)
            if not number:
                return plain(self, messages, *args, **kwargs)
            asked.append((number, list(messages)))
            said = left[number].pop(0)
            if isinstance(said, Exception):
                raise said
            record_usage("scripted", input_tokens=10, output_tokens=1, cost=0.001)
            return ChatResult(generations=[ChatGeneration(message=said.model_copy(update={"id": f"{number}-{len(left[number])}"}))])

    door.model = Voters(messages=door.model.messages, disable_streaming=True)
    door.asked, door.left = asked, left
    return door


def _attempts(spent: Any) -> list[tuple]:
    return [(a.number, a.member, a.outcome) for a in spent.patterns[0].attempts]


# --- counting -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_TWO_THAT_AGREE_SETTLE_A_VOTE_OF_THREE_AND_THE_THIRD_NEVER_STARTS(entry: str) -> None:
    above = (DISPATCH, AIMessage(content="Matched.")) if entry == "orchestrator" else ()
    door = _vote_door(Vote(THREE, same=SAME), {1: [_reports("poplin", "twill")], 2: [_reports("twill", "poplin")]},
                      entry, above)
    run, spent = _ask(door)

    (record,) = spent.patterns
    assert run.outcome is RunOutcome.COMPLETE and (record.pattern, record.agreed) == ("vote", (1, 2))
    assert _attempts(spent) == [(1, "a", "done"), (2, "b", "done")] and "2 of 3" in record.settled
    if entry == "worker":
        assert run.state["structured_response"].swatches == ["poplin", "twill"], "the first of them, as it was written"
    else:
        (handed,) = [m.content for m in run.state["messages"] if isinstance(m, ToolMessage) and m.name == "task"]
        assert json.loads(handed)["swatches"] == ["poplin", "twill"]


def test_TWO_THAT_DIFFER_BRING_IN_THE_THIRD_WHICH_SETTLES_IT() -> None:
    door = _vote_door(Vote(THREE, same=SAME), {1: [_reports("wool")], 2: [_reports("poplin")], 3: [_reports("poplin")]})
    run, spent = _ask(door)

    assert run.state["structured_response"].swatches == ["poplin"] and spent.patterns[0].agreed == (2, 3)
    assert run.outcome is RunOutcome.COMPLETE and len(spent.patterns[0].attempts) == 3


def test_ONE_AGENT_MAY_VOTE_WITH_ITSELF() -> None:
    door = _vote_door(Vote({"a": THREE["a"]}, same=SAME, times=5, temperature=0.7),
                      {n: [_reports("wool" if n in (1, 4) else "poplin")] for n in range(1, 6)})
    run, spent = _ask(door)

    assert spent.patterns[0].agreed == (2, 3, 5) and spent.tiers["matcher/a"].model_calls == 5
    assert run.state["structured_response"].swatches == ["poplin"]


def test_NO_MAJORITY_READS_PARTIAL_WITH_THE_ANSWERS_THAT_COMPETED() -> None:
    door = _vote_door(Vote(THREE, same=SAME), {1: [_call("case_dossier", {"case": "1"}, "c1"), _reports("wool")],
                                               2: [_reports("poplin")], 3: [_reports("silk")]})
    run, spent = _ask(door)

    assert run.outcome is RunOutcome.PARTIAL and run.state["structured_response"] is None
    said = run.state["messages"][-1].content
    assert all(swatch in said for swatch in ("wool", "poplin", "silk")) and "not to be relied on" in said
    assert spent.patterns[0].agreed == () and "no majority" in spent.patterns[0].settled
    assert "wool" not in spent.patterns[0].settled, "`settled` is told to Langfuse, so it holds none of a report"


def test_A_HOPELESS_VOTE_STOPS() -> None:
    """Of six, four must agree. The first four give no two alike, so the last two could not make it."""
    down = RuntimeError("down")
    door = _vote_door(Vote(THREE, same=SAME, times=2),  # six: four must agree
                      {1: [_reports("wool")], 2: [_reports("silk")], 3: [_reports("linen")], 4: [down]})
    run, spent = _ask(door)
    assert len(spent.patterns[0].attempts) == 4 and run.state["structured_response"] is None


def test_A_FAILED_ATTEMPT_DOES_NOT_FAIL_THE_REST_NOR_LOWER_THE_MAJORITY() -> None:
    door = _vote_door(Vote(THREE, same=SAME), {1: [RuntimeError("down")], 2: [_reports("poplin")], 3: [_reports("poplin")]})
    run, spent = _ask(door)
    assert run.state["structured_response"].swatches == ["poplin"]
    assert [a.outcome for a in spent.patterns[0].attempts] == ["failed", "done", "done"]

    alone = _vote_door(Vote(THREE, same=SAME), {1: [_reports("wool")], 2: [RuntimeError("down")], 3: [RuntimeError("down")]})
    run, _spent = _ask(alone)
    assert run.state["structured_response"] is None, "one answer of three is no majority, however the others ended"


def test_WHEN_EVERY_ATTEMPT_FAILS_THE_WORKER_FAILS_AS_A_PLAIN_ONE_DOES() -> None:
    door = _vote_door(Vote(MODELS, same=SAME), {1: [RuntimeError("down")], 2: [RuntimeError("down")]})
    with pytest.raises(RuntimeError, match="down"):
        _ask(door)


def test_A_COMPARISON_THAT_RAISES_IS_A_DIFFERENCE() -> None:
    def broken(_swatches: Any) -> Any:
        raise KeyError("no such field")

    door = _vote_door(Vote(MODELS, same=Same(exact={"swatches": broken})), {1: [_reports("a")], 2: [_reports("a")]})
    run, _spent = _ask(door)
    assert run.state["structured_response"] is None


def test_A_CHAIN_OF_LIKENESSES_IS_NOT_A_MAJORITY(monkeypatch: pytest.MonkeyPatch) -> None:
    """1 is like 2 and 2 is like 3, but 1 is not like 3: two agree, not three."""
    async def same(self: Any, first: Any, second: Any, **_about: Any) -> bool:
        return abs(len(first.swatches) - len(second.swatches)) <= 1

    monkeypatch.setattr(Same, "same", same)
    door = _vote_door(Vote({"a": THREE["a"]}, same=SAME, times=4, temperature=0.5),
                      {1: [_reports("x")], 2: [_reports(*"xx")], 3: [_reports(*"xxx")], 4: [_reports(*"xxxxxx")]})
    run, spent = _ask(door)
    assert run.state["structured_response"] is None and spent.patterns[0].agreed == ()


# --- each attempt by itself -----------------------------------------------------------------------------------------


def test_NO_ATTEMPT_SEES_ANOTHERS_CALLS_OR_IS_SERVED_ITS_ANSWERS() -> None:
    """The third starts when the others have ended, and asks what they asked."""
    look = _call("case_dossier", {"case": "1"}, "c1")
    door = _vote_door(Vote(THREE, same=SAME), {1: [look, _reports("wool")], 2: [look, _reports("poplin")],
                                               3: [look, _reports("poplin")]}, policy={"repeatable": frozenset({"case_dossier"})})
    _run, spent = _ask(door)

    first, last = [messages for number, messages in door.asked if number == 3]
    assert [m.type for m in first if m.type != "system"] == ["human"], "it is given the task and nothing of the others"
    (result,) = [m for m in last if isinstance(m, ToolMessage)]
    assert "420" in result.content and "already" not in result.content, result
    assert spent.patterns[0].agreed == (2, 3)


def test_A_PROGRAMS_CALLS_ARE_ITS_OWN_ATTEMPTS_TOO(monkeypatch: pytest.MonkeyPatch) -> None:
    """The interpreter runs a program in a thread of its own."""
    from rag_wright.harness import CodeActing, code
    from rag_wright.harness.seen import RunRecord

    kept, plain = [], RunRecord.remember

    def remember(self: Any, tool: str, *args: Any, **kwargs: Any) -> Any:
        kept.append((tool, this_attempt()))
        return plain(self, tool, *args, **kwargs)

    monkeypatch.setattr(RunRecord, "remember", remember)
    monkeypatch.setattr(code, "code_profile", lambda *_a, **_k: None)
    program = _call("eval", {"code": "await tools.caseDossier({case: '1'})"}, "e1")
    door = _vote_door(Vote(MODELS, same=SAME), {n: [program, _reports("poplin")] for n in (1, 2)},
                      policy={"code": CodeActing(mode="ptc")})
    _ask(door)
    assert sorted(attempt for tool, attempt in kept if tool == "case_dossier") == ["#1", "#2"]


def test_THE_ATTEMPTS_OF_A_ROUND_RUN_TOGETHER() -> None:
    import threading

    both = threading.Barrier(2, timeout=10)  # broken, and the attempts failed, if one waits for the other to end

    class Meets(list):
        def pop(self, at: int = -1) -> Any:
            both.wait()
            return super().pop(at)

    door = _vote_door(Vote(MODELS, same=SAME), {1: [], 2: []})
    door.left.update({n: Meets([_reports("poplin")]) for n in (1, 2)})
    _run, spent = _ask(door)
    assert spent.patterns[0].agreed == (1, 2)


def test_A_SANDBOXS_KEPT_FILES_ARE_THE_ATTEMPTS_OWN() -> None:
    from rag_wright.harness.opened import as_attempt
    from rag_wright.harness.sandbox import SandboxedPython

    python = SandboxedPython(None, worker="matcher")

    async def keep_and_find() -> list:
        for number in (1, 2):
            with as_attempt(number):
                await python._keep("r", None, f"snapshot {number}")
        with as_attempt(1):
            first = await python._kept("r", None)
        return [first, await python._kept("r", None)]

    assert asyncio.run(keep_and_find()) == ["snapshot 1", None]


def test_THE_DECISION_RECORD_HOLDS_ONE_DISPATCH_AND_THE_ANSWER_RETURNED() -> None:
    door = _vote_door(Vote(THREE, same=SAME), {1: [_reports("poplin")], 2: [_blocked()], 3: [_reports("poplin")]},
                      "orchestrator", (DISPATCH, AIMessage(content="Matched.")))
    door._agent(_a_context(), "r")
    thread = thread_for(_a_context(), "r")
    ledger = door._carried[thread]["ledger"].of(thread)
    asyncio.run(door.ask(_a_context(), "Match poplin.", run_id="r"))

    assert [d for d in ledger.dispatched() if d == "matcher"] == ["matcher"] and not ledger.by_point("D3")
    assert [d.chose for d in ledger.by_point("D7")] == ["done"] and not ledger.by_point("D4")


# --- a person, and a judge ------------------------------------------------------------------------------------------


def test_A_BLOCKED_ATTEMPT_ASKS_THE_PERSON_ONLY_WHEN_THERE_IS_NO_MAJORITY_WITHOUT_IT() -> None:
    settled = _vote_door(Vote(THREE, same=SAME), {1: [_blocked()], 2: [_reports("poplin")], 3: [_reports("poplin")]})
    run, _spent = _ask(settled)
    assert run.state["structured_response"].status == "done"

    open_ = _vote_door(Vote(THREE, same=SAME), {1: [_blocked("Which season?")], 2: [_blocked("Which mill?")],
                                                3: [_reports("poplin")]})
    run, spent = _ask(open_)
    assert run.state["structured_response"].need == "Which season?" and spent.patterns[0].agreed == ()


def _judge(monkeypatch: pytest.MonkeyPatch, good: set[str]) -> tuple[Judge, list]:
    judged: list = []

    async def judge(self: Any, answer: Any, **_run: Any) -> Judgement:
        judged.append(answer)
        return Judgement((Finding("right", answer.report.swatches[0] in good, "it is not"),))

    monkeypatch.setattr(Judge, "judge", judge)
    return Judge({"right": "It is right."}, model_id="qwen3.8-27b-or"), judged


def test_A_JUDGE_CHOOSES_ONLY_WHEN_THERE_IS_NO_MAJORITY(monkeypatch: pytest.MonkeyPatch) -> None:
    judge, judged = _judge(monkeypatch, {"silk"})
    run, _spent = _ask(_vote_door(Vote(THREE, same=SAME, judge=judge), {1: [_reports("wool")], 2: [_reports("wool")]}))
    assert run.state["structured_response"].swatches == ["wool"] and not judged

    run, spent = _ask(_vote_door(Vote(THREE, same=SAME, judge=judge),
                                 {1: [_reports("wool")], 2: [_call("case_dossier", {"case": "1"}, "c1"), _reports("silk")],
                                  3: [_reports("linen")]}))
    assert run.state["structured_response"].swatches == ["silk"] and run.outcome is RunOutcome.COMPLETE
    assert len(judged) == 3 and [len(a.evidence) for a in judged] == [0, 1, 0], "each by its own attempt's evidence"
    assert [a.judged.accepted for a in spent.patterns[0].attempts] == [False, True, False]
    assert spent.patterns[0].agreed == () and "judge" in spent.patterns[0].settled


@pytest.mark.parametrize("good", [set(), {"wool", "silk"}], ids=["none", "two that differ"])
def test_A_JUDGE_THAT_ACCEPTS_NONE_OR_TWO_THAT_DIFFER_HAS_NOT_CHOSEN(good: set, monkeypatch: pytest.MonkeyPatch) -> None:
    judge, _judged = _judge(monkeypatch, good)
    door = _vote_door(Vote(THREE, same=SAME, judge=judge),
                      {1: [_reports("wool")], 2: [_reports("silk")], 3: [_reports("linen")]})
    assert _ask(door)[0].state["structured_response"] is None


# --- pauses, restarts, the budget -----------------------------------------------------------------------------------


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
@pytest.mark.parametrize("restarted", [False, True])
def test_A_PAUSE_IN_ONE_ATTEMPT_DOES_NOT_RUN_THE_FINISHED_ONE_AGAIN(entry: str, restarted: bool) -> None:
    above = (DISPATCH, AIMessage(content="Matched.")) if entry == "orchestrator" else ()
    door = _vote_door(Vote(MODELS, same=SAME),
                      {1: [_reports("poplin")], 2: [_call("ask_the_mill", {"mill": "Brightloom"}, "a1"), _reports("poplin")]},
                      entry, above, tools=[ask_the_mill], surface=NoOperations())
    paused, spent = _ask(door)
    assert paused.outcome is RunOutcome.WAITING_ON_A_PERSON and "Brightloom" in paused.waiting_on.question
    if restarted:
        door._carried.clear()
    done = asyncio.run(door.answer(_a_context(), "r", "yes"))

    assert done.outcome is RunOutcome.COMPLETE and [n for n, _m in door.asked].count(1) == 1
    if not restarted:
        assert spent.patterns[0].agreed == (1, 2) and _attempts(spent) == [(1, "small", "done"), (2, "large", "done")]


def test_NO_MORE_ATTEMPTS_ARE_STARTED_THAN_THE_BUDGET_CAN_PAY_FOR() -> None:
    door = _vote_door(Vote(THREE, same=SAME), {1: [_reports("wool")], 2: [_reports("poplin")]},
                      budget=RunBudget(model_calls=6, reserve=1))  # a worker's share is 4
    run, spent = _ask(door)
    assert len(spent.patterns[0].attempts) == 2 and "budget" in spent.patterns[0].settled
    assert run.state["structured_response"] is None


# --- what is told and recorded --------------------------------------------------------------------------------------


def test_A_CLIENT_CAN_TELL_THE_ATTEMPTS_APART_AND_HEARS_HOW_IT_WAS_SETTLED() -> None:
    door = _vote_door(Vote({"a": THREE["a"]}, same=SAME, times=3, temperature=0.7),
                      {1: [_reports("poplin")], 2: [_reports("poplin")]})
    events = _told(door)
    members = [e for e in events if e.name == "member"]
    assert sorted(e.data["attempt"] for e in members) == [1, 2] and len({e.namespace for e in members}) == 2
    last = [json.loads(json.dumps(e.data)) for e in events if e.name == "dispatch"][-1]
    assert last["agreed"] == [1, 2] and [a["outcome"] for a in last["attempts"]] == ["done", "done"]


@pytest.mark.parametrize("settled", ["majority", "judge", "nobody"])
def test_A_JUDGED_TURN_HAS_THE_ANSWER_RETURNED_AND_NOT_THE_LAST_VOTE(settled: str, tmp_path: Any,
                                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    from rag_wright.harness import FileTrajectories, RunVerdict, judged_turns, record_verdict, register_trajectory_store

    judge = _judge(monkeypatch, {"poplin"})[0] if settled == "judge" else None
    door = _vote_door(Vote(THREE, same=SAME, judge=judge),
                      {1: [_reports("poplin")], 2: [_reports("wool")], 3: [_reports("poplin" if settled == "majority" else "silk")]})
    register_trajectory_store(FileTrajectories(tmp_path))
    try:
        _ask(door)
        record_verdict(_a_context().scope, "r", RunVerdict(passed=False, by="a reviewer", why="No."))
        (turn,) = judged_turns(_a_context().scope)
    finally:
        register_trajectory_store(None)
    if settled == "nobody":
        assert "not to be relied on" in turn.answer
    else:
        assert json.loads(turn.answer)["swatches"] == ["poplin"]


# --- what is refused, and warned of ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("wrong", "says"), [
    ({"members": {"a": "deepseek-flash"}}, "two attempts"),
    ({"members": MODELS, "times": 0}, "times"),
    ({"members": MODELS, "times": 8}, "at most 15"),
    ({"members": MODELS, "temperature": 3.0}, "temperature"),
    ({"members": {"judge": "deepseek-flash", "b": "qwen4-35b"}}, "judge"),
    ({"members": {"a": Route(MODELS, default="small", choose=lambda _t: None), "b": "qwen4-35b"}}, "pattern of its own"),
])
def test_A_VOTE_THAT_CANNOT_WORK_IS_REFUSED(wrong: dict, says: str) -> None:
    with pytest.raises(ValueError, match=says):
        Vote(**{"same": SAME, **wrong})


def test_COMPARING_A_FIELD_THE_REPORT_DOES_NOT_HAVE_IS_REFUSED_WHEN_THE_WORKER_IS_DECLARED() -> None:
    with pytest.raises(ValueError, match="colour"):
        _ask(_door(Vote(MODELS, same=Same(exact=("colour",))), _reports("a")))


def test_ONE_AGENT_VOTING_WITH_ITSELF_AT_ZERO_IS_WARNED_OF_ONCE(caplog: pytest.LogCaptureFixture) -> None:
    from rag_wright.harness import voting

    voting._warn_they_will_repeat.cache_clear()
    with caplog.at_level(logging.WARNING):
        for _ in range(2):
            _ask(_vote_door(Vote({"a": THREE["a"]}, same=SAME, times=3), {n: [_reports("p")] for n in (1, 2)}))
        _ask(_vote_door(Vote({"a": THREE["a"]}, same=SAME, times=3, temperature=0.7), {n: [_reports("p")] for n in (1, 2)}))
    assert len([r for r in caplog.records if "temperature" in r.message]) == 1


# --- the temperature ------------------------------------------------------------------------------------------------


@pytest.fixture
def built(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    """Every model the harness builds, as (model id, temperature)."""
    from rag_wright import api

    made: list[tuple] = []
    plain = api.agent_chat_model

    def agent_chat_model(model_id: str, **settings: Any) -> Any:
        made.append((model_id, settings.get("temperature")))
        return plain(model_id, **settings)

    monkeypatch.setenv("OPENROUTER_API_KEY", "not-a-key")
    monkeypatch.setattr(api, "agent_chat_model", agent_chat_model)
    return made


def _build(entry: str, pattern: Any = None, **policy: Any) -> None:
    door = _door(pattern, entry=entry, policy=policy)
    door.model, door.settings = None, _settings()
    door._agent(_a_context(), "r")


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_A_WORKERS_TEMPERATURE_IS_ITS_OWN_AND_ZERO_UNLESS_SET(entry: str, built: list) -> None:
    _build(entry)
    assert built and {temperature for _m, temperature in built} == {0.0}
    built.clear()
    _build(entry, temperature=0.4)
    assert [t for _m, t in built if t] == [0.4], built


def test_A_VOTES_TEMPERATURE_IS_ITS_MEMBERS_AND_A_SPECIALISTS_OWN_WINS(built: list) -> None:
    from tests.harness.test_harness_patterns import _matcher

    cold = _matcher(None, model_id="qwen4-35b", temperature=0.0)(_a_context(), _resources())
    _build("worker", Vote({"warm": "deepseek-flash", "cold": cold}, same=SAME, temperature=0.7))
    assert {("deepseek-flash", 0.7), ("qwen4-35b", 0.0)} <= set(built) and ("qwen4-35b", 0.7) not in built


@pytest.mark.parametrize("wrong", [-0.1, 2.5])
def test_A_TEMPERATURE_NO_MODEL_TAKES_IS_REFUSED(wrong: float) -> None:
    from tests.harness.test_harness_patterns import _matcher

    with pytest.raises(ValueError, match="temperature"):
        _matcher(None, [], temperature=wrong)(_a_context(), None)
