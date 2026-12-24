"""Where runs' trajectories are kept (AT-3a, `docs/specs/atif/plan.md`).

`TrajectoryStore` is all the recorder needs of a store, so a product keeps its runs where it keeps the rest of its data:
`register_trajectory_store` once, at start-up. With none registered, `RAG_TRAJECTORY_DIR` names a folder for
`FileTrajectories`; with neither, nothing is recorded.

**Every call names the scope**, and a store keeps scopes apart: a run id alone reaches nothing, as with the run's thread.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import uuid
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any, BinaryIO, Protocol, runtime_checkable
from urllib.parse import quote

from atif import EventWriter


@runtime_checkable
class TrajectoryStore(Protocol):
    """Where runs' ATIF records are kept, each run's under its `scope` and run id. Called from worker threads and from
    the run's own, one call at a time for a run. An error ends the recording and not the run. `check_trajectory_store`
    checks the rules."""

    def read(self, scope: tuple[str, ...], run_id: str) -> Iterable[dict[str, Any]]:
        """The run's records, in the order they were added; none for a run it does not have."""
        ...

    def append(self, scope: tuple[str, ...], run_id: str, record: dict[str, Any]) -> None:
        """Add one record, which is plain JSON."""
        ...

    def keep(self, scope: tuple[str, ...], run_id: str, digest: str, data: bytes) -> str:
        """Keep an image or a long text of the run, by the SHA-256 of its bytes in hex, and return the URI its records
        name it by. Keeping one again changes nothing."""
        ...

    def kept(self, scope: tuple[str, ...], run_id: str, digest: str) -> bytes:
        """What `keep` was given. Raises `KeyError` when this run has no such thing."""
        ...

    def delete(self, scope: tuple[str, ...], run_id: str | None = None) -> None:
        """Delete one run, or with no `run_id` every run of `scope` and of the narrower scopes in it: a tenant's all, by
        the first part of its scope. For runs that are over: one still working goes on writing."""
        ...


def _folder(part: str) -> str:
    """`part` as one folder's name. A run id may come from a client, so it must not climb out of its scope; and a disk
    may not tell capitals apart, where two tenants' names may differ in nothing else."""
    return "".join(f"%{ord(c):02X}" if c == "." or "A" <= c <= "Z" else quote(c, safe="") for c in part)


