"""The Modal provider for sandbox profiles (ADR-0161): `modal.Sandbox`, one per worker dispatch.

The image is built from the profile's Dockerfile, or a slim Python image, plus its packages; Modal caches it by
content, so a changed Dockerfile is a new image and an unchanged one is never rebuilt or overwritten. A profile's
network is blocked unless it names domains (`outbound_domain_allowlist`); a bucket mount is `CloudBucketMount` with
the provider secret the profile names. Sandboxes live in one Modal app, are tagged with the run, and are capped at
`max_concurrent` alive at once (an account's container limit is shared with everything else it runs).
"""

from __future__ import annotations

import asyncio
from typing import Any

from rag_wright.sandboxes import (OUTPUTS, WORK, Answer, BucketMount, ProviderCapabilities, SandboxProfile, SandboxRun,
                                   SnapshotGone, set_up_or_close)

#: The Modal app every sandbox is created under.
APP = "rag-wright-sandboxes"


class ModalSandboxes:
    """`SandboxBackend` on Modal."""

    capabilities = ProviderCapabilities(gpu=True, snapshot=True, bucket_mount=True)

    def __init__(self, *, app: str = APP, max_concurrent: int = 8) -> None:
        self._app_name = app
        self._slots = asyncio.Semaphore(max_concurrent)
        self._app: Any = None

    async def start(self, profile: SandboxProfile, *, tags: dict[str, str],
                    restore: str | None = None) -> "ModalSession":
        import modal

        await self._slots.acquire()
        try:
            if self._app is None:
                self._app = await modal.App.lookup.aio(self._app_name, create_if_missing=True)
            image = modal.Image.from_id(restore) if restore else _image(profile)
            sandbox = await modal.Sandbox.create.aio(
                app=self._app, image=image, cpu=profile.cpu, memory=profile.memory_mb, gpu=profile.gpu,
                timeout=profile.timeout_s, idle_timeout=profile.idle_timeout_s, workdir=WORK,
                **_network(profile), volumes=_volumes(profile))
        except BaseException as error:
            self._slots.release()
            if restore and isinstance(error, modal.exception.NotFoundError):
                raise SnapshotGone(restore) from error
            raise
        session = ModalSession(sandbox, self._slots)

        async def set_up() -> None:
            await sandbox.set_tags.aio(tags)
            await session.run(["mkdir", "-p", OUTPUTS, WORK], timeout_s=30)

        await set_up_or_close(session, set_up())
        return session


def _image(profile: SandboxProfile) -> Any:
    import modal

    image = (modal.Image.from_dockerfile(profile.dockerfile) if profile.dockerfile
             else modal.Image.debian_slim(python_version="3.12"))
    return image.uv_pip_install(*profile.python_packages) if profile.python_packages else image


def _network(profile: SandboxProfile) -> dict[str, Any]:
    if profile.network == "blocked":
        return {"block_network": True}
    return {"outbound_domain_allowlist": list(profile.network)}


def _volumes(profile: SandboxProfile) -> dict[str, Any]:
    import modal

    mount = profile.outputs
    if not isinstance(mount, BucketMount):
        return {}
    return {OUTPUTS: modal.CloudBucketMount(mount.bucket, bucket_endpoint_url=mount.endpoint_url,
                                            key_prefix=(mount.key_prefix.strip("/") + "/") if mount.key_prefix else None,
                                            secret=modal.Secret.from_name(mount.secret), read_only=mount.read_only)}


class ModalSession:
    def __init__(self, sandbox: Any, slots: asyncio.Semaphore) -> None:
        self._sandbox, self._slots = sandbox, slots
        self._closed = False

    async def run(self, command: list[str], *, timeout_s: float, answer: Answer | None = None) -> SandboxRun:
        process = await self._sandbox.exec.aio(*command, timeout=int(timeout_s), bufsize=1 if answer else -1)
        if answer is None:
            stdout = await process.stdout.read.aio()
        else:
            kept = []
            async for line in process.stdout:
                reply = await answer(line.rstrip("\n"))
                if reply is None:
                    kept.append(line)
                else:
                    process.stdin.write(reply + "\n")
                    await process.stdin.drain.aio()
            stdout = "".join(kept)
        stderr = await process.stderr.read.aio()
        code = await process.wait.aio()
        # Modal ends a command past its timeout with no exit status of its own.
        timed_out = code is None or code < 0 or code == 124
        return SandboxRun(exit_code=-1 if code is None else code, stdout=stdout, stderr=stderr, timed_out=timed_out)

    # `Sandbox.filesystem`, not `Sandbox.open`: the legacy file API is deprecated in the SDK and refused by Modal's
    # servers ("The legacy Sandbox filesystem API is no longer supported", measured 2026-12-07).
    async def put(self, path: str, data: bytes) -> None:
        await self._sandbox.filesystem.write_bytes.aio(data, path)

    async def get(self, path: str) -> bytes:
        return await self._sandbox.filesystem.read_bytes.aio(path)

    async def list(self, directory: str) -> list[str]:
        found = await self.run(["find", directory, "-type", "f"], timeout_s=60)
        return sorted(line for line in found.stdout.splitlines() if line.strip())

    async def snapshot(self) -> str:
        image = await self._sandbox.snapshot_filesystem.aio()
        return image.object_id

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            await self._sandbox.terminate.aio()
        finally:
            self._slots.release()
