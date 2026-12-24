"""The Daytona provider for sandbox profiles (ADR-0161): a Daytona sandbox, one per worker dispatch.

The second provider, so that switching provider is a profile change. It speaks Daytona's `app.daytona.io` API (the
SDK's `v0` client; install `rag-wright[daytona]`, which carries the SDK's `v0-sdk` extra) with `DAYTONA_API_KEY` from
the environment. The image is built from the profile's Dockerfile, or a slim Python image, plus its packages. A
profile's network is blocked unless it names domains; the sandbox is ephemeral (deleted once stopped), stops when idle
past the profile's limit, is labelled with the run, and at most `max_concurrent` are alive at once. A GPU is the
profile's `gpu`, one of Daytona's GPU types ("L40S", "H100", ...). Daytona mounts no bucket: outputs are copied out.

A program runs as a session command with its input open; its output streams back in chunks, joined here into lines so
the harness's tool bridge sees one line at a time, and its answers are sent as the command's input.
"""

from __future__ import annotations

import asyncio
import math
import shlex
import uuid
from typing import Any

from rag_wright.sandboxes import (OUTPUTS, WORK, Answer, ProviderCapabilities, SandboxProfile, SandboxRun, SnapshotGone,
                                   set_up_or_close)


class DaytonaSandboxes:
    """`SandboxBackend` on Daytona."""

    capabilities = ProviderCapabilities(gpu=True, snapshot=True, bucket_mount=False)

    def __init__(self, *, max_concurrent: int = 8) -> None:
        self._slots = asyncio.Semaphore(max_concurrent)
        #: The SDK's client is bound to the event loop it was made on, so one is kept per loop.
        self._clients: dict[Any, Any] = {}

    async def start(self, profile: SandboxProfile, *, tags: dict[str, str],
                    restore: str | None = None) -> "DaytonaSession":
        from daytona import AsyncDaytona, DaytonaNotFoundError
        from daytona.v0 import CreateSandboxFromImageParams, CreateSandboxFromSnapshotParams

        await self._slots.acquire()
        try:
            loop = asyncio.get_running_loop()
            client = self._clients.get(loop)
            if client is None:
                self._clients = {known: c for known, c in self._clients.items() if not known.is_closed()}
                client = self._clients[loop] = AsyncDaytona().v0
            common = {"labels": tags, "os_user": "root", "ephemeral": True,
                      "auto_stop_interval": max(1, math.ceil(profile.idle_timeout_s / 60)), **_network(profile)}
            params = (CreateSandboxFromSnapshotParams(snapshot=restore, **common) if restore else
                      CreateSandboxFromImageParams(image=_image(profile), resources=_resources(profile), **common))
            sandbox = await client.create(params, timeout=900)
        except BaseException as error:
            self._slots.release()
            if restore and isinstance(error, DaytonaNotFoundError):
                raise SnapshotGone(restore) from error
            raise
        session = DaytonaSession(sandbox, client, self._slots)
        await set_up_or_close(session, session.run(["mkdir", "-p", OUTPUTS, WORK], timeout_s=30))
        return session


def _image(profile: SandboxProfile) -> Any:
    from daytona.v0 import Image

    image = Image.from_dockerfile(profile.dockerfile) if profile.dockerfile else Image.debian_slim("3.12")
    return image.pip_install(*profile.python_packages) if profile.python_packages else image


def _network(profile: SandboxProfile) -> dict[str, Any]:
    if profile.network == "blocked":
        return {"network_block_all": True}
    return {"network_block_all": False, "domain_allow_list": ",".join(profile.network)}


def _resources(profile: SandboxProfile) -> Any:
    from daytona.v0 import Resources

    # Daytona counts memory in whole GiB; a GPU is a count and a type
    gpu = {"gpu": 1, "gpu_type": profile.gpu} if profile.gpu else {}
    return Resources(cpu=max(1, math.ceil(profile.cpu)), memory=max(1, math.ceil(profile.memory_mb / 1024)), **gpu)


class DaytonaSession:
    def __init__(self, sandbox: Any, client: Any, slots: asyncio.Semaphore) -> None:
        self._sandbox, self._client, self._slots = sandbox, client, slots
        self._closed = False

    async def run(self, command: list[str], *, timeout_s: float, answer: Answer | None = None) -> SandboxRun:
        from daytona.v0 import SessionExecuteRequest

        process, session = self._sandbox.process, f"rw-{uuid.uuid4().hex[:12]}"
        await process.create_session(session)
        try:
            # `timeout` ends the program past its time with status 124, as a command past its deadline would
            line = f"mkdir -p {WORK} && cd {WORK} && timeout {math.ceil(timeout_s)} {shlex.join(command)}"
            started = await process.execute_session_command(
                session, SessionExecuteRequest(command=line, run_async=True, suppress_input_echo=True))
            kept: dict[str, list[str]] = {"stdout": [], "stderr": []}
            partial = {"stdout": "", "stderr": ""}

            async def heard(channel: str, chunk: str) -> None:
                *lines, partial[channel] = (partial[channel] + chunk).split("\n")
                for text in lines:
                    reply = await answer(text) if answer is not None and channel == "stdout" else None
                    if reply is None:
                        kept[channel].append(text + "\n")
                    else:
                        await process.send_session_command_input(session, started.cmd_id, reply + "\n")

            async def on_stdout(chunk: str) -> None:
                await heard("stdout", chunk)

            async def on_stderr(chunk: str) -> None:
                await heard("stderr", chunk)

            await process.get_session_command_logs_async(session, started.cmd_id, on_stdout, on_stderr)
            ran = await process.get_session_command(session, started.cmd_id)
        finally:
            await process.delete_session(session)
        code = ran.exit_code if ran.exit_code is not None else -1
        return SandboxRun(exit_code=code, stdout="".join(kept["stdout"]) + partial["stdout"],
                          stderr="".join(kept["stderr"]) + partial["stderr"], timed_out=code == 124)

    async def put(self, path: str, data: bytes) -> None:
        await self._sandbox.fs.upload_file(data, path)

    async def get(self, path: str) -> bytes:
        return await self._sandbox.fs.download_file(path) or b""

    async def list(self, directory: str) -> list[str]:
        found = await self.run(["find", directory, "-type", "f"], timeout_s=60)
        return sorted(line for line in found.stdout.splitlines() if line.strip())

    async def snapshot(self) -> str:
        name = f"rw-{self._sandbox.id}"
        await self._sandbox.create_snapshot(name, timeout=900)
        return name

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            await self._client.delete(self._sandbox, wait=True)  # gone before the slot is given back
        finally:
            self._slots.release()
