"""Where agent runs' ATIF v2.0 records are kept: the interface, and the store in files (ADR-0169).

`TrajectoryStore` is all the harness's recorder needs of a store, so a product keeps its runs where it keeps the rest of
its data. `FileTrajectories` is a folder; `PostgresTrajectories` (`postgres.py`) is for several servers, search and totals.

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
from urllib.parse import quote, unquote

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

    def flush(self, scope: tuple[str, ...], run_id: str) -> None:
        """Return once every server can read what was added to the run: a segment of it has ended, and the next may be
        another server's. Raises when it could not be written. For a store that writes later than it is told; others have
        nothing to do."""
        ...

    def judged(self, scope: tuple[str, ...], *, passed: bool, limit: int) -> list[tuple[tuple[str, ...], str]]:
        """The runs of `scope` and of the narrower scopes in it that a verdict says this of (`says_passed`), the
        latest first, at most `limit`: each one's scope and run id. A run nobody has judged is in neither list."""
        ...

    def delete(self, scope: tuple[str, ...], run_id: str | None = None) -> None:
        """Delete one run, or with no `run_id` every run of `scope` and of the narrower scopes in it: a tenant's all, by
        the first part of its scope. For runs that are over: one still working goes on writing."""
        ...


def _folder(part: str) -> str:
    """`part` as one folder's name. A run id may come from a client, so it must not climb out of its scope; and a disk
    may not tell capitals apart, where two tenants' names may differ in nothing else."""
    return "".join(f"%{ord(c):02X}" if c == "." or "A" <= c <= "Z" else quote(c, safe="") for c in part)


def validate_run(scope: Any, run_id: Any = "-") -> tuple[tuple[str, ...], Any]:
    """The run's scope and id, or a `ValueError`. **An empty scope is every tenant's**, so it is refused before a store
    reads or deletes by it. A `run_id` of `None` is the whole scope."""
    parts = [*scope, *([] if run_id is None else [run_id])]
    if not scope or not all(isinstance(part, str) and part for part in parts):
        raise ValueError(f"a scope is one or more names, and a run id is one: {scope!r}, {run_id!r}")
    return tuple(scope), run_id


def blob_uri(digest: str) -> str:
    """Where ATIF puts what is kept, beside a record's file. Raises `KeyError` for what is no SHA-256."""
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise KeyError(digest)
    return f"blobs/sha256/{digest[:2]}/{digest}"


def says_passed(record: dict[str, Any]) -> bool | None:
    """What a record says of its run, if it is a verdict: whether the run passed."""
    verdict = ((record.get("extension") or {}).get("data") or {}).get("verdict") or {}
    return verdict.get("passed")


