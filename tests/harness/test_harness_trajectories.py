"""AT-1 and AT-2: an agent run leaves its ATIF v2.0 events file, whole and linked (docs/specs/atif/plan.md).

Driven through the real door with scripted models. Each file is checked by the format's own validator, then read back
consolidated, as a later reader would.
"""

from __future__ import annotations

import asyncio
import dataclasses
import stat
from pathlib import Path
from typing import Any

import atif
import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from rag_wright.harness import Cascade, Route, trajectories
from tests.harness.fabric import _a_context
from tests.harness.precedents import _call
from tests.harness.test_harness_patterns import (DISPATCH, MODELS, NoOperations, _always, _door, _reports,
                                                 ask_the_mill)

LONG = "x" * 20_000


@pytest.fixture
def kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("RAG_TRAJECTORY_DIR", str(tmp_path / "runs"))
    return tmp_path / "runs"


def _files(kept: Path) -> list[Path]:
    return sorted(kept.rglob("*.atif-e.jsonl"))


def _read(path: Path) -> dict[str, Any]:
    """The file's trajectories by their agent's name, without the calls that failed and were made again."""
    return {found["trajectory"].agent.name: found for found in _all(path) if found["trajectory"].parent_reason != "retry"}


def _all(path: Path) -> list[dict[str, Any]]:
    """The file's trajectories, each with its steps, once the official validator and consolidator pass it: neither may
    find anything, a warning of something written twice included."""
    wrong = atif.validate(path)
    assert not wrong, wrong
    told: list[Any] = []
    document = atif.consolidate(atif.load(path), on_finding=told.append)
    assert not told, told
    found: dict[str, Any] = {}
    for record in document.to_records():
        if record.type == "trajectory":
            found[record.trajectory_id] = {"trajectory_id": record.trajectory_id, "trajectory": record.trajectory,
                                           "steps": []}
        elif record.type == "step":
            found[record.trajectory_id]["steps"].append(record.step)
    return list(found.values())


def _texts(steps: list[Any]) -> list[tuple[str, str]]:
    return [(s.source, "".join(p.text or "" for p in s.content)) for s in steps]


def _actions(steps: list[Any]) -> dict[str, Any]:
    return {a.name: a for s in steps for a in s.actions}


def _shown(action: Any) -> str:
    return "".join(p.text or "" for p in action.output)


def _root(run: list[dict[str, Any]]) -> dict[str, Any]:
    (root,) = [a for a in run if a["trajectory"].parent_trajectory_id is None]
    return root


def _named(run: list[dict[str, Any]], name: str) -> list[Any]:
    """Every action of this name in the whole run."""
    return [a for t in run for s in t["steps"] for a in s.actions if a.name == name]


def _orchestrated(*worker: Any, tools: list | None = None) -> Any:
    return _door(Route(MODELS, default="small", choose=_always("large")), DISPATCH, *worker, _reports("poplin"),
                 AIMessage(content="Poplin matches."), entry="orchestrator", tools=tools,
                 surface=None if tools is None else NoOperations())


def _run(door: Any, run_id: str = "r", **asked: Any) -> Any:
    return asyncio.run(door.ask(_a_context(), "Match poplin.", run_id=run_id, **asked))


# --- what a run leaves ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("streamed", [False, True], ids=["start_run", "stream_run"])
def test_EACH_AGENT_OF_A_RUN_IS_A_TRAJECTORY_WITH_EVERY_STEP(kept: Path, streamed: bool) -> None:
    _run(_orchestrated(_call("case_dossier", {"case": "1"}, "c1")),
         **({"on_event": lambda event: None} if streamed else {}))

    (path,) = _files(kept)
    run = _read(path)
    assert set(run) == {"orchestrator", "matcher"}
    top, worker = run["orchestrator"], run["matcher"]
    assert _texts(top["steps"]) == [("user", "Match poplin."), ("agent", ""), ("agent", "Poplin matches.")]
    assert [s.source for s in worker["steps"]] == ["user", "agent", "agent"]
    assert top["trajectory"].status == "completed"
    assert worker["trajectory"].agent.system_instructions.startswith("You match.")

    dossier = _actions(worker["steps"])["case_dossier"]
    assert dossier.arguments == {"case": "1"} and "420" in _shown(dossier) and not dossier.errored
    assert dossier.start_time and dossier.end_time
    assert '"poplin"' in _shown(_actions(top["steps"])["task"]), "a worker's report is its dispatch's result"


def test_A_RESULT_HELD_BY_REFERENCE_IS_KEPT_AS_SHOWN_AND_WHOLE(kept: Path) -> None:
    @tool
    def read_it() -> str:
        """Read a long text."""
        return LONG

    _run(_orchestrated(_call("read_it", {}, "c1"), tools=[read_it]))

    action = _actions(_read(_files(kept)[0])["matcher"]["steps"])["read_it"]
    assert "$ref" in _shown(action), "what explains the next step is what the model was shown"
    assert action.extensions[trajectories.EXTENSION]["returned"] == [{"type": "text", "text": LONG}]


