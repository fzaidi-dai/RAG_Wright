"""PS-117: what a run had before it asked the person is there after they answer, through `AgentDoor`.

The door builds the agent anew for each call, and two things lived only in the agent: the id of the snapshot a
`keep_across_pause` sandbox left, and, when the product gave no store, every large result held by reference. And a Python
program whose tool asked the person was told the tool failed, where a QuickJS one pauses the run.
"""

from __future__ import annotations

import asyncio
import dataclasses
import gc
import json
import shutil
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from rag_wright.harness import (AgentDoor, CodeActing, RunOutcome, SandboxProfile, SnapshotGone, aforget_held, forget_held,
                                register_sandbox_backend, register_sandbox_profile, thread_for, worker_spec)
from rag_wright.harness.handover import store_for_holding
from tests.harness.fabric import FabricFindings, FabricToolSurface, _a_context, _fabric, _resources, _settings
from tests.harness.sandboxes import FakeSandboxes
from tests.harness.test_harness_patterns import _metered
from tests.harness.test_harness_run_closes import REPORT, _call, _door, _programs, _results

KEEPS = CodeActing(mode="codeact", runtime="sandbox", sandbox="keeps")
WRITE, READ = "open('state.txt', 'w').write('kept')", "print(open('state.txt').read())"
ASK = "from tools import ask\nprint('answered', ask())"


@pytest.fixture
def sandboxes() -> FakeSandboxes:
    backend = FakeSandboxes(gpu=False)
    register_sandbox_backend("fake", backend)
    register_sandbox_profile(SandboxProfile(name="keeps", provider="fake", keep_across_pause=True))
    return backend


def _asked_between() -> Any:
    """The worker writes a file, the orchestrator asks the person, and the worker, dispatched again, reads the file."""
    def dispatch(ident: str) -> AIMessage:
        return _call("task", {"description": ident, "subagent_type": "reader"}, ident)

    (write, read) = _programs("run_python", WRITE, READ)
    return _metered((dispatch("first"), write, REPORT, _call("ask_the_user", {"question": "which?"}, "q"),
                     dispatch("second"), read, REPORT, AIMessage(content="done.")))


def _asked_and_answered(door: AgentDoor, *answers: str, answering: AgentDoor | None = None) -> Any:
    async def run() -> Any:
        result = await door.ask(_a_context(), "Go.", run_id="r")
        for answer in answers:
            assert result.outcome is RunOutcome.WAITING_ON_A_PERSON
            result = await (answering or door).answer(_a_context(), "r", answer)
        return result

    result = asyncio.run(run())
    assert result.outcome is RunOutcome.COMPLETE
    return result


@pytest.mark.parametrize("store", [None, InMemoryStore()])
def test_A_FILE_WRITTEN_BEFORE_THE_QUESTION_IS_THERE_AFTER_THE_ANSWER(sandboxes: FakeSandboxes, store: Any) -> None:
    door = _door(_asked_between(), KEEPS, entry="orchestrator")
    door.store = store

    _asked_and_answered(door, "red")

    assert sandboxes.restored == [None, sandboxes.snapshots[0]] and all(s.closed for s in sandboxes.started)


def test_AND_WHEN_ANOTHER_SERVER_ANSWERS(sandboxes: FakeSandboxes) -> None:
    """Two doors sharing a checkpointer and a store, as two processes would share durable ones."""
    here = _door(_asked_between(), KEEPS, entry="orchestrator")
    there = _door(here.model, KEEPS, entry="orchestrator")
    here.store = there.store = store = InMemoryStore()
    there.checkpointer = here.checkpointer

    _asked_and_answered(here, "red", answering=there)

    assert sandboxes.restored == [None, sandboxes.snapshots[0]]
    thread = thread_for(_a_context(), "r")
    assert forget_held(store, thread) == 0 and store.search(("rag_wright",)) == [], "forgotten with the run's thread"


def test_THE_ASYNC_WAY_FORGETS_IT_TOO(sandboxes: FakeSandboxes) -> None:
    door = _door(_metered((*_programs("run_python", WRITE), REPORT)), KEEPS)
    door.store = store = InMemoryStore()
    _asked_and_answered(door)
    assert store.search(("rag_wright",))

    asyncio.run(aforget_held(store, thread_for(_a_context(), "r")))
    assert store.search(("rag_wright",)) == []


def test_ONE_RUNS_FILES_ARE_NOT_ANOTHERS(sandboxes: FakeSandboxes) -> None:
    door = _door(_metered((*_programs("run_python", WRITE), REPORT) * 2), KEEPS)
    door.store = InMemoryStore()

    for run in ("one", "two"):
        asyncio.run(door.ask(_a_context(), "Go.", run_id=run))

    assert sandboxes.restored == [None, None]


def test_A_PYTHON_PROGRAM_MAY_ASK_THE_PERSON_AND_GOES_ON_WITH_EACH_ANSWER(sandboxes: FakeSandboxes) -> None:
    """It ends at the question, even inside a `try` that catches everything, and runs again from its start."""
    asks = """
import sys
from tools import ask
try:
    first = ask()
    second = ask()
except BaseException:
    open('state.txt', 'w').write('went on')
print('answered', first, second)
"""
    door = _door(_metered((*_programs("run_python", WRITE, asks, READ), REPORT)), KEEPS)

    run = _asked_and_answered(door, "red", "blue")

    written, answered, read = _results(run)
    assert "answered red blue" in answered and "kept" in read and '"exit_code": 0' in written
    assert all(session.closed for session in sandboxes.started)


