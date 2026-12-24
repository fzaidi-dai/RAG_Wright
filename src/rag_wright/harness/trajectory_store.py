"""The store this process keeps its runs' trajectories in.

`register_trajectory_store` once, at start-up. With none registered, `RAG_TRAJECTORY_DIR` names a folder for
`FileTrajectories`; with neither, nothing is recorded.
"""

from __future__ import annotations

import os
from collections.abc import Iterable

from rag_wright.api import FileTrajectories, TrajectoryStore, register_secret_patterns

_registered: TrajectoryStore | None = None


def register_trajectory_store(store: TrajectoryStore | None, *, secret_patterns: Iterable[str] = ()) -> None:
    """Keep every run's trajectory in `store`, in place of `RAG_TRAJECTORY_DIR`'s folder; `None` goes back to that.

    `secret_patterns`, when given, are the product's own kinds of secret (`rag_wright.api.register_secret_patterns`),
    taken out of a record before any store has it.
    """
    global _registered
    if store is not None and not isinstance(store, TrajectoryStore):
        raise TypeError(f"{type(store).__name__} is not a TrajectoryStore: it needs read, append, keep, kept, flush, judged and delete")
    if patterns := tuple(secret_patterns):
        register_secret_patterns(patterns)
    _registered = store


def trajectory_store_in_use() -> TrajectoryStore | None:
    folder = os.environ.get("RAG_TRAJECTORY_DIR")
    return _registered or (FileTrajectories(folder) if folder else None)