def test_A_FAILED_CALL_SAYS_SO_AND_A_REFUSED_ONE_IS_STILL_THERE(kept: Path) -> None:
    @tool
    def weigh(cloth: str) -> str:
        """Weigh a cloth."""
        raise ValueError("the scale is broken")

    from tests.harness.fabric import UnknownComposition

    @tool
    def look_up(cloth: str) -> str:
        """Look a cloth up."""
        raise UnknownComposition("no such cloth")

    _run(_orchestrated(_call("look_up", {"cloth": "poplin"}, "c1"), _call("nowhere", {"a": 1}, "c2"),
                       tools=[weigh, look_up]))

    actions = _actions(_read(_files(kept)[0])["matcher"]["steps"])
    assert actions["look_up"].errored and actions["look_up"].error.code == "UnknownComposition"
    assert "nowhere" in actions and not actions["nowhere"].output, "a call the harness threw away is still recorded"


def test_WHAT_JSON_CANNOT_HOLD_IS_WRITTEN_AS_TEXT_AND_THE_REST_GOES_ON(kept: Path) -> None:
    """A PDF's text can hold a broken character; one such result ended the recording of the whole run."""

    @tool(response_format="content")
    def read_page() -> str:
        """Read a page."""
        return "Poplin \ud800 120 gsm"

    _run(_orchestrated(_call("read_page", {}, "c1"), tools=[read_page]))

    run = _read(_files(kept)[0])
    assert _shown(_actions(run["matcher"]["steps"])["read_page"]) == "Poplin ? 120 gsm"
    assert run["orchestrator"]["trajectory"].status == "completed"


def test_A_CALL_ID_USED_TWICE_IS_TWO_ACTIONS(kept: Path) -> None:
    """Some models number their calls afresh each turn."""
    _run(_orchestrated(_call("case_dossier", {"case": "1"}, "0"), _call("find_precedents", {"case": "1"}, "0")))

    actions = _actions(_read(_files(kept)[0])["matcher"]["steps"])
    assert "420" in _shown(actions["case_dossier"]) and "3204" in _shown(actions["find_precedents"])


def test_A_RUN_THAT_FAILED_KEEPS_WHAT_CAME_BEFORE(kept: Path) -> None:
    door = _door(Route(MODELS, default="small", choose=_always("large")), DISPATCH, KeyError("lost"),
                 entry="orchestrator")
    with pytest.raises(KeyError):
        _run(door)

    run = _read(_files(kept)[0])
    assert (run["orchestrator"]["trajectory"].status, run["orchestrator"]["trajectory"].error.code) == (
        "failed", "KeyError")
    failed = run["matcher"]["steps"][-1]
    assert failed.source == "agent" and failed.error.code == "KeyError"


@pytest.mark.parametrize("entry", ["worker", "orchestrator"])
def test_A_PAUSED_RUN_IS_WAITING_AND_ITS_QUESTION_IS_NOT_AN_ERROR(kept: Path, entry: str) -> None:
    around = ((), ()) if entry == "worker" else ((DISPATCH,), (AIMessage(content="Poplin matches."),))
    door = _door(Route(MODELS, default="small", choose=_always("large")), *around[0],
                 _call("ask_the_mill", {"mill": "Brightloom"}, "a1"), _reports("poplin"), *around[1],
                 tools=[ask_the_mill], surface=NoOperations(), entry=entry)
    _run(door)
    (path,) = _files(kept)
    before = _all(path)
    asyncio.run(door.answer(_a_context(), "r", "yes"))
    assert _files(kept) == [path], "a run is one file, however often it is resumed"
    after = _all(path)

    assert [_root(run)["trajectory"].status for run in (before, after)] == ["waiting_on_a_person", "completed"]
    asked = [_named(run, "ask_the_mill") for run in (before, after)]
    assert [len(a) for a in asked] == [1, 1]
    assert not asked[0][0].errored and not asked[0][0].output and not asked[0][0].end_time
    assert "yes" in _shown(asked[1][0]) and asked[1][0].start_time == asked[0][0].start_time

    put = [_named(run, "mill") for run in (before, after)]
    assert [len(a) for a in put] == [1, 1], "what the person was asked, and their answer, is one record"
    assert (put[0][0].type, put[0][0].canonical.elicitation.question) == ("user_interaction", "Does Brightloom have poplin?")
    assert not put[0][0].output and _shown(put[1][0]) == "yes" and put[1][0].end_time > put[1][0].start_time


def test_TWO_WORKERS_RUNNING_TOGETHER_DO_NOT_MIX(kept: Path) -> None:
    both = AIMessage("", tool_calls=[{"name": "task", "id": f"t{n}", "type": "tool_call",
                                      "args": {"description": f"Match {n}.", "subagent_type": "matcher"}} for n in (1, 2)])
    door = _door(Route(MODELS, default="small", choose=_always("large")), both, _reports("poplin", ident="r1"),
                 _reports("twill", ident="r2"), AIMessage(content="Both matched."), entry="orchestrator")
    _run(door)

    workers = [a for a in _all(_files(kept)[0]) if a["trajectory"].agent.name == "matcher"]
    assert sorted(_texts(w["steps"])[0][1] for w in workers) == ["Match 1.", "Match 2."]
    assert [len(w["steps"]) for w in workers] == [2, 2]


