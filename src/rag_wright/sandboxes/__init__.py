"""Named sandbox profiles: where code the engine runs on a model's behalf executes, and with what (ADR-0161).

**A caller names a profile and nothing else.** The profile says which provider runs the code, the image (from one
Dockerfile, or a list of packages), CPU, memory, GPU, network, time, and where outputs go; switching provider or
library set is a profile change. The engine ships the mechanism -- the profile, the registries, the backend protocol,
the Modal and Daytona adapters -- and a product ships its profiles, images and output store.

**A provider's limits are checked when a profile is registered**, not when a run reaches them: a GPU, a snapshot or a
bucket mount the provider cannot give is refused then.

**No secret enters a sandbox by default.** Outputs are copied out host-side to the product's store (`HostCopy`), with
the product's own credentials; mounting a bucket (`BucketMount`) is a choice a profile makes explicitly, with a key the
product scopes to one prefix.

The agent harness runs a worker's programs here (`rag_wright.harness`, one sandbox per dispatch); any engine path that
runs code on a model's behalf can name a profile the same way.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from collections.abc import Awaitable, Callable
from typing import Any, Literal, Protocol, runtime_checkable

logger = logging.getLogger(__name__)

#: Where a sandbox's outputs and its working files live.
OUTPUTS = "/outputs"
WORK = "/work"


@dataclass(frozen=True, slots=True)
class HostCopy:
    """Outputs copied out by the harness to a registered `OutputStore`, under `prefix/<run>/<worker>/`."""

    store: str
    prefix: str = ""


@dataclass(frozen=True, slots=True)
class BucketMount:
    """A bucket mounted at `/outputs`, through the provider (S3, or GCS's S3-compatible endpoint with HMAC keys).

    `secret` names a provider secret the product made (from its own `.env`), holding a key scoped to `key_prefix`.
    """

    bucket: str
    secret: str
    endpoint_url: str | None = None
    key_prefix: str = ""
    read_only: bool = False


@dataclass(frozen=True, slots=True)
class SandboxProfile:
    """Everything about where code runs. Registered by name; a worker names only the profile."""

    name: str
    provider: str = "modal"
    #: A Dockerfile, the one image definition every provider builds; `None` uses a slim Python image.
    dockerfile: str | None = None
    #: Python packages added to the image (on top of the Dockerfile's, or the slim image's).
    python_packages: tuple[str, ...] = ()
    cpu: float = 1.0
    memory_mb: int = 1024
    #: A GPU type the provider names ("L4", "A100-80GB"), or `None`.
    gpu: str | None = None
    #: `"blocked"`, or the domains a program may reach.
    network: Literal["blocked"] | tuple[str, ...] = "blocked"
    #: The longest a sandbox lives, and how long it may sit idle before the provider ends it.
    timeout_s: int = 600
    idle_timeout_s: int = 120
    #: The longest one program may run.
    program_timeout_s: int = 120
    #: Snapshot the sandbox when the worker's dispatch ends, and start its next dispatch in this run from it.
    keep_across_pause: bool = False
    outputs: HostCopy | BucketMount | None = None

    def __post_init__(self) -> None:
        if self.network != "blocked" and not (isinstance(self.network, tuple)
                                              and all(isinstance(d, str) for d in self.network)):
            raise ValueError(f"profile {self.name!r}: network is 'blocked' or a tuple of domains, not {self.network!r}")
        if self.cpu <= 0 or self.memory_mb < 1 or self.timeout_s < 1 or self.program_timeout_s < 1:
            raise ValueError(f"profile {self.name!r}: cpu, memory and timeouts must be positive")


@dataclass(frozen=True, slots=True)
class ProviderCapabilities:
    """What a provider can give a profile."""

    gpu: bool
    snapshot: bool
    bucket_mount: bool


@dataclass(frozen=True, slots=True)
class SandboxRun:
    """One command's result."""

    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False


#: Answers one line a program writes to its standard output: the reply to send to its standard input, or `None` for an
#: ordinary line, kept in its output. How a program talks to the host while it runs (the harness's tool bridge).
Answer = Callable[[str], Awaitable[str | None]]


class SnapshotGone(LookupError):
    """The provider no longer has the snapshot a sandbox was to start from: it keeps one for a time, or it was removed."""


@runtime_checkable
class SandboxSession(Protocol):
    async def run(self, command: list[str], *, timeout_s: float, answer: Answer | None = None) -> SandboxRun: ...
    async def put(self, path: str, data: bytes) -> None: ...
    async def get(self, path: str) -> bytes: ...
    async def list(self, directory: str) -> list[str]: ...
    async def snapshot(self) -> str: ...
    async def close(self) -> None: ...


@runtime_checkable
class SandboxBackend(Protocol):
    """A provider: starts a sandbox for a profile, tagged, optionally from a snapshot (`SnapshotGone` when it no longer has
    that one)."""

    capabilities: ProviderCapabilities

    async def start(self, profile: SandboxProfile, *, tags: dict[str, str],
                    restore: str | None = None) -> SandboxSession: ...


@runtime_checkable
class OutputStore(Protocol):
    """The product's store for what programs produce: `put` returns where the bytes now are."""

    async def put(self, key: str, data: bytes) -> str: ...


async def set_up_or_close(session: SandboxSession, setting_up: Awaitable[Any]) -> None:
    """Await `setting_up`, and close `session` when that fails or is cancelled: its caller never gets a sandbox to close,
    and the provider would run it, and bill it, until its idle or time limit. The first error is the one raised."""
    try:
        await setting_up
    except BaseException:
        try:
            await asyncio.shield(session.close())  # to its end, though the start be cancelled again
        except Exception:
            logger.warning("a sandbox whose setting up failed could not be ended; it runs until its idle or time limit",
                           exc_info=True)
        raise


_BACKENDS: dict[str, Any] = {}
_PROFILES: dict[str, SandboxProfile] = {}
_STORES: dict[str, Any] = {}


def register_sandbox_backend(provider: str, backend: Any) -> None:
    """Make `backend` the one that runs profiles naming `provider`."""
    _BACKENDS[provider] = backend


def register_output_store(name: str, store: Any) -> None:
    """Register the product's `OutputStore` under the name `HostCopy(store=...)` gives."""
    _STORES[name] = store


def register_sandbox_profile(profile: SandboxProfile) -> None:
    """Register `profile`, refusing one its provider cannot run: an unknown provider, a GPU, a snapshot or a bucket
    mount it does not offer, or a `HostCopy` to a store nobody registered."""
    capabilities = sandbox_backend(profile.provider).capabilities
    if profile.gpu and not capabilities.gpu:
        raise ValueError(f"profile {profile.name!r}: provider {profile.provider!r} offers no gpu")
    if profile.keep_across_pause and not capabilities.snapshot:
        raise ValueError(f"profile {profile.name!r}: provider {profile.provider!r} cannot snapshot a sandbox")
    if isinstance(profile.outputs, BucketMount) and not capabilities.bucket_mount:
        raise ValueError(f"profile {profile.name!r}: provider {profile.provider!r} cannot mount a bucket")
    if isinstance(profile.outputs, HostCopy) and profile.outputs.store not in _STORES:
        raise ValueError(f"profile {profile.name!r}: no output store {profile.outputs.store!r} is registered")
    _PROFILES[profile.name] = profile


def sandbox_profile(name: str) -> SandboxProfile:
    if name not in _PROFILES:
        raise ValueError(f"no sandbox profile {name!r} is registered; register_sandbox_profile it first")
    return _PROFILES[name]


def sandbox_backend(provider: str) -> Any:
    if provider not in _BACKENDS and provider == "modal":
        from rag_wright.sandboxes.modal import ModalSandboxes

        _BACKENDS["modal"] = ModalSandboxes()
    if provider not in _BACKENDS and provider == "daytona":
        from rag_wright.sandboxes.daytona import DaytonaSandboxes

        _BACKENDS["daytona"] = DaytonaSandboxes()
    if provider not in _BACKENDS:
        raise ValueError(f"no sandbox provider {provider!r} is registered; register_sandbox_backend it first")
    return _BACKENDS[provider]


def output_store(name: str) -> Any:
    """The `OutputStore` registered as `name`."""
    if name not in _STORES:
        raise ValueError(f"no output store {name!r} is registered; register_output_store it first")
    return _STORES[name]
