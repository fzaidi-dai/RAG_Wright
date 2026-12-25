"""A worker's `run_python`: its programs run in one sandbox of a named profile per dispatch (ADR-0161).

The profiles, the providers and the output stores are the engine's (`rag_wright.sandboxes`, reached through
`rag_wright.api`); this is what the harness adds -- one sandbox per worker dispatch, tagged with the run, closed when
the dispatch ends (snapshotted first when the profile keeps state across a person's answer), its outputs given to the
worker as where they now are, and its seconds counted as the run's.

**The Python tool bridge.** A program calls the worker's tools by importing them from `tools`, a module the harness
writes beside it. A call is one marked line on the program's standard output; the host runs the tool -- through the
worker's own tool middleware, under the run's scope, recorded and counted -- and writes the result to the program's
standard input. It needs no network and no secret in the sandbox, and any provider that runs a process can carry it.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import partial
from typing import Any

from langgraph.errors import GraphBubbleUp

from rag_wright.api import (OUTPUTS, WORK, BucketMount, HostCopy, SandboxProfile, SnapshotGone, output_store,
                            record_sandbox_seconds, sandbox_backend)
from rag_wright.harness.budget import WhatTheRunSpent
from rag_wright.harness.handover import snapshot_namespace
from rag_wright.harness.opened import opened, this_attempt

#: How much of a program's output the model is shown.
SHOWN_CHARS = 4000

#: What the first program of a sandbox is told when the files kept for it are gone.
FILES_LOST = ("the files earlier programs of this run kept are gone, so this sandbox began empty; make again what you "
              "still need")

#: What starts a line the `tools` module writes to ask for a call.
MARK = "\x1erw-tool "

#: A worker's tools as the bridge calls them: name to `(arguments) -> value`.
Tools = dict[str, Callable[[dict[str, Any]], Awaitable[Any]]]

TOOLS_MODULE = """\"\"\"The worker's tools. Each call runs on the host, as the worker's own call, and returns its value.\"\"\"
import json, os, sys

NAMES = {names!r}
_MARK = {mark!r}


class ToolError(Exception):
    \"\"\"A tool call the host refused or that failed.\"\"\"


def call(name, **args):
    sys.stdout.flush()
    sys.__stdout__.write(_MARK + json.dumps({{"tool": name, "args": args}}, default=str) + "\\n")
    sys.__stdout__.flush()
    reply = json.loads(sys.stdin.readline() or '{{"error": "the host did not answer"}}')
    if "paused" in reply:
        os._exit(0)  # the run waits on a person, and runs this program again with the answer
    if "error" in reply:
        raise ToolError(reply["error"])
    return reply["value"]


def __getattr__(name):
    if name not in NAMES:
        raise AttributeError(f"no tool {{name!r}}; the tools are {{sorted(NAMES)}}")
    return lambda **args: call(name, **args)