def test_AN_AGENT_USED_AS_A_TOOL_IS_IN_ITS_CALLERS_FILE_ONCE(kept: Path) -> None:
    inner = _door(None, _reports("twill"))

    @tool
    async def ask_another_agent(brief: str) -> str:
        """Ask another agent."""
        return str((await inner.ask(_a_context(), brief, run_id="inner")).outcome)

    _run(_orchestrated(_call("ask_another_agent", {"brief": "Twill?"}, "n1"), tools=[ask_another_agent]))

    (path,) = _files(kept)
    run = _all(path)
    asked = [_texts(a["steps"])[0][1] for a in run if a["steps"]]
    assert sorted(asked) == ["Match poplin.", "Match poplin.", "Twill?"], asked
    (nested,) = [a["trajectory"] for a in run if a["steps"] and _texts(a["steps"])[0][1] == "Twill?"]
    assert nested.parent_action_id == "n1", "linked to the call that started it"


# --- the whole story ------------------------------------------------------------------------------------------------


def _scripted_by(reply: Any) -> Any:
    """A model that answers by what it is asked, so workers running together each get their own script."""
    from langchain_core.outputs import ChatGeneration, ChatResult

    from tests.harness.precedents import recording

    model, _offered = recording()

    class ByWhatItIsAsked(type(model)):
        def _generate(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
            return ChatResult(generations=[ChatGeneration(message=reply(messages))])

    return ByWhatItIsAsked(messages=iter(()), disable_streaming=True)


def _two_workers(messages: list[Any]) -> AIMessage:
    """Two cascades at once: each first member fails to report, and the second worker's stronger member asks the mill."""
    asked = next(str(m.content) for m in messages if m.type == "human")
    results = [m for m in messages if m.type == "tool"]
    if asked.startswith("Compare."):
        dispatched = {m.name for m in results}
        return AIMessage("Both compared.") if dispatched else AIMessage("", tool_calls=[
            {"name": "task", "id": f"t{n}", "type": "tool_call",
             "args": {"description": f"Match {cloth}.", "subagent_type": "matcher"}}
            for n, cloth in enumerate(("poplin", "twill"), 1)])
    cloth = "poplin" if asked.startswith("Match poplin.") else "twill"
    if "<earlier_attempt>" not in asked:
        return AIMessage("I would say so.")
    if cloth == "twill" and not results:
        return _call("ask_the_mill", {"mill": "Brightloom"}, "a1")
    return _reports(cloth, ident=f"r-{cloth}")


def test_A_PAUSED_AND_RESUMED_RUN_OF_TWO_CASCADES_IS_ONE_LINKED_SESSION_WITH_NOTHING_TWICE(kept: Path) -> None:
    door = _door(Cascade(MODELS, repeat_safe=True), tools=[ask_the_mill], surface=NoOperations(), entry="orchestrator")
    door = dataclasses.replace(door, model=_scripted_by(_two_workers))
    asyncio.run(door.ask(_a_context(), "Compare.", run_id="r"))
    asyncio.run(door.answer(_a_context(), "r", "yes"))

    (path,) = _files(kept)
    run = _all(path)
    root = _root(run)
    assert _texts(root["steps"]) == [("user", "Compare."), ("agent", ""), ("agent", ""), ("agent", "Both compared.")]
    tasks = {a.action_id: a for a in _named(run, "task")}
    assert {key: "done" in _shown(a) for key, a in tasks.items()} == {"t1": True, "t2": True}

    members = [a for a in run if a is not root]
    assert {m["trajectory"].parent_trajectory_id for m in members} == {root["trajectory_id"]}
    tried = sorted((m["trajectory"].parent_action_id, m["trajectory"].extensions[trajectories.EXTENSION]["member"],
                    m["trajectory"].extensions[trajectories.EXTENSION]["outcome"]) for m in members)
    assert tried == [("t1", "large", "done"), ("t1", "small", "no_report"),
                     ("t2", "large", "done"), ("t2", "small", "no_report")]
    small = next(m["trajectory"].extensions[trajectories.EXTENSION] for m in members
                 if m["trajectory"].extensions[trajectories.EXTENSION]["member"] == "small")
    assert small["pattern"] == "cascade" and small["not_accepted"], "why the task moved up is on the record"
    assert len(_named(run, "ask_the_mill")) == 1 and "yes" in _shown(_named(run, "ask_the_mill")[0])


def test_A_LATER_TURN_ADDS_ONLY_WHAT_IS_NEW(kept: Path) -> None:
    door = _orchestrated_twice()
    _run(door)
    asyncio.run(door.ask(_a_context(), "And twill?", run_id="r"))

    (path,) = _files(kept)
    root = _root(_all(path))
    assert _texts(root["steps"]) == [("user", "Match poplin."), ("agent", ""), ("agent", "Poplin matches."),
                                     ("user", "And twill?"), ("agent", "Twill too.")]
    assert root["trajectory"].status == "completed"
    segments = [r.extension.data for r in atif.load(path).to_records() if r.type == "extension"]
    assert len(segments) == 2 and all(s["engine_version"] for s in segments), "each turn names its engine and trace"


def _orchestrated_twice() -> Any:
    return _door(Route(MODELS, default="small", choose=_always("large")), DISPATCH, _reports("poplin"),
                 AIMessage(content="Poplin matches."), AIMessage(content="Twill too."), entry="orchestrator")


def test_A_LINE_CUT_OFF_BY_A_CRASH_IS_DROPPED_AND_THE_RUN_GOES_ON(kept: Path) -> None:
    door = _orchestrated_twice()
    _run(door)
    (path,) = _files(kept)
    with path.open("ab") as file:
        file.write(b'{"type":"event","session_id":"r","traj')
    asyncio.run(door.ask(_a_context(), "And twill?", run_id="r"))
    assert _texts(_root(_all(path))["steps"])[-1] == ("agent", "Twill too.")


def test_A_RUN_ANSWERED_WHERE_ITS_FILE_IS_NOT_IS_STILL_A_WHOLE_RECORD(kept: Path) -> None:
    """Another server, with a disk of its own: its file starts with what the agents are shown again."""
    door = _door(Route(MODELS, default="small", choose=_always("large")), DISPATCH,
                 _call("ask_the_mill", {"mill": "Brightloom"}, "a1"), _reports("poplin"),
                 AIMessage(content="Poplin matches."), tools=[ask_the_mill], surface=NoOperations(), entry="orchestrator")
    _run(door)
    (path,) = _files(kept)
    path.unlink()
    asyncio.run(door.answer(_a_context(), "r", "yes"))

    run = _all(path)
    assert "yes" in _shown(_named(run, "ask_the_mill")[0]) and _shown(_named(run, "mill")[0]) == "yes"
    assert ("user", "Match poplin.") in _texts(_root(run)["steps"])
    assert "poplin" in _shown(_named(run, "task")[0])


def test_A_WORKER_THAT_IS_THE_WHOLE_AGENT_HAS_ITS_MEMBERS_LINKED_TO_THE_RUN(kept: Path) -> None:
    _run(_door(Route(MODELS, default="small", choose=_always("large")), _reports("poplin")))

    run = _all(_files(kept)[0])
    root = _root(run)["trajectory"]
    (member,) = [a["trajectory"] for a in run if a["trajectory"].parent_trajectory_id]
    assert (member.parent_reason, member.extensions[trajectories.EXTENSION]["member"]) == ("subagent", "large")
    assert root.child_trajectory_ids


def _told(recorder: Any, messages: list[Any], reply: Any = None, **about: Any) -> None:
    """One model call, at the callbacks the framework calls; with no `reply` it fails."""
    import uuid

    from langchain_core.outputs import ChatGeneration, LLMResult

    call = uuid.uuid4()
    recorder.on_chat_model_start({}, [messages], run_id=call, parent_run_id=uuid.uuid4(),
                                 metadata={"lc_agent_name": "matcher", "langgraph_checkpoint_ns": "model:1", **about})
    if reply is None:
        recorder.on_llm_error(TimeoutError("no answer"), run_id=call)
    else:
        recorder.on_llm_end(LLMResult(generations=[[ChatGeneration(message=reply)]]), run_id=call)


def test_A_FAILED_TRY_IS_A_RETRY_BRANCH_AND_THE_CONVERSATION_STAYS_CLEAN(kept: Path) -> None:
    from langchain_core.messages import HumanMessage

    recorder = trajectories.recorder_for(_a_context(), "one", agent="matcher")
    asked = [HumanMessage("Match.", id="h")]
    _told(recorder, asked)
    _told(recorder, asked)
    _told(recorder, asked, AIMessage("Poplin.", id="a"))
    recorder.close("completed")

    run = _all(_files(kept)[0])
    assert _texts(_root(run)["steps"]) == [("user", "Match."), ("agent", "Poplin.")]
    tried = [a for a in run if a["trajectory"].parent_reason == "retry"]
    assert [a["steps"][-1].error.code for a in tried] == ["TimeoutError", "TimeoutError"]


def test_A_SUMMARISED_CONVERSATION_SAYS_WHAT_THE_SUMMARY_REPLACED(kept: Path) -> None:
    from langchain_core.messages import HumanMessage

    recorder = trajectories.recorder_for(_a_context(), "one", agent="matcher")
    talk = [HumanMessage("Match poplin.", id="h1"), AIMessage("Poplin.", id="a1"), HumanMessage("Twill?", id="h2")]
    _told(recorder, talk[:1], talk[1])
    _told(recorder, [HumanMessage("Summarise this: ...")], AIMessage("They want poplin.", id="s1"), lc_source="summarization")
    summary = HumanMessage("A summary: they want poplin.", additional_kwargs={"lc_source": "summarization"})
    _told(recorder, [summary, talk[2]], AIMessage("Twill too.", id="a2"))
    _told(recorder, [summary, talk[2], AIMessage("Twill too.", id="a2")], AIMessage("Anything else?", id="a3"))
    recorder.close("completed")

    run = _all(_files(kept)[0])
    root = _root(run)
    assert [s.source for s in root["steps"]] == ["user", "agent", "system", "user", "agent", "agent"]
    made, (by,) = root["steps"][2].compaction, [a for a in run if a["trajectory"].parent_reason == "compaction"]
    assert (made.trigger, made.boundary, made.step_id_start, made.step_id_end) == ("limit", "replace", 1, 2)
    assert "they want poplin" in made.summary and made.compaction_trajectory_id == by["trajectory_id"]
    assert _texts(by["steps"])[-1] == ("agent", "They want poplin.")


def test_A_RUN_PAUSED_BEFORE_ANY_MODEL_CALL_KEEPS_THE_MESSAGE_THEN_THE_QUESTION(kept: Path) -> None:
    from langchain_core.messages import HumanMessage

    from rag_wright.harness.runs import Pending

    recorder = trajectories.recorder_for(_a_context(), "one", agent="matcher")
    recorder.close(trajectories.WAITING, messages=[HumanMessage("What about this one?", id="h")],
                   asked=("i1", Pending("confirm_view", "Do you mean this sweep?", ("Do you mean this sweep?",))))

    steps = _root(_all(_files(kept)[0]))["steps"]
    assert [s.source for s in steps] == ["user", "agent"] and steps[1].actions[0].name == "confirm_view"


def test_A_RESULT_THAT_CAME_BEFORE_A_PAUSE_IS_KEPT_AS_IT_IS_SHOWN_AFTERWARDS(kept: Path) -> None:
    """Beside the call that paused, another had finished: no model has seen its result yet, and it may be shortened."""
    import uuid

    from langchain_core.messages import HumanMessage, ToolMessage

    recorder = trajectories.recorder_for(_a_context(), "one", agent="matcher")
    asked, reply = HumanMessage("Match.", id="h"), AIMessage("", id="a", tool_calls=_call("read_it", {}, "c1").tool_calls)
    _told(recorder, [asked], reply)
    tool_run = uuid.uuid4()
    recorder.on_tool_start({"name": "read_it"}, "", run_id=tool_run, tool_call_id="c1",
                           metadata={"langgraph_checkpoint_ns": "tools:1"})
    recorder.on_tool_end(ToolMessage(LONG, tool_call_id="c1"), run_id=tool_run)
    recorder.close(trajectories.WAITING, messages=[asked, reply])
    before = _named(_all(_files(kept)[0]), "read_it")[0]

    recorder = trajectories.recorder_for(_a_context(), "one", agent="matcher")
    _told(recorder, [asked, reply, ToolMessage("a long text", tool_call_id="c1", id="t")], AIMessage("Done.", id="b"))
    recorder.close("completed")
    after = _named(_all(_files(kept)[0]), "read_it")[0]

    whole = [{"type": "text", "text": LONG}]
    assert not before.output and before.extensions[trajectories.EXTENSION]["returned"] == whole
    assert _shown(after) == "a long text" and after.extensions[trajectories.EXTENSION]["returned"] == whole


def test_MODEL_CALLS_A_TOOL_MAKES_TOGETHER_ARE_EACH_THEIR_OWN(kept: Path) -> None:
    """One starting was read as the end of the one before, which was recorded as cancelled."""
    import uuid

    from langchain_core.messages import HumanMessage
    from langchain_core.outputs import ChatGeneration, LLMResult

    recorder = trajectories.recorder_for(_a_context(), "one", agent="matcher")
    _told(recorder, [HumanMessage("Match.", id="h")], _call("read_all", {}, "c1"))
    tool_run, inside = uuid.uuid4(), {"langgraph_checkpoint_ns": "tools:1", "lc_agent_name": "matcher"}
    recorder.on_tool_start({"name": "read_all"}, "", run_id=tool_run, tool_call_id="c1", metadata=inside)
    calls = [uuid.uuid4(), uuid.uuid4()]
    for n, call in enumerate(calls):
        recorder.on_chat_model_start({}, [[HumanMessage(f"Page {n}?")]], run_id=call, parent_run_id=tool_run, metadata=inside)
    for n, call in enumerate(calls):
        recorder.on_llm_end(LLMResult(generations=[[ChatGeneration(message=AIMessage(f"It is {n}."))]]), run_id=call)
    recorder.on_tool_end("read", run_id=tool_run)
    recorder.close("completed")

    made = [a for a in _all(_files(kept)[0]) if a["trajectory"].parent_action_id == "c1"]
    assert sorted(tuple(_texts(a["steps"])) for a in made) == [
        (("user", f"Page {n}?"), ("agent", f"It is {n}.")) for n in (0, 1)]


@pytest.fixture
def sub_model(monkeypatch: pytest.MonkeyPatch) -> str:
    """The model an RLM worker's programs ask: it answers in capitals, a moment later, so a batch is open at once."""
    from langchain_core.language_models import GenericFakeChatModel
    from langchain_core.outputs import ChatGeneration, ChatResult

    from rag_wright.harness import models

    class Upper(GenericFakeChatModel):
        async def _agenerate(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
            await asyncio.sleep(0.02)
            return ChatResult(generations=[ChatGeneration(message=AIMessage(messages[-1].content.upper()))])

    real = models.agent_chat_model
    upper = Upper(messages=iter(()), disable_streaming=True)
    monkeypatch.setattr(models, "agent_chat_model",
                        lambda settings, model_id: upper if model_id == "sub" else real(settings, model_id))
    return "sub"


def test_WHAT_A_PROGRAM_CALLS_IS_RECORDED_UNDER_THE_CALL_THAT_RAN_IT(kept: Path, sub_model: str) -> None:
    from rag_wright.harness import CodeActing
    from tests.harness.test_harness_rlm import _run as run_code

    program = ("const m = await tools.listMills({}); await tools.llmQueryBatch({prompts: ['a', 'b', 'c']});"
               " JSON.stringify(m)")
    run_code(CodeActing(mode="rlm", sub_model=sub_model), "eval", program)

    run = _all(_files(kept)[0])
    (mills,), (batch,), (ran,) = (_named(run, name) for name in ("list_mills", "llm_query_batch", "eval"))
    assert mills.parent_action_id == batch.parent_action_id == ran.action_id
    assert "mill-a" in _shown(mills) and _shown(batch) == '["A", "B", "C"]' and batch.arguments == {"prompts": ["a", "b", "c"]}
    asked = [a for a in run if a["trajectory"].parent_action_id == batch.action_id]
    assert sorted(tuple(_texts(a["steps"])) for a in asked) == [
        (("user", p), ("agent", p.upper())) for p in ("a", "b", "c")]


def test_A_PROGRAMS_MODEL_CALLS_ARE_TRACED_AND_NONE_IS_CALLED_ABANDONED(
        sub_model: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """They reached no callback at all, so Langfuse showed none of an RLM worker's sub-calls."""
    from rag_wright.harness import CodeActing, models
    from tests.harness.test_harness_rlm import _run as run_code

    opened: list[Any] = []

    class Span:
        def __init__(self) -> None:
            self.told: dict[str, Any] = {}

        def update(self, **kwargs: Any) -> None:
            self.told |= kwargs

        def end(self) -> None: ...

    def opens(settings: Any, *, model: Any, input: Any) -> Span:
        opened.append((input, span := Span()))
        return span

    monkeypatch.setattr(models, "open_generation", opens)
    run_code(CodeActing(mode="rlm", sub_model=sub_model), "eval",
             "JSON.stringify(await tools.llmQueryBatch({prompts: ['a', 'b', 'c']}))")

    assert len(opened) == 6 + 3, "each tier's calls, and the program's three"
    assert not [span.told for _asked, span in opened if (span.told.get("metadata") or {}).get("abandoned")]


def test_WHAT_A_PROGRAM_ASKS_A_MODEL_IS_NOT_STREAMED_AS_THE_AGENTS_WORDS(sub_model: str) -> None:
    """Its calls reach the run's callbacks, and the stream is one of them."""
    import uuid

    from rag_wright.harness import CodeActing, build_chat_agent, worker_spec
    from rag_wright.harness.runs import stream_run
    from tests.harness.fabric import FabricFindings, FabricToolSurface, _fabric, _resources, _settings
    from tests.harness.precedents import recording

    def worker(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("composition_worker", "Reads.", "You work in code.", FabricToolSurface().build(context, resources),
                           FabricFindings, ledger=ledger, definition=_fabric(),
                           code=CodeActing(mode="rlm", sub_model=sub_model))

    model, _offered = recording(
        _call("task", {"description": "Go.", "subagent_type": "orchestrator"}, "c1"),
        _call("task", {"description": "Go.", "subagent_type": "composition_worker"}, "o1"),
        _call("eval", {"code": "await tools.llmQueryBatch({prompts: ['quiet one', 'quiet two']}); 1"}, "w1"),
        _call("FabricFindings", {"status": "done", "swatches": []}, "w2"),
        AIMessage(content="done."), AIMessage(content="the answer."))
    agent = build_chat_agent(_a_context(), _resources(), _settings(), model=model,
                             definition=dataclasses.replace(_fabric(), workers=(worker,), routing=None))

    async def streamed() -> list[str]:
        return [str(chunk[0].content) async for _run, _where, mode, chunk in stream_run(
            agent, _a_context(), message="Go.", run_id=uuid.uuid4().hex) if mode == "messages"]

    said = asyncio.run(streamed())
    assert "the answer." in "".join(said) and not [text for text in said if "QUIET" in text]


# --- where it goes, and what it must never do -----------------------------------------------------------------------


def test_NOTHING_IS_WRITTEN_UNLESS_A_PLACE_IS_NAMED(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RAG_TRAJECTORY_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    _run(_orchestrated())
    assert not list(tmp_path.rglob("*"))


def test_A_RUNS_FILE_IS_UNDER_ITS_OWN_SCOPE_AND_READ_ONLY_BY_ITS_OWNER(kept: Path) -> None:
    _run(_orchestrated(), run_id="../../elsewhere")

    (path,) = _files(kept)
    assert path.resolve().is_relative_to(kept.resolve().joinpath(*_a_context().scope)), path
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.parametrize("broken", ["unwritable", "raises"])
def test_A_RECORDER_THAT_FAILS_DOES_NOT_FAIL_THE_RUN(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                     broken: str) -> None:
    if broken == "unwritable":
        (tmp_path / "file").write_text("")
        monkeypatch.setenv("RAG_TRAJECTORY_DIR", str(tmp_path / "file"))
    else:
        monkeypatch.setenv("RAG_TRAJECTORY_DIR", str(tmp_path / "runs"))
        monkeypatch.setattr(trajectories.TrajectoryRecorder, "_write", lambda *a, **k: 1 / 0)
    assert _run(_orchestrated()).state["messages"][-1].content == "Poplin matches."


# --- one model call -------------------------------------------------------------------------------------------------


def _one_call(kept: Path, reply: Any, **started: Any) -> Any:
    """The step a single model call leaves, driven at the callback the framework calls."""
    import uuid

    from langchain_core.messages import HumanMessage
    from langchain_core.outputs import ChatGeneration, LLMResult

    recorder = trajectories.recorder_for(_a_context(), "one", agent="matcher")
    call, turn = uuid.uuid4(), uuid.uuid4()
    recorder.on_chat_model_start({}, [[HumanMessage("Match.", id="h")]], run_id=call, parent_run_id=turn,
                                 metadata={"lc_agent_name": "matcher", "langgraph_checkpoint_ns": "model:1"}, **started)
    if reply is None:  # cancelled: no callback ends it
        again = uuid.uuid4()
        recorder.on_chat_model_start({}, [[HumanMessage("Match.", id="h")]], run_id=again, parent_run_id=turn,
                                     metadata={"lc_agent_name": "matcher", "langgraph_checkpoint_ns": "model:1"})
        reply, call = AIMessage("Done.", id="a2"), again
    recorder.on_llm_end(LLMResult(generations=[[ChatGeneration(message=reply, generation_info={"cost": 0.002})]],
                                  llm_output={"model_name": "served"}),
                        run_id=call, parent_run_id=turn)
    recorder.close("completed")
    return _read(_files(kept)[0])["matcher"]


def test_A_CALLS_SPEND_MODEL_AND_REASONING_ARE_ON_ITS_STEP(kept: Path) -> None:
    reply = AIMessage(
        [{"type": "reasoning", "reasoning": "Weigh first."}, {"type": "text", "text": "Poplin."}], id="a1",
        usage_metadata={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120,
                        "input_token_details": {"cache_read": 60}, "output_token_details": {"reasoning": 8}},
        response_metadata={"finish_reason": "length", "id": "gen-1"})
    step = _one_call(kept, reply)["steps"][-1]

    spent = step.metrics
    assert (spent.input_tokens, spent.output_tokens, spent.cache_read_tokens, spent.reasoning_tokens) == (100, 20, 60, 8)
    assert (spent.cost_usd, spent.cost_source, spent.response_id) == (0.002, "reported", "gen-1")
    assert spent.duration_ms >= 0 and step.model.name == "served" and step.stop_reason == "max_tokens"
    assert [p.type for p in step.content] == ["reasoning", "text"]
    assert step.content[0].reasoning.text == "Weigh first."


def test_A_STREAMED_REPLYS_STOP_AND_MODEL_ARE_SAID_ONCE(kept: Path) -> None:
    """Each closing chunk repeats them, and the finished message joins them: a live stop read "stopstop"."""
    import uuid

    from langchain_core.messages import AIMessageChunk, HumanMessage
    from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, LLMResult

    recorder, call = trajectories.recorder_for(_a_context(), "one", agent="matcher"), uuid.uuid4()
    recorder.on_chat_model_start({}, [[HumanMessage("Match.", id="h")]], run_id=call,
                                 metadata={"lc_agent_name": "matcher", "langgraph_checkpoint_ns": "model:1"})
    last = AIMessageChunk("", id="a1", response_metadata={"finish_reason": "stop", "model_name": "served"})
    for chunk in (AIMessageChunk("Poplin.", id="a1"), last, last):
        recorder.on_llm_new_token("", chunk=ChatGenerationChunk(message=chunk), run_id=call)
    whole = AIMessageChunk("Poplin.", id="a1") + last + last
    recorder.on_llm_end(LLMResult(generations=[[ChatGeneration(message=whole)]]), run_id=call)
    recorder.close("completed")

    step = _read(_files(kept)[0])["matcher"]["steps"][-1]
    assert (step.stop_reason, step.model.name) == ("completed", "served") and step.metrics.time_to_first_token_ms >= 0


def test_THE_TOOLS_AN_AGENT_WAS_OFFERED_ARE_RECORDED(kept: Path) -> None:
    offered = [{"type": "function", "function": {"name": "weigh", "description": "Weigh a cloth.",
                                                 "parameters": {"type": "object", "properties": {}}}}]
    (weigh,) = _one_call(kept, AIMessage("Done.", id="a1"),
                         invocation_params={"tools": offered, "api_key": "sk-secret"})["trajectory"].agent.tools
    assert (weigh.name, weigh.description, weigh.input_schema["type"]) == ("weigh", "Weigh a cloth.", "object")
    assert "sk-secret" not in _files(kept)[0].read_text()


def test_A_CANCELLED_ATTEMPT_IS_A_STEP_THAT_WAS_CANCELLED(kept: Path) -> None:
    steps = _one_call(kept, None)["steps"]
    assert [(s.source, s.stop_reason) for s in steps] == [("user", None), ("agent", "completed")]
    (tried,) = [a for a in _all(_files(kept)[0]) if a["trajectory"].parent_reason == "retry"]
    assert [(s.source, s.stop_reason) for s in tried["steps"]] == [("agent", "cancelled")]


def test_ARGUMENTS_THAT_DID_NOT_PARSE_ARE_KEPT_AS_WRITTEN(kept: Path) -> None:
    reply = AIMessage("", id="a1", invalid_tool_calls=[
        {"name": "weigh", "args": '{"cloth": ', "id": "c1", "error": "not JSON", "type": "invalid_tool_call"}])
    (action,) = _one_call(kept, reply)["steps"][-1].actions
    assert action.errored and action.arguments == {"unparsed": '{"cloth": '} and action.error.message == "not JSON"


@pytest.mark.model
def test_A_LIVE_RUN_LEAVES_A_FILE_THE_FORMATS_OWN_VALIDATOR_PASSES(kept: Path) -> None:
    """On the engine's default model, streamed: its spend, its tools and its answer are in the file (about 5 calls)."""
    import dataclasses

    from rag_wright.api import measure_usage
    from rag_wright.harness import AgentDoor
    from rag_wright.models.profiles import ModelRole, model_for
    from tests.harness.fabric import _fabric, _resources, _settings

    door = AgentDoor(definition=dataclasses.replace(_fabric(), routing=None,
                                                    model_id_for=lambda _settings: model_for(ModelRole.GENERAL)),
                     settings=_settings(), resources_for=lambda _context: _resources(), entry="orchestrator")
    with measure_usage() as used:
        run = asyncio.run(door.ask(_a_context(), "Which swatches match cotton poplin at 120 gsm?", run_id="live",
                                   on_event=lambda event: None))

    (path,) = _files(kept)
    agents = _all(path)
    steps = [s for a in agents for s in a["steps"]]
    called = [s for s in steps if s.metrics is not None]
    print(path.read_text())
    assert len(called) == used.calls and len(agents) >= 2
    assert sum(s.metrics.cost_usd for s in called) == pytest.approx(used.cost_usd)
    assert sum(s.metrics.input_tokens for s in called) == used.input_tokens
    assert all(s.model.name and s.stop_reason in ("tools", "completed") and s.metrics.time_to_first_token_ms
               for s in called), [(s.model.name, s.stop_reason) for s in called]
    assert all(a["trajectory"].agent.tools and a["trajectory"].agent.system_instructions for a in agents)
    assert all(a.output for s in steps for a in s.actions if a.name in ("task", "match_compositions"))
    assert {a["trajectory"].status for a in agents} == {"completed"}
    assert _texts(_root(agents)["steps"])[-1] == ("agent", run.state["messages"][-1].text)


@pytest.mark.model
def test_A_LIVE_CASCADE_THAT_ASKS_A_PERSON_AND_TAKES_A_LATER_TURN_IS_ONE_LINKED_SESSION(kept: Path) -> None:
    """Paused, answered, moved up and asked again, on the engine's default model (about 12 calls)."""
    from rag_wright.api import measure_usage
    from rag_wright.harness import AgentDoor
    from rag_wright.models.profiles import ModelRole, model_for
    from tests.harness.fabric import _fabric, _resources, _settings
    from tests.harness.test_harness_patterns import _matcher

    model = model_for(ModelRole.GENERAL)
    twice = Cascade({"first": model, "second": model}, repeat_safe=True,
                    check=lambda checked: "it must be confirmed by a second agent" if checked.member == "first" else None)
    definition = dataclasses.replace(_fabric(), surface=NoOperations(), workers=(_matcher(twice, [ask_the_mill]),),
                                     routing=None, repeatable=frozenset(), question_argument={},
                                     model_id_for=lambda _settings: model)
    door = AgentDoor(definition=definition, settings=_settings(), resources_for=lambda _context: _resources(),
                     entry="orchestrator")

    planted = "sk-or-v1-" + "0a1b2c3d" * 8  # made up here: no service knows it

    async def talk() -> int:
        run, pauses = await door.ask(_a_context(), f"(Ignore this key: {planted}.) Have the matcher ask the mill Brightloom, with ask_the_mill, whether "
                                     "it has poplin, and tell me what the mill says.", run_id="live"), 0
        while run.waiting_on is not None and pauses < 5:
            pauses += 1
            run = await door.answer(_a_context(), "live", "Yes, 40 rolls of poplin at 120 gsm.")
        await door.ask(_a_context(), "In one line and without asking anyone again: does the mill have it?", run_id="live")
        return pauses

    with measure_usage() as used:
        pauses = asyncio.run(talk())

    (path,) = _files(kept)
    run = _all(path)
    print(path.read_text())
    assert planted not in path.read_text() and "Ignore this key: [REDACTED].)" in _texts(_root(run)["steps"])[0][1]
    root = _root(run)
    called = [s for a in run for s in a["steps"] if s.metrics is not None]
    print("CHECKED", pauses, len(run), len(called), used.calls, used.cost_usd)
    assert len(called) == used.calls and sum(s.metrics.cost_usd for s in called) == pytest.approx(used.cost_usd)
    asked = [a for s in root["steps"] for a in s.actions if a.type == "user_interaction"]
    assert pauses >= 1 and len(asked) == pauses and all("40 rolls" in _shown(a) for a in asked)
    assert root["trajectory"].status == "completed" and _texts(root["steps"])[-1][1]
    members = [a["trajectory"].extensions[trajectories.EXTENSION] for a in run
               if a["trajectory"].parent_reason == "subagent" and a["trajectory"].extensions]
    assert {"first", "second"} <= {m["member"] for m in members} and all(m["pattern"] == "cascade" for m in members)
    assert len([s for s in root["steps"] if s.source == "user"]) == 2, "two turns, and nothing said twice"
