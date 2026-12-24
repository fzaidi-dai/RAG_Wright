"""PS-116: what a worker's dispatch opens is its own, and is closed however its run ends.

The interpreter library closes an interpreter only when its worker ends normally, and keys it by the run. So a run that
failed, was cancelled or paused left a thread that kept the process from exiting, a program that paused inside a tool
found no tools when it was resumed, and two dispatches of one worker at once shared an interpreter and broke the run.
The sandbox closed at the same moment, so it leaked the same way; run as the whole agent, a worker opened one for each
program and closed none.
"""

from __future__ import annotations

import asyncio
import dataclasses
import subprocess
import sys
import threading
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool
from langgraph.types import interrupt

from rag_wright.harness import (AgentDoor, CodeActing, RunOutcome, SandboxProfile, register_sandbox_backend,
                                register_sandbox_profile, worker_spec)
from tests.harness.fabric import FabricFindings, FabricToolSurface, _a_context, _fabric, _resources, _settings
from tests.harness.sandboxes import FakeSandboxes
from tests.harness.test_harness_code_acting import _call
from tests.harness.test_harness_patterns import _metered

QUICKJS = CodeActing(mode="codeact", timeout_s=2)
REPORT = _call("FabricFindings", {"status": "done", "swatches": []}, "report")


@tool
async def wait(seconds: float) -> str:
    """Wait."""
    await asyncio.sleep(seconds)
    return "waited"


@tool
async def ask() -> str:
    """Ask the person."""
    return str(interrupt({"question": "which?"}))


