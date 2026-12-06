"""Whether a run is still going, and how the last attempt ended.

**A run's stored state cannot say whether it is alive** (`runs.RunOutcome`): after a run is cut off its checkpoint
still shows a next step. So liveness is its own record, kept by whoever runs the run: `begin` when a call starts
working on it, `beat` while it works, `end` when it stops, with the error when it failed.

Two registries with one contract. `InMemoryRuns` is one process's. `ValkeyRuns` is shared by every process that
points at the same Valkey (or any server speaking its protocol), so a run started by one server reads as running
from another; its running mark is a key with a time to live that the heartbeat renews, so a process that died
mid-run leaves a mark that expires rather than a run that reads as running forever.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

#: How long a failure stays readable after the run ended.
FAILURE_KEPT_S = 24 * 3600


@dataclass(frozen=True, slots=True)
class Live:
    """A run's liveness: whether a call is working on it now, and the error its last attempt ended with."""

    running: bool
    error: str | None = None


@runtime_checkable
class RunRegistry(Protocol):
    """Where liveness is kept. Keys are opaque strings (a run's thread)."""

    #: Seconds between heartbeats a working call must keep to.
    beat_every_s: float

    async def begin(self, key: str) -> bool:
        """Mark the run running and clear its last error; `False` (and nothing changed) when it already is."""
        ...

    async def beat(self, key: str) -> None:
        """Keep the running mark alive."""
        ...

    async def end(self, key: str, error: str | None = None) -> None:
        """Clear the running mark, keeping `error` when the attempt failed."""
        ...

    async def live(self, key: str) -> Live:
        ...


class InMemoryRuns:
    """One process's registry. A process that dies takes it along, which is the honest answer for one process."""

    beat_every_s = 30.0

    def __init__(self) -> None:
        self._running: set[str] = set()
        self._failed: dict[str, tuple[str, float]] = {}

    async def begin(self, key: str) -> bool:
        if key in self._running:
            return False
        self._running.add(key)
        self._failed.pop(key, None)
        return True

    async def beat(self, key: str) -> None:
        return None

    async def end(self, key: str, error: str | None = None) -> None:
        self._running.discard(key)
        if error is not None:
            self._failed[key] = (error, time.monotonic() + FAILURE_KEPT_S)

    async def live(self, key: str) -> Live:
        failed = self._failed.get(key)
        if failed is not None and failed[1] < time.monotonic():
            self._failed.pop(key, None)
            failed = None
        return Live(running=key in self._running, error=failed[0] if failed else None)


class ValkeyRuns:
    """A registry shared through Valkey (or Redis; the protocol is the same), for servers in several processes.

    `url` is a `redis://host:port/db` URL. `ttl_s` is how long a running mark outlives its last heartbeat; the
    heartbeat comes every third of it.
    """

    def __init__(self, url: str, *, prefix: str = "rag_wright:runs", ttl_s: int = 60) -> None:
        from redis.asyncio import Redis

        self._client = Redis.from_url(url, decode_responses=True)
        self._prefix, self._ttl_s = prefix, ttl_s
        self.beat_every_s = ttl_s / 3

    def _running(self, key: str) -> str:
        return f"{self._prefix}:running:{key}"

    def _failed(self, key: str) -> str:
        return f"{self._prefix}:failed:{key}"

    async def begin(self, key: str) -> bool:
        if not await self._client.set(self._running(key), "1", nx=True, ex=self._ttl_s):
            return False
        await self._client.delete(self._failed(key))
        return True

    async def beat(self, key: str) -> None:
        await self._client.expire(self._running(key), self._ttl_s)

    async def end(self, key: str, error: str | None = None) -> None:
        async with self._client.pipeline(transaction=True) as pipe:
            pipe.delete(self._running(key))
            if error is not None:
                pipe.set(self._failed(key), error, ex=FAILURE_KEPT_S)
            await pipe.execute()

    async def live(self, key: str) -> Live:
        running, error = await self._client.mget(self._running(key), self._failed(key))
        return Live(running=running is not None, error=error)
