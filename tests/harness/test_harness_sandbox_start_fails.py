"""PS-118: a sandbox whose setting up fails after the provider made it is ended, not left running and billed.

Both backends with their provider's calls stubbed: the sandbox exists, and a step after that fails, hangs until the start
is cancelled, or fails with ending it failing too.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from rag_wright.harness import SandboxProfile


class Provider:
    """One provider's sandbox, as its backend sees it: `step` is the call that does not succeed."""

    def __init__(self, name: str, step: str, how: str, monkeypatch: pytest.MonkeyPatch) -> None:
        self.step, self.how = step, how
        self.ended = 0
        self.reached, self.ending = asyncio.Event(), asyncio.Event()
        if name == "modal":
            import modal

            from rag_wright.sandboxes.modal import ModalSandboxes

            sandbox = SimpleNamespace(set_tags=_aio(self._does("tags")), exec=_aio(self._does("folders")),
                                      terminate=_aio(self._end))
            monkeypatch.setattr(modal.Sandbox, "create", _aio(_giving(sandbox)))
            self.backend: Any = ModalSandboxes(max_concurrent=1)
            self.backend._app = object()
        else:
            import daytona

            from rag_wright.sandboxes.daytona import DaytonaSandboxes

            sandbox = SimpleNamespace(process=SimpleNamespace(exec=self._does("folders"),
                                                              create_session=self._does("folders")))
            client = SimpleNamespace(create=_giving(sandbox), delete=self._end)
            monkeypatch.setattr(daytona, "AsyncDaytona", lambda: SimpleNamespace(v0=client))
            self.backend = DaytonaSandboxes(max_concurrent=1)

    def _does(self, step: str) -> Any:
        async def call(*_args: Any, **_how: Any) -> None:
            if step == self.step:
                self.reached.set()
                if self.how == "hangs":
                    await asyncio.sleep(60)
                raise ConnectionError(f"{step} failed")

        return call

    async def _end(self, *_args: Any, **_how: Any) -> None:
        self.ending.set()
        await asyncio.sleep(0.05)
        self.ended += 1
        if self.how == "fails twice":
            raise RuntimeError("could not end it")


def test_ENDING_IT_GOES_ON_WHEN_THE_START_IS_CANCELLED_AGAIN(monkeypatch: pytest.MonkeyPatch) -> None:
    async def starts() -> None:
        provider = Provider("modal", "tags", "hangs", monkeypatch)
        starting = asyncio.create_task(provider.backend.start(SandboxProfile(name="p"), tags={}))
        for reached in (provider.reached, provider.ending):
            await asyncio.wait_for(reached.wait(), 5)
            starting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await starting
        await asyncio.wait_for(provider.backend._slots.acquire(), 5)  # given back once it is ended
        assert provider.ended == 1

    asyncio.run(starts())


def _aio(call: Any) -> Any:
    return SimpleNamespace(aio=call)


def _giving(value: Any) -> Any:
    async def give(*_args: Any, **_how: Any) -> Any:
        return value

    return give


@pytest.mark.parametrize("how", ["fails", "hangs", "fails twice"])
@pytest.mark.parametrize(("name", "step"), [("modal", "tags"), ("modal", "folders"), ("daytona", "folders")])
def test_A_SANDBOX_THAT_COULD_NOT_BE_SET_UP_IS_ENDED(name: str, step: str, how: str,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    async def starts() -> None:
        provider = Provider(name, step, how, monkeypatch)
        for attempt in (1, 2):  # the second would wait for ever had the first kept the one slot
            provider.reached.clear()
            starting = asyncio.create_task(provider.backend.start(SandboxProfile(name="p", provider=name), tags={}))
            await asyncio.wait_for(provider.reached.wait(), 5)
            if how == "hangs":
                starting.cancel()
            with pytest.raises(asyncio.CancelledError if how == "hangs" else ConnectionError):
                await starting
            assert provider.ended == attempt

    asyncio.run(starts())