class FileTrajectories:
    """A `TrajectoryStore` in a folder, for one server or several that share a disk.

    A run is `<folder>/<scope>/@runs/<run id>/events.atif-e.jsonl`, an ATIF v2.0 events file, with its images and long
    texts under `blobs/` beside it. Only the owner may read them.
    """

    def __init__(self, folder: str | Path) -> None:
        self._root = Path(folder)

    def folder(self, scope: tuple[str, ...], run_id: str | None = None) -> Path:
        """The folder of a run, or of a scope."""
        parts = [*scope, *([] if run_id is None else [run_id])]
        if not scope or not all(isinstance(part, str) and part for part in parts):
            raise ValueError(f"a scope is one or more names, and a run id is one: {scope!r}, {run_id!r}")
        below = self._root.joinpath(*map(_folder, scope))
        # A name no scope can have, so that a run is never taken for a narrower scope.
        return below if run_id is None else below / "@runs" / _folder(run_id)

    def _events(self, scope: tuple[str, ...], run_id: str) -> Path:
        return self.folder(scope, run_id) / "events.atif-e.jsonl"

    def _blob(self, scope: tuple[str, ...], run_id: str, digest: str) -> tuple[str, Path]:
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise KeyError(digest)
        uri = f"blobs/sha256/{digest[:2]}/{digest}"
        return uri, self.folder(scope, run_id) / uri

    def read(self, scope: tuple[str, ...], run_id: str) -> Iterator[dict[str, Any]]:
        path = self._events(scope, run_id)
        if not path.exists():
            return
        with path.open("rb") as file:
            for line in file:
                if line.endswith(b"\n") and (record := json.loads(line))["type"] != "meta":
                    yield record

    def append(self, scope: tuple[str, ...], run_id: str, record: dict[str, Any]) -> None:
        path = self._events(scope, run_id)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600), "r+b") as file:
            _drop_a_torn_line(file)
            EventWriter(file).write(record)

    def keep(self, scope: tuple[str, ...], run_id: str, digest: str, data: bytes) -> str:
        uri, path = self._blob(scope, run_id, digest)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            half = path.with_name(f"{digest}.{uuid.uuid4().hex}")  # a crash must not leave half of it under its name
            with os.fdopen(os.open(half, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
                file.write(data)
            half.replace(path)
        return uri

    def kept(self, scope: tuple[str, ...], run_id: str, digest: str) -> bytes:
        try:
            return self._blob(scope, run_id, digest)[1].read_bytes()
        except FileNotFoundError:
            raise KeyError(digest) from None

    def delete(self, scope: tuple[str, ...], run_id: str | None = None) -> None:
        folder = self.folder(scope, run_id)
        if folder.exists():
            shutil.rmtree(folder)


def _drop_a_torn_line(file: BinaryIO) -> None:
    """A last line cut off by a crash: nothing can follow it."""
    if file.seek(0, os.SEEK_END) == 0:
        return
    file.seek(-1, os.SEEK_END)
    if file.read(1) != b"\n":
        file.seek(0)
        file.truncate(file.read().rfind(b"\n") + 1)
    file.seek(0)


_registered: TrajectoryStore | None = None
_patterns: tuple[re.Pattern[str], ...] = ()


def register_trajectory_store(store: TrajectoryStore | None, *, secret_patterns: Iterable[str] = ()) -> None:
    """Keep every run's trajectory in `store`, in place of `RAG_TRAJECTORY_DIR`'s folder; `None` goes back to that.

    `secret_patterns` are regular expressions for the product's own kinds of secret, taken out of a record before any
    store has it, beside the kinds the engine knows.
    """
    global _registered, _patterns
    if store is not None and not isinstance(store, TrajectoryStore):
        raise TypeError(f"{type(store).__name__} is not a TrajectoryStore: it needs read, append, keep, kept and delete")
    _registered, _patterns = store, tuple(re.compile(pattern) for pattern in secret_patterns)


def trajectory_store_in_use() -> TrajectoryStore | None:
    folder = os.environ.get("RAG_TRAJECTORY_DIR")
    return _registered or (FileTrajectories(folder) if folder else None)


def secret_patterns_in_use() -> tuple[re.Pattern[str], ...]:
    return _patterns


def check_trajectory_store(store: TrajectoryStore) -> None:
    """The rules every `TrajectoryStore` keeps. Raises `AssertionError` naming the rule a store breaks; a product runs it
    on its own store in its tests. It writes under scopes of its own, and deletes them."""
    ours = uuid.uuid4().hex
    tenant, capital, other = (f"check-a-{ours}",), (f"check-A-{ours}",), (f"check-b-{ours}",)
    narrower = (*tenant, "one")
    records = [{"type": "event", "session_id": "one", "trajectory_id": "t", "event": {
        "event_id": str(n), "timestamp": "2026-12-24T00:00:00Z",
        "step": {"source": "user", "content": [{"type": "text", "text": text}]}}}
               for n, text in enumerate(("first", "é 👍 \"quoted\"\nand \\ a new line", "third"))]
    data = bytes(range(256))
    digest = hashlib.sha256(data).hexdigest()

    def held(scope: tuple[str, ...], run_id: str = "one") -> list[dict[str, Any]]:
        return list(store.read(scope, run_id))

    def has(scope: tuple[str, ...], run_id: str = "one") -> bool:
        try:
            return store.kept(scope, run_id, digest) == data
        except KeyError:
            return False

    try:
        assert held(tenant) == [] and not has(tenant), "a run it does not have has no records and keeps nothing"
        for record in records:
            store.append(tenant, "one", record)
        assert held(tenant) == records, "a run's records come back as they were, in order"
        uri = store.keep(tenant, "one", digest, data)
        assert uri and store.keep(tenant, "one", digest, data) == uri and has(tenant), "what is kept comes back"
        for scope, run_id in ((capital, "one"), (other, "one"), (narrower, "one"), (tenant, "One"), (tenant, "two")):
            assert held(scope, run_id) == [] and not has(scope, run_id), (
                f"what one scope's run holds is reached through another's: {scope}, {run_id}")
        for scope, run_id in ((tenant, "two"), (narrower, "one"), (capital, "one"), (other, "one")):
            store.append(scope, run_id, records[0])
        store.delete(tenant, "one")
        assert held(tenant) == [] and not has(tenant), "a deleted run leaves nothing"
        assert held(tenant, "two") and held(narrower), "deleting a run deletes no other"
        store.delete(tenant)
        assert not held(tenant, "two") and not held(narrower), "deleting a scope deletes the narrower ones in it"
        assert held(capital) and held(other), "and no other scope"
    finally:
        for scope in (tenant, capital, other):
            store.delete(scope)
