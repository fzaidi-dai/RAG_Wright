"""A sandbox backend for the hermetic tests: a temporary directory and a subprocess, never the real thing.

**Tests only** (ADR-0161: model code never runs in the host process outside the tests' fake backend). It keeps what a
provider keeps -- a filesystem per sandbox, state across commands, a snapshot -- so the harness's handling of a sandbox
is tested without a provider, and records what it was asked so a test can read it back.
"""

from __future__ import annotations

import asyncio
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

from rag_wright.harness import ProviderCapabilities, SandboxRun, SnapshotGone


class FakeSession:
    def __init__(self, root: Path, backend: "FakeSandboxes", tags: dict[str, str]) -> None:
        self.root, self.backend, self.tags = root, backend, tags
        self.closed = False

    def _path(self, path: str) -> Path:
        return self.root / path.lstrip("/")

    async def run(self, command: list[str], *, timeout_s: float, answer: Any = None) -> SandboxRun:
        # sandbox paths are under this sandbox's root, as a provider's would be under its filesystem
        args = [str(self._path(a)) if a.startswith("/") else a for a in command[1:]]
        process = await asyncio.create_subprocess_exec(
            sys.executable if command[0] == "python" else command[0], *args, cwd=self.root,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)

        async def talk() -> tuple[str, str]:
            errors = asyncio.ensure_future(process.stderr.read())
            kept = []
            async for raw in process.stdout:
                line = raw.decode()
                reply = await answer(line.rstrip("\n")) if answer else None
                if reply is None:
                    kept.append(line)
                else:
                    process.stdin.write((reply + "\n").encode())
                    await process.stdin.drain()
            await process.wait()
            return "".join(kept), (await errors).decode()

        try:
            stdout, stderr = await asyncio.wait_for(talk(), timeout_s)
        except TimeoutError:
            process.kill()
            await process.wait()
            return SandboxRun(exit_code=-1, stdout="", stderr=f"timed out after {timeout_s}s", timed_out=True)
        return SandboxRun(exit_code=process.returncode, stdout=stdout, stderr=stderr)

    async def put(self, path: str, data: bytes) -> None:
        target = self._path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    async def get(self, path: str) -> bytes:
        return self._path(path).read_bytes()

    async def list(self, directory: str) -> list[str]:
        base = self._path(directory)
        return sorted("/" + str(p.relative_to(self.root)) for p in base.rglob("*") if p.is_file()) if base.exists() else []

    async def snapshot(self) -> str:
        kept = Path(tempfile.mkdtemp(prefix="snap-"))
        shutil.copytree(self.root, kept, dirs_exist_ok=True)
        self.backend.snapshots.append(str(kept))
        return str(kept)

    async def close(self) -> None:
        self.closed = True
        shutil.rmtree(self.root, ignore_errors=True)


class FakeSandboxes:
    """`SandboxBackend` over temporary directories. `gpu` says whether this pretend provider offers one."""

    def __init__(self, *, gpu: bool = False) -> None:
        self.capabilities = ProviderCapabilities(gpu=gpu, snapshot=True, bucket_mount=False)
        self.started: list[FakeSession] = []
        self.snapshots: list[str] = []
        self.profiles: list[Any] = []
        self.restored: list[str | None] = []

    async def start(self, profile: Any, *, tags: dict[str, str], restore: str | None = None) -> FakeSession:
        if restore and not Path(restore).exists():
            raise SnapshotGone(restore)
        root = Path(tempfile.mkdtemp(prefix="sandbox-"))
        self.restored.append(restore)
        if restore:
            shutil.copytree(restore, root, dirs_exist_ok=True)
        (root / "outputs").mkdir(exist_ok=True)
        session = FakeSession(root, self, tags)
        self.started.append(session)
        self.profiles.append(profile)
        return session


class MemoryStore:
    """An `OutputStore` that keeps what it is given, for a test to read back."""

    def __init__(self) -> None:
        self.kept: dict[str, bytes] = {}

    async def put(self, key: str, data: bytes) -> str:
        self.kept[key] = data
        return f"memory://{key}"
