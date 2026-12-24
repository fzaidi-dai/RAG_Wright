"""PS-116 to PS-118 on a real provider: a sandbox is closed however its run ends, and its files outlive a question.

Three runs with a scripted model, so the only spend is Modal's: one asks the person between writing a file and reading it
back, one is cancelled while its sandbox starts, one fails. The same check runs on the local stand-in with the rest of
the suite; on Modal it is opt-in:

    uv run --env-file .env pytest -s -m sandbox tests/harness/test_harness_sandbox_closes_live.py
"""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any

import pytest

from rag_wright.harness import (CodeActing, RunOutcome, SandboxProfile, SnapshotGone, register_sandbox_backend,
                                register_sandbox_profile)
from rag_wright.sandboxes import sandbox_profile
from tests.harness.fabric import _a_context
from tests.harness.modal_account import require_the_env_account
from tests.harness.sandboxes import FakeSandboxes
from tests.harness.test_harness_patterns import _metered
from tests.harness.test_harness_run_closes import REPORT, _door, _programs, _results

#: No run here needs more: two for the one that asks, one for each of the others.
SANDBOXES = 4


class Watched:
    """A backend that says when it is asked for a sandbox, keeps what it started, and refuses one too many."""

    def __init__(self, backend: Any) -> None:
        self.backend, self.capabilities = backend, backend.capabilities
        self.asked = asyncio.Event()
        self.sessions: list[Any] = []
        self.count = 0

    async def start(self, *args: Any, **how: Any) -> Any:
        self.count += 1
        if self.count > SANDBOXES:
            raise RuntimeError(f"more than {SANDBOXES} sandboxes asked for")
        self.asked.set()
        began = time.monotonic()
        session = await self.backend.start(*args, **how)
        self.sessions.append(session)
        print(f"[sandbox] {self.count}/{SANDBOXES} started in {time.monotonic() - began:.1f}s, "
              f"{'from a snapshot' if how.get('restore') else 'fresh'}", flush=True)
        return session


async def _running(provider: str, sessions: list[Any]) -> int:
    if provider == "fake":
        return sum(not session.closed for session in sessions)
    for _ in range(20):  # Modal takes a moment to end one
        left = [session for session in sessions if await session._sandbox.poll.aio() is None]
        if not left:
            return 0
        await asyncio.sleep(1)
    return len(left)


async def _check(provider: str, backend: Any, *, no_such_snapshot: str) -> None:
    watched = Watched(backend)
    register_sandbox_backend(f"watched-{provider}", watched)
    name = f"closes-{provider}"
    register_sandbox_profile(SandboxProfile(name=name, provider=f"watched-{provider}", cpu=0.125, memory_mb=256,
                                            timeout_s=120, idle_timeout_s=60, program_timeout_s=30,
                                            keep_across_pause=True))
    code = CodeActing(mode="codeact", runtime="sandbox", sandbox=name)
    ran = uuid.uuid4().hex[:8]

    with pytest.raises(SnapshotGone):  # and starts nothing
        await backend.start(sandbox_profile(name), tags={"run": ran}, restore=no_such_snapshot)
    print("[check] 0/3 a snapshot it does not have is said to be gone", flush=True)

    door = _door(_metered((*_programs("run_python", "open('state.txt', 'w').write('kept')",
                                      "from tools import ask\nprint('answered', ask())",
                                      "print(open('state.txt').read())"), REPORT)), code)
    run = await door.ask(_a_context(), "Go.", run_id=f"asks-{ran}")
    assert run.outcome is RunOutcome.WAITING_ON_A_PERSON
    assert await _running(provider, watched.sessions) == 0, "a paused run holds none"
    run = await door.answer(_a_context(), f"asks-{ran}", "red")
    assert run.outcome is RunOutcome.COMPLETE
    assert "answered red" in _results(run)[1] and "kept" in _results(run)[2], _results(run)
    print("[check] 1/3 asked, answered, and read its file back", flush=True)

    watched.asked.clear()
    door = _door(_metered((*_programs("run_python", "1"), REPORT)), code)
    cancelled = asyncio.create_task(door.ask(_a_context(), "Go.", run_id=f"cancelled-{ran}"))
    await watched.asked.wait()
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    assert len(watched.sessions) == 3 and await _running(provider, watched.sessions) == 0
    print("[check] 2/3 cancelled while its sandbox started, and closed it", flush=True)

    with pytest.raises(RuntimeError):  # the script runs out, so the model call raises
        await _door(_metered(tuple(_programs("run_python", "1"))), code).ask(_a_context(), "Go.", run_id=f"failed-{ran}")
    assert len(watched.sessions) == SANDBOXES and await _running(provider, watched.sessions) == 0
    print(f"[check] 3/3 failed, and closed it; {SANDBOXES} started, none running", flush=True)


def test_ON_THE_STAND_IN() -> None:
    asyncio.run(_check("fake", FakeSandboxes(gpu=False), no_such_snapshot="/no/such/snapshot"))


@pytest.mark.sandbox
def test_ON_MODAL() -> None:
    require_the_env_account()
    from rag_wright.sandboxes.modal import ModalSandboxes

    asyncio.run(_check("modal", ModalSandboxes(max_concurrent=1), no_such_snapshot="im-0000000000000000000000"))


@pytest.mark.sandbox
def test_ON_MODAL_A_SANDBOX_THAT_COULD_NOT_BE_SET_UP_IS_ENDED(monkeypatch: pytest.MonkeyPatch) -> None:
    """One sandbox: Modal makes it and tags it, and making its folders fails here."""
    require_the_env_account()
    from rag_wright.sandboxes.modal import ModalSandboxes, ModalSession

    made: list[ModalSession] = []

    async def fails(self: ModalSession, *_args: Any, **_how: Any) -> None:
        assert await self._sandbox.poll.aio() is None, "it is running"
        made.append(self)
        raise ConnectionError("no folders")

    monkeypatch.setattr(ModalSession, "run", fails)

    async def start() -> None:
        profile = SandboxProfile(name="closes-setup", cpu=0.125, memory_mb=256, timeout_s=120, idle_timeout_s=60)
        with pytest.raises(ConnectionError):
            await ModalSandboxes(max_concurrent=1).start(profile, tags={"run": uuid.uuid4().hex[:8]})
        assert len(made) == 1 and await _running("modal", made) == 0
        print("[check] its setting up failed, and it was ended", flush=True)

    asyncio.run(start())
