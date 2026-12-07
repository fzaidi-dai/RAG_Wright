"""A worker's `run_python`: its programs run in one sandbox of a named profile per dispatch (ADR-0161).

The profiles, the providers and the output stores are the engine's (`rag_wright.sandboxes`, reached through
`rag_wright.api`); this is what the harness adds -- one sandbox per worker dispatch, tagged with the run, closed when
the dispatch ends (snapshotted first when the profile keeps state across a person's answer), its outputs given to the
worker as where they now are, and its seconds counted as the run's.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from rag_wright.api import OUTPUTS, WORK, BucketMount, HostCopy, SandboxProfile, output_store, sandbox_backend

#: How much of a program's output the model is shown.
SHOWN_CHARS = 4000


@dataclass
class _Open:
    session: Any
    copied: set[str] = field(default_factory=set)
    programs: int = 0


class SandboxedPython:
    """A worker's `run_python` tool and the dispatch-scoped sandbox behind it.

    The sandbox is opened by the dispatch's first program and closed by `close`, which the worker's middleware calls
    when the dispatch ends. Keyed by the dispatch, so two dispatches of one worker running side by side never share a
    sandbox, and a run never shares one with another run.
    """

    def __init__(self, profile: SandboxProfile, *, worker: str, spent: Any = None) -> None:
        self.profile, self.worker, self.spent = profile, worker, spent
        self._open: dict[str, _Open] = {}
        self._kept: dict[str, str] = {}

    async def run(self, code: str, *, run: str, dispatch: str) -> dict[str, Any]:
        opened = await self._session(run, dispatch)
        opened.programs += 1
        path = f"{WORK}/program_{opened.programs}.py"
        await opened.session.put(path, code.encode())
        began = time.monotonic()
        try:
            result = await opened.session.run(["python", path], timeout_s=self.profile.program_timeout_s)
        finally:
            if self.spent is not None:
                self.spent.of(run).of(self.worker).sandbox_seconds += time.monotonic() - began
        return {"exit_code": result.exit_code, "timed_out": result.timed_out,
                "stdout": result.stdout[-SHOWN_CHARS:], "stderr": result.stderr[-SHOWN_CHARS // 2:],
                "outputs": await self._outputs(opened, run)}

    async def close(self, *, run: str, dispatch: str) -> None:
        opened = self._open.pop(dispatch, None)
        if opened is None:
            return
        try:
            if self.profile.keep_across_pause:
                self._kept[run] = await opened.session.snapshot()
        finally:
            await opened.session.close()

    async def _session(self, run: str, dispatch: str) -> _Open:
        if dispatch not in self._open:
            tags = {"run": run[:63], "worker": self.worker, "profile": self.profile.name}
            session = await sandbox_backend(self.profile.provider).start(self.profile, tags=tags,
                                                                         restore=self._kept.get(run))
            self._open[dispatch] = _Open(session)
        return self._open[dispatch]

    async def _outputs(self, opened: _Open, run: str) -> list[str]:
        """New files in `/outputs`, where they now are: copied to the store, or already in the mounted bucket."""
        outputs, found = self.profile.outputs, []
        for path in await opened.session.list(OUTPUTS):
            if path in opened.copied:
                continue
            opened.copied.add(path)
            relative = path[len(OUTPUTS):].lstrip("/")
            if isinstance(outputs, HostCopy):
                key = "/".join(part for part in (outputs.prefix, run, self.worker, relative) if part)
                found.append(await output_store(outputs.store).put(key, await opened.session.get(path)))
            elif isinstance(outputs, BucketMount):
                key = "/".join(part for part in (outputs.key_prefix.strip("/"), relative) if part)
                found.append(f"bucket://{outputs.bucket}/{key}")
            else:
                found.append(path)
        return found
