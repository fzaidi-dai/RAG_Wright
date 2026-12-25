"""What a run's workers opened, closed however the run ends.

A worker's interpreter and its sandbox belong to one dispatch, and its middleware closes them when the dispatch ends.
A dispatch that fails, is cancelled or pauses for a person never reaches that hook. So whatever is opened is also told
to its run (`opened`), and the run closes what is left (`closing_what_it_opened`): the interpreter's thread would keep
the process from exiting, and a sandbox is paid for until its provider ends it.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from typing import Any

logger = logging.getLogger(__name__)

Close = Callable[[], Awaitable[None]]

#: What each run being worked on has opened, by its thread.
_OPENED: dict[str, list[Close]] = {}


def dispatch_of(config: Any) -> tuple[str, str]:
    """The run (its thread) and this dispatch of the worker: the worker graph's own namespace, the same for every
    node inside one dispatch and different for the next; empty when the worker is the whole agent."""
    configurable = (config or {}).get("configurable", {})
    return str(configurable.get("thread_id", "")), str(configurable.get("checkpoint_ns", "")).rpartition("|")[0]


_ATTEMPT: ContextVar[str] = ContextVar("rag_wright_attempt", default="")


@contextmanager
def as_attempt(number: int) -> Iterator[None]:
    """What runs inside is attempt `number` of several at one task, which must not see each other's work."""
    held = _ATTEMPT.set(f"#{number}")
    try:
        yield
    finally:
        _ATTEMPT.reset(held)


def this_attempt() -> str:
    """What sets this attempt's records apart from the others', `#2` say; empty when it is the only one."""
    return _ATTEMPT.get()


def opened(run: str, close: Close) -> None:
    """Have `close` called when `run` ends. It may be closed already by then. An agent invoked past the harness's own
    way in (`rag_wright.harness.runs`) has no such end, and relies on its worker's."""
    if run in _OPENED:
        _OPENED[run].append(close)


@asynccontextmanager
async def closing_what_it_opened(run: str) -> AsyncIterator[None]:
    _OPENED[run] = []
    try:
        yield
    finally:
        # Shielded: a second cancellation must not leave the rest open.
        await asyncio.shield(_close_all(_OPENED.pop(run, [])))


async def _close_all(closes: list[Close]) -> None:
    for failed in await asyncio.gather(*(close() for close in closes), return_exceptions=True):
        if failed is not None:
            logger.warning("harness_close_failed", exc_info=failed)