"""


@dataclass
class _Open:
    session: Any
    store: Any = None
    copied: set[str] = field(default_factory=set)
    programs: int = 0
    #: The snapshot it was to start from is gone, and no program has been told.
    files_lost: bool = False


class SandboxedPython:
    """A worker's `run_python` tool and the dispatch-scoped sandbox behind it.

    The sandbox is opened by the dispatch's first program and closed by `close`, which the worker's middleware calls
    when the dispatch ends, or by its run when the dispatch did not end (`rag_wright.harness.opened`). Keyed by the
    dispatch, so two dispatches of one worker running side by side never share a sandbox, and a run never shares one with
    another run.
    """

    def __init__(self, profile: SandboxProfile, *, worker: str, spent: Any = None) -> None:
        self.profile, self.worker = profile, worker
        #: The run's tally, which outlives the agent (`AgentDoor`).
        self.spent = spent if spent is not None else WhatTheRunSpent()
        self._open: dict[tuple[str, str], asyncio.Task[_Open]] = {}

    async def run(self, code: str, *, run: str, dispatch: str, tools: Tools | None = None,
                  calls: int = 50, store: Any = None) -> dict[str, Any]:
        """Run `code`; while it runs, answer its calls to `tools`, at most `calls` of them. `store` is the run's, where a
        snapshot is named for the agent that resumes it, on this server or another."""
        box = await self._session(run, dispatch, store)
        box.programs += 1
        path = f"{WORK}/program_{box.programs}.py"
        if tools is not None:
            await box.session.put(f"{WORK}/tools.py", TOOLS_MODULE.format(names=sorted(tools), mark=MARK).encode())
        await box.session.put(path, code.encode())
        pauses: list[GraphBubbleUp] = []
        began = time.monotonic()
        try:
            result = await box.session.run(["python", path], timeout_s=self.profile.program_timeout_s,
                                           answer=_answering(tools, calls, pauses) if tools is not None else None)
        finally:
            seconds = time.monotonic() - began
            record_sandbox_seconds(seconds)  # the call's meter (ADR-0162), beside the run's tally
            self.spent.of(run).of(self.worker).sandbox_seconds += seconds
        if pauses:
            raise pauses[0]
        lost, box.files_lost = box.files_lost, False
        return {**({"files_lost": FILES_LOST} if lost else {}),
                "exit_code": result.exit_code, "timed_out": result.timed_out,
                "stdout": result.stdout[-SHOWN_CHARS:], "stderr": result.stderr[-SHOWN_CHARS // 2:],
                "outputs": await self._outputs(box, run)}

    async def close(self, *, run: str, dispatch: str) -> None:
        starting = self._open.pop((run, dispatch), None)
        if starting is None:
            return
        box = await starting
        try:
            if self.profile.keep_across_pause:
                await self._keep(run, box.store, await box.session.snapshot())
        finally:
            await box.session.close()

    def _place(self) -> str:
        """What a snapshot is kept under: the worker, and in a vote the attempt."""
        return self.worker + this_attempt()

    async def _keep(self, run: str, store: Any, snapshot: str) -> None:
        if store is None:
            self.spent.of(run).snapshots[self._place()] = snapshot
        else:
            # In a thread, as held results are: a product's store may be a synchronous one.
            await asyncio.to_thread(store.put, snapshot_namespace(run), self._place(), {"snapshot": snapshot}, index=False)

    async def _kept(self, run: str, store: Any) -> str | None:
        if store is None:
            return self.spent.of(run).snapshots.get(self._place())
        kept = await asyncio.to_thread(store.get, snapshot_namespace(run), self._place())
        return kept and kept.value["snapshot"]

    async def _session(self, run: str, dispatch: str, store: Any) -> _Open:
        """The dispatch's sandbox, started by its first program. Held from the moment it is asked for, and shielded: the
        provider goes on starting one whose program was cancelled, and the turn's next program is to share it."""
        key = (run, dispatch)
        if key not in self._open:
            self._open[key] = asyncio.create_task(self._start(run, dispatch, store))
            opened(run, partial(self.close, run=run, dispatch=dispatch))
        return await asyncio.shield(self._open[key])

    async def _start(self, run: str, dispatch: str, store: Any) -> _Open:
        tags = {"run": run[:63], "worker": self.worker, "profile": self.profile.name}
        try:
            restore = await self._kept(run, store) if self.profile.keep_across_pause else None
            start = partial(sandbox_backend(self.profile.provider).start, self.profile, tags=tags)
            try:
                return _Open(await start(restore=restore), store)
            except SnapshotGone:
                return _Open(await start(restore=None), store, files_lost=True)
        except Exception:
            self._open.pop((run, dispatch), None)  # so the next program tries again
            raise

    async def _outputs(self, box: _Open, run: str) -> list[str]:
        """New files in `/outputs`, where they now are: copied to the store, or already in the mounted bucket."""
        outputs, found = self.profile.outputs, []
        for path in await box.session.list(OUTPUTS):
            if path in box.copied:
                continue
            box.copied.add(path)
            relative = path[len(OUTPUTS):].lstrip("/")
            if isinstance(outputs, HostCopy):
                key = "/".join(part for part in (outputs.prefix, run, self.worker, relative) if part)
                found.append(await output_store(outputs.store).put(key, await box.session.get(path)))
            elif isinstance(outputs, BucketMount):
                key = "/".join(part for part in (outputs.key_prefix.strip("/"), relative) if part)
                found.append(f"bucket://{outputs.bucket}/{key}")
            else:
                found.append(path)
        return found


def _answering(tools: Tools, calls: int, pauses: list[GraphBubbleUp]) -> Callable[[str], Awaitable[str | None]]:
    """Answers a program's marked lines by calling the tool they name; any other line is the program's own output. A tool
    that asks the person ends the program and adds its pause to `pauses`: the program is ended from inside it, as an
    error raised here would reach some providers' own reader and not the run."""
    made = 0

    async def answer(line: str) -> str | None:
        nonlocal made
        if MARK not in line:
            return None
        asked = json.loads(line.split(MARK, 1)[1])
        name = asked.get("tool")
        if name not in tools:
            return json.dumps({"error": f"no tool {name!r}; the tools are {sorted(tools)}"})
        made += 1
        if made > calls:
            return json.dumps({"error": f"this program has made its {calls} tool calls"})
        try:
            return json.dumps({"value": await tools[name](asked.get("args") or {})}, default=_plain)
        except GraphBubbleUp as pause:
            pauses.append(pause)
            return json.dumps({"paused": True})
        except Exception as error:  # the program is told, and may go on; the run's record has the call
            return json.dumps({"error": f"{type(error).__name__}: {error}"})

    return answer


def _plain(value: Any) -> Any:
    dump = getattr(value, "model_dump", None)
    return dump(mode="json") if callable(dump) else str(value)