def _door(model: Any, code: CodeActing = QUICKJS, entry: str = "worker") -> AgentDoor:
    def reader(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("reader", "Reads records.", "You work in code.",
                           [wait, ask, *FabricToolSurface().build(context, resources)], FabricFindings, ledger=ledger,
                           definition=_fabric(), code=code)

    door = AgentDoor(definition=dataclasses.replace(_fabric(), workers=(reader,), routing=None), settings=_settings(),
                     resources_for=lambda _context: _resources(), entry=entry,
                     **({"worker": "reader"} if entry == "worker" else {}))
    door.model = model
    return door


def _interpreters() -> list[threading.Thread]:
    return [thread for thread in threading.enumerate() if thread.name.startswith("quickjs-worker")]


@pytest.fixture(autouse=True)
def none_left() -> Any:
    before = _interpreters()
    yield
    assert [thread for thread in _interpreters() if thread not in before] == []


@pytest.fixture
def sandboxes() -> FakeSandboxes:
    backend = FakeSandboxes(gpu=False)
    register_sandbox_backend("fake", backend)
    register_sandbox_profile(SandboxProfile(name="closes", provider="fake"))
    return backend


SANDBOX = CodeActing(mode="codeact", runtime="sandbox", sandbox="closes")


def _programs(tool_name: str, *programs: str) -> list[AIMessage]:
    return [_call(tool_name, {"code": code}, f"p{number}") for number, code in enumerate(programs)]


async def _cancelled(door: AgentDoor, after_s: float) -> None:
    run = asyncio.create_task(door.ask(_a_context(), "Read them.", run_id="cancelled"))
    await asyncio.sleep(after_s)
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run


def _results(run: Any) -> list[str]:
    return [str(message.content) for message in run.state["messages"]
            if message.type == "tool" and message.name in ("eval", "run_python")]


@pytest.mark.parametrize("streamed", [False, True])
def test_A_FAILED_RUN_LEAVES_NO_INTERPRETER(streamed: bool) -> None:
    door = _door(_metered(tuple(_programs("eval", "1"))))  # then the script runs out, and the model call raises

    with pytest.raises(RuntimeError):
        asyncio.run(door.ask(_a_context(), "Read.", run_id="f", on_event=(lambda _event: None) if streamed else None))


@pytest.mark.parametrize("entry", ["orchestrator", "chat_manager"])
def test_A_FAILED_RUN_LEAVES_NONE_OF_ITS_WORKERS_INTERPRETERS(entry: str) -> None:
    """The worker is dispatched by a tier above it, one that is itself dispatched in the chat manager's case."""
    down = [_call("task", {"description": "Read.", "subagent_type": to}, to) for to in ("orchestrator", "reader")]
    door = _door(_metered((*(down[1:] if entry == "orchestrator" else down), *_programs("eval", "1"))), entry=entry)

    with pytest.raises(RuntimeError):
        asyncio.run(door.ask(_a_context(), "Read.", run_id="nested"))


@pytest.mark.parametrize("program", ["await tools.wait({seconds: 30})", "while (true) {}"])
def test_A_CANCELLED_RUN_LEAVES_NO_INTERPRETER(program: str) -> None:
    asyncio.run(_cancelled(_door(_metered((*_programs("eval", program), REPORT))), 0.5))


def test_A_PAUSED_RUN_HOLDS_NONE_AND_ITS_PROGRAM_FINDS_ITS_TOOLS_WHEN_RESUMED() -> None:
    door = _door(_metered((*_programs("eval", "'answered ' + await tools.ask({})"), REPORT)))

    async def paused_and_answered() -> Any:
        run = await door.ask(_a_context(), "Read them.", run_id="p")
        assert run.outcome is RunOutcome.WAITING_ON_A_PERSON and _interpreters() == []
        return await door.answer(_a_context(), "p", "red")

    run = asyncio.run(paused_and_answered())
    assert run.outcome is RunOutcome.COMPLETE and "<result>answered red</result>" in _results(run)[0]


class TwoAtOnce(BaseChatModel):
    """An orchestrator that dispatches `reader` twice in one turn; each writes two programs, one slower than the other."""

    seen: dict[str, list[str]] = {}

    @property
    def _llm_type(self) -> str:
        return "two-at-once"

    def bind_tools(self, tools: Any, **how: Any) -> Any:
        return self

    def _generate(self, messages: list, stop: Any = None, run_manager: Any = None, **how: Any) -> ChatResult:
        said = str([message.content for message in messages])
        brief = next((name for name in ("QUICK", "SLOW") if f"brief {name}" in said), None)
        returned = [str(m.content) for m in messages if m.type == "tool" and m.name in ("eval", "run_python")]
        if brief is None and any(m.type == "tool" for m in messages):
            reply = AIMessage(content="done.")
        elif brief is None:
            reply = AIMessage(content="", tool_calls=[
                {"name": "task", "args": {"description": f"brief {name}", "subagent_type": "reader"}, "id": name,
                 "type": "tool_call"} for name in ("QUICK", "SLOW")])
        elif len(returned) < 2:
            code = (f"globalThis.mine = '{brief}'; await tools.wait({{seconds: {0.1 if brief == 'QUICK' else 0.6}}})"
                    if not returned else "mine")
            reply = _call("eval", {"code": code}, f"{brief}-{len(returned)}")
        else:
            self.seen[brief] = returned
            reply = _call("FabricFindings", {"status": "done", "swatches": []}, f"{brief}-report")
        return ChatResult(generations=[ChatGeneration(message=reply)])


def test_TWO_DISPATCHES_OF_ONE_WORKER_AT_ONCE_HAVE_AN_INTERPRETER_EACH() -> None:
    model = TwoAtOnce(disable_streaming=True)

    run = asyncio.run(_door(model, entry="orchestrator").ask(_a_context(), "Read them.", run_id="two"))

    assert run.outcome is RunOutcome.COMPLETE
    assert model.seen == {name: ["<result>waited</result>", f"<result>{name}</result>"] for name in ("QUICK", "SLOW")}


def test_A_WORKER_THAT_IS_THE_WHOLE_AGENT_HAS_ONE_SANDBOX_AND_IT_IS_CLOSED(sandboxes: FakeSandboxes) -> None:
    door = _door(_metered((*_programs("run_python", "open('kept.txt', 'w').write('1')", "print(open('kept.txt').read())"),
                           REPORT)), SANDBOX)

    run = asyncio.run(door.ask(_a_context(), "Compute.", run_id="s"))

    assert '"exit_code": 0' in _results(run)[1]
    assert [session.closed for session in sandboxes.started] == [True]


def test_A_FAILED_RUN_LEAVES_NO_SANDBOX(sandboxes: FakeSandboxes) -> None:
    with pytest.raises(RuntimeError):
        asyncio.run(_door(_metered(tuple(_programs("run_python", "1"))), SANDBOX).ask(_a_context(), "Go.", run_id="sf"))

    assert [session.closed for session in sandboxes.started] == [True]


def test_A_CANCELLED_RUN_LEAVES_NO_SANDBOX(sandboxes: FakeSandboxes) -> None:
    program = "import time; time.sleep(3)"
    asyncio.run(_cancelled(_door(_metered((*_programs("run_python", program), REPORT)), SANDBOX), 0.5))

    assert [session.closed for session in sandboxes.started] == [True]


class SlowToStart(FakeSandboxes):
    async def start(self, *args: Any, **how: Any) -> Any:
        if self.refuses:
            self.refuses -= 1
            raise OSError("no capacity")
        await asyncio.sleep(0.6)
        return await super().start(*args, **how)

    refuses = 0


@pytest.fixture
def slow_sandboxes(sandboxes: FakeSandboxes) -> SlowToStart:
    backend = SlowToStart(gpu=False)
    register_sandbox_backend("fake", backend)
    return backend


def test_A_RUN_CANCELLED_WHILE_ITS_SANDBOX_STARTS_LEAVES_NONE(slow_sandboxes: SlowToStart) -> None:
    """The provider has begun it by then, and it is paid for."""
    asyncio.run(_cancelled(_door(_metered((*_programs("run_python", "1"), REPORT)), SANDBOX), 0.3))

    assert [session.closed for session in slow_sandboxes.started] == [True]


def test_TWO_PROGRAMS_IN_ONE_TURN_SHARE_THE_SANDBOX(slow_sandboxes: SlowToStart) -> None:
    both = AIMessage(content="", tool_calls=[call for program in _programs("run_python", "print(1)", "print(2)")
                                             for call in program.tool_calls])

    run = asyncio.run(_door(_metered((both, REPORT)), SANDBOX).ask(_a_context(), "Go.", run_id="both"))

    assert all('"exit_code": 0' in result for result in _results(run)) and len(_results(run)) == 2
    assert [session.closed for session in slow_sandboxes.started] == [True]


def test_A_SANDBOX_THAT_DID_NOT_START_IS_TRIED_AGAIN(slow_sandboxes: SlowToStart) -> None:
    from rag_wright.api import sandbox_profile
    from rag_wright.harness.sandbox import SandboxedPython

    slow_sandboxes.refuses = 1
    python = SandboxedPython(sandbox_profile("closes"), worker="reader")

    async def twice() -> dict:
        with pytest.raises(OSError, match="no capacity"):
            await python.run("1", run="r", dispatch="d")
        result = await python.run("print('ran')", run="r", dispatch="d")
        await python.close(run="r", dispatch="d")
        return result

    assert asyncio.run(twice())["stdout"] == "ran\n"


def test_WHAT_CANNOT_BE_CLOSED_NEVER_FAILS_THE_RUN_NOR_KEEPS_THE_REST_OPEN() -> None:
    from rag_wright.harness.opened import _OPENED, closing_what_it_opened, opened

    closed: list[str] = []

    async def fails() -> None:
        raise OSError("gone")

    async def closes() -> None:
        closed.append("second")

    async def run() -> None:
        async with closing_what_it_opened("run"):
            opened("run", fails)
            opened("run", closes)
            opened("another run", closes)  # nobody is running it, so nothing is held for it

    asyncio.run(run())
    assert closed == ["second"] and _OPENED == {}


def test_THE_PROCESS_EXITS_AFTER_A_FAILED_RUN() -> None:
    script = """
import asyncio
from tests.harness.test_harness_run_closes import _a_context, _door, _metered, _programs
try:
    asyncio.run(_door(_metered(tuple(_programs("eval", "1")))).ask(_a_context(), "Read.", run_id="f"))
except RuntimeError:
    print("failed as scripted")
"""
    ended = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=40, check=False)

    assert (ended.returncode, ended.stdout.strip()) == (0, "failed as scripted"), ended.stderr[-500:]