class ReadsWhatItWasShown(BaseChatModel):
    """An orchestrator whose worker reports something large; it asks the person, then reads from that report."""

    read: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "reads"

    def bind_tools(self, tools: Any, **how: Any) -> Any:
        return self

    def _generate(self, messages: list, stop: Any = None, run_manager: Any = None, **how: Any) -> ChatResult:
        returned = [message for message in messages if message.type == "tool"]
        if messages[-1].content == "brief":
            reply = _call("FabricFindings", {"status": "done", "swatches": [f"swatch {n} " + "y" * 60
                                                                            for n in range(200)]}, "report")
        elif not returned:
            reply = _call("task", {"description": "brief", "subagent_type": "reader"}, "t")
        elif returned[-1].name == "task":
            reply = _call("ask_the_user", {"question": "which?"}, "q")
        elif returned[-1].name == "ask_the_user":
            held = json.loads(returned[0].content)["swatches"]["$ref"]
            reply = _call("read_result", {"reference": f"{held}[3]"}, "rr")
        else:
            self.read.append(returned[-1].content)
            reply = AIMessage(content="done.")
        return ChatResult(generations=[ChatGeneration(message=reply)])


def test_A_LARGE_RESULT_IS_STILL_HELD_AFTER_THE_ANSWER_WITH_NO_STORE_GIVEN() -> None:
    def reader(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("reader", "Reads.", "Read.", FabricToolSurface().build(context, resources), FabricFindings,
                           ledger=ledger, definition=_fabric())

    model = ReadsWhatItWasShown(disable_streaming=True)
    door = AgentDoor(definition=dataclasses.replace(_fabric(), workers=(reader,), routing=None), settings=_settings(),
                     resources_for=lambda _context: _resources(), entry="orchestrator", model=model)

    _asked_and_answered(door, "red")

    assert model.read == ['"swatch 3 ' + "y" * 60 + '"']


def test_AN_IN_MEMORY_STORE_LASTS_AS_LONG_AS_ITS_CHECKPOINTER() -> None:
    saver, other = InMemorySaver(), InMemorySaver()
    held = store_for_holding(_fabric(), None, saver)

    assert store_for_holding(_fabric(), None, saver) is held
    assert store_for_holding(_fabric(), None, other) is not held
    assert store_for_holding(_fabric(), None, None) is not store_for_holding(_fabric(), None, None)

    from rag_wright.harness.handover import _STORES

    kept = len(_STORES)
    del saver, held
    gc.collect()
    assert len(_STORES) == kept - 1


@pytest.mark.parametrize("store", [None, "given"])
def test_A_SNAPSHOT_THE_PROVIDER_NO_LONGER_HAS_COSTS_THE_FILES_AND_NOT_THE_RUN(sandboxes: FakeSandboxes,
                                                                             store: Any) -> None:
    """Providers keep a snapshot for a while (Modal for 30 days), and a run on a durable store may be resumed later. The
    worker starts afresh and its first program's result says so."""
    look = "import os\nprint(os.path.exists('state.txt'))"
    door = _door(_metered((*_programs("run_python", WRITE, ASK, look, look), REPORT)), KEEPS)
    door.store = InMemoryStore() if store else None

    async def run() -> Any:
        assert (await door.ask(_a_context(), "Go.", run_id="r")).outcome is RunOutcome.WAITING_ON_A_PERSON
        for snapshot in sandboxes.snapshots:
            shutil.rmtree(snapshot)
        return await door.answer(_a_context(), "r", "red")

    result = asyncio.run(run())

    assert result.outcome is RunOutcome.COMPLETE
    _written, answered, first, second = _results(result)
    assert "answered red" in answered and "files_lost" in answered
    assert "False" in first and "files_lost" not in first + second, "said once"


@pytest.mark.parametrize(("restore", "raised"), [("gone", SnapshotGone), (None, None)])
@pytest.mark.parametrize("provider", ["modal", "daytona"])
def test_EACH_PROVIDER_SAYS_A_SNAPSHOT_IS_GONE_AND_NOTHING_ELSE_IS(provider: str, restore: str | None, raised: Any,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    """The provider's own not-found error, from its real SDK, with its one call stubbed."""
    async def missing(*_args: Any, **_how: Any) -> Any:
        raise not_found("no such thing")

    if provider == "modal":
        import modal

        from rag_wright.sandboxes.modal import ModalSandboxes

        not_found = modal.exception.NotFoundError
        backend: Any = ModalSandboxes(max_concurrent=1)
        backend._app = object()
        monkeypatch.setattr(modal.Image, "from_id", lambda _id: object())
        monkeypatch.setattr(modal.Sandbox, "create", SimpleNamespace(aio=missing))
    else:
        import daytona
        from daytona.v0 import DaytonaNotFoundError

        from rag_wright.sandboxes.daytona import DaytonaSandboxes

        not_found = DaytonaNotFoundError
        backend = DaytonaSandboxes(max_concurrent=1)
        monkeypatch.setattr(daytona, "AsyncDaytona", lambda: SimpleNamespace(v0=SimpleNamespace(create=missing)))

    async def start_twice() -> None:
        for _ in range(2):  # the one slot is given back each time
            with pytest.raises(raised or not_found):
                await asyncio.wait_for(backend.start(SandboxProfile(name="p", provider=provider), tags={},
                                                     restore=restore), 10)

    asyncio.run(start_twice())
