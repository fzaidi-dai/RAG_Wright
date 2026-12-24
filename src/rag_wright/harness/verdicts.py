"""Whether a run did its job, on the run's own record (`harness/trajectories.py`), however late it is said.

**A run is not judged when it ends.** The answer key, the customer's complaint or the next day's reconciliation comes
later, from another process, and more than once. So a verdict is one more record of the run: nothing is written over, the
last one stands, and a run with none is **unknown, never passed**.

A verdict is of what the run came to. How a tier behaved, judged by the rules of the product's definition
(`harness/grading.py`), is a `grade`, which the recorder puts on that tier's trajectory while the run is recorded.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

from rag_wright.api import TrajectoryStore
from rag_wright.harness.redaction import Redaction
from rag_wright.harness.trajectories import EXTENSION
from rag_wright.harness.trajectory_store import secret_patterns_in_use, trajectory_store_in_use


@dataclass(frozen=True, slots=True)
class RunVerdict:
    """One judgement of a finished run: whether it `passed`, a `score` on the judge's own scale, or both."""

    passed: bool | None
    #: Who or what judged it: a test, a reviewer, a customer's report.
    by: str
    score: float | None = None
    why: str = ""
    given: datetime = field(default_factory=lambda: datetime.now(UTC))
    #: Which of the run's turns it is of, from 1; `None` is the last one when it is given. **Say it in a chat**: by the
    #: time a person complains of an answer, the conversation may have gone on.
    turn: int | None = None

    def __post_init__(self) -> None:
        if not self.by or (self.passed is None and self.score is None):
            raise ValueError("a verdict says who gives it, and whether the run passed or its score")
        if self.score is not None and not math.isfinite(self.score):
            raise ValueError(f"a score is a number, not {self.score}")
        if self.turn is not None and self.turn < 1:
            raise ValueError(f"turns are counted from 1, not {self.turn}")


def record_verdict(scope: tuple[str, ...], run_id: str, verdict: RunVerdict, *,
                   store: TrajectoryStore | None = None) -> None:
    """Add `verdict` to the record of a run that has ended or waits, in the registered store or `store`. It has been
    written when this returns, so it may block: from async code, use `asyncio.to_thread`. Raises `LookupError` when the
    run has no record there, or no such turn, and the store's own error when it cannot be written."""
    store = store_of(store)
    started = [(record["trajectory_id"], about) for record, about in _ours(store, scope, run_id) if "started" in about]
    if not started:
        raise LookupError(f"no run {run_id!r} in {scope!r}")
    root, turns = started[0][0], sum("request" in about for _, about in started)
    if verdict.turn is not None and verdict.turn > turns:
        raise LookupError(f"run {run_id!r} has {turns} turns, and the verdict is of turn {verdict.turn}")
    said = {**asdict(verdict), "given": verdict.given.isoformat()}
    store.append(scope, run_id, {
        "type": "extension", "session_id": run_id, "trajectory_id": root,
        "extension": {"namespace": EXTENSION, "data": Redaction(secret_patterns_in_use()).of({"verdict": said})}})
    store.flush(scope, run_id)


def verdicts_on(scope: tuple[str, ...], run_id: str, *, store: TrajectoryStore | None = None) -> list[RunVerdict]:
    """What the run was judged to be, in the order it was said: the last stands. **None means unknown, not passed.**"""
    return [said for _, about in _ours(store_of(store), scope, run_id) if (said := verdict_in(about)) is not None]


def verdict_in(about: dict[str, Any]) -> RunVerdict | None:
    """The verdict one of the engine's own records holds, if it holds one."""
    said = about.get("verdict")
    return None if said is None else RunVerdict(**{**said, "given": datetime.fromisoformat(said["given"])})


def store_of(given: TrajectoryStore | None) -> TrajectoryStore:
    """The store `given`, or the one in use. Raises `LookupError` when there is neither."""
    store = given or trajectory_store_in_use()
    if store is None:
        raise LookupError("no trajectories are kept: register_trajectory_store, or name a folder in RAG_TRAJECTORY_DIR")
    return store


def _ours(store: TrajectoryStore, scope: tuple[str, ...], run_id: str) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """The run's records of the engine's own, each with what it says."""
    return [(record, record["extension"]["data"]) for record in store.read(scope, run_id)
            if record["type"] == "extension" and record["extension"]["namespace"] == EXTENSION]