class FileTrajectories:
    """A `TrajectoryStore` in a folder, for one server or several that share a disk.

    A run is `<folder>/<scope>/@runs/<run id>/events.atif-e.jsonl`, an ATIF v2.0 events file, with its images and long
    texts under `blobs/` beside it. Only the owner may read them.
    """

    def __init__(self, folder: str | Path) -> None:
        self._root = Path(folder)

    def folder(self, scope: tuple[str, ...], run_id: str | None = None) -> Path:
        """The folder of a run, or of a scope."""
        validate_run(scope, run_id)
        below = self._root.joinpath(*map(_folder, scope))
        # A name no scope can have, so that a run is never taken for a narrower scope.
        return below if run_id is None else below / "@runs" / _folder(run_id)

    def _events(self, scope: tuple[str, ...], run_id: str) -> Path:
        return self.folder(scope, run_id) / "events.atif-e.jsonl"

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
        uri = blob_uri(digest)
        path = self.folder(scope, run_id) / uri
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            half = path.with_name(f"{digest}.{uuid.uuid4().hex}")  # a crash must not leave half of it under its name
            with os.fdopen(os.open(half, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
                file.write(data)
            half.replace(path)
        return uri

    def kept(self, scope: tuple[str, ...], run_id: str, digest: str) -> bytes:
        try:
            return (self.folder(scope, run_id) / blob_uri(digest)).read_bytes()
        except FileNotFoundError:
            raise KeyError(digest) from None

    def flush(self, scope: tuple[str, ...], run_id: str) -> None:
        """Nothing to do: a record is in its file when `append` returns."""

    def judged(self, scope: tuple[str, ...], *, passed: bool, limit: int) -> list[tuple[tuple[str, ...], str]]:
        """Reads the runs' files, newest first, until it has enough: for a great many, `PostgresTrajectories`."""
        files = sorted(self.folder(scope).rglob("@runs/*/events.atif-e.jsonl"), key=lambda path: -path.stat().st_mtime)
        found = []
        for path in files:
            *within, _, run_id, _ = map(unquote, path.relative_to(self._root).parts)
            if any(says_passed(record) is passed for record in self.read(tuple(within), run_id)):
                found.append((tuple(within), run_id))
                if len(found) == limit:
                    break
        return found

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


def export_trajectory(store: TrajectoryStore, scope: tuple[str, ...], run_id: str, folder: str | Path) -> Path:
    """Write one run as an ATIF v2.0 events file in `folder`, with its images and long texts beside it, for the `atif`
    package or any tool that reads the format; the file's path. Raises `LookupError` when the store has no such run, and
    `FileExistsError` rather than write over a file."""
    records = list(store.read(scope, run_id))
    if not records:
        raise LookupError(f"no run {run_id!r} in {scope!r}")
    path = Path(folder) / "events.atif-e.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        writer = EventWriter(file)
        for record in records:
            for reference in _references(record):
                digest = reference["digest"].removeprefix("urn:sha256:")
                reference["uri"] = blob_uri(digest)  # the store may have kept it elsewhere
                blob = path.parent / reference["uri"]
                blob.parent.mkdir(parents=True, exist_ok=True)
                blob.write_bytes(store.kept(scope, run_id, digest))
            writer.write(record)
    return path


def _references(value: Any) -> Iterator[dict[str, Any]]:
    """Every reference in a record to something kept beside it."""
    if isinstance(value, dict):
        if str(value.get("digest", "")).startswith("urn:sha256:") and "media_type" in value:
            yield value
        for held in value.values():
            yield from _references(held)
    elif isinstance(value, list):
        for held in value:
            yield from _references(held)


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
        store.flush(tenant, "one")
        assert held(tenant) == records, "a run's records come back as they were, in order"
        uri = store.keep(tenant, "one", digest, data)
        assert uri and store.keep(tenant, "one", digest, data) == uri and has(tenant), "what is kept comes back"
        for scope, run_id in ((capital, "one"), (other, "one"), (narrower, "one"), (tenant, "One"), (tenant, "two")):
            assert held(scope, run_id) == [] and not has(scope, run_id), (
                f"what one scope's run holds is reached through another's: {scope}, {run_id}")
        for scope, run_id in ((tenant, "two"), (narrower, "one"), (capital, "one"), (other, "one")):
            store.append(scope, run_id, records[0])
        for scope, passed in ((narrower, False), (other, False), (capital, True)):
            store.append(scope, "one", {"type": "extension", "session_id": "one", "trajectory_id": "t", "extension": {
                "namespace": "check", "data": {"verdict": {"passed": passed}}}})
            store.flush(scope, "one")
        assert [store.judged(tenant, passed=said, limit=9) for said in (False, True)] == [[(narrower, "one")], []], (
            "a scope's judged runs are its own and its narrower scopes', and one nobody judged is not among them")
        store.delete(tenant, "one")
        assert held(tenant) == [] and not has(tenant), "a deleted run leaves nothing"
        assert held(tenant, "two") and held(narrower), "deleting a run deletes no other"
        store.delete(tenant)
        assert not held(tenant, "two") and not held(narrower), "deleting a scope deletes the narrower ones in it"
        assert held(capital) and held(other), "and no other scope"
    finally:
        for scope in (tenant, capital, other):
            store.delete(scope)
