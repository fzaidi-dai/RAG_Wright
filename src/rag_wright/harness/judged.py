"""The answers people or checks judged wrong, or right, read back from the runs' own records: what an eval is made of.

**A turn, and not a run, is what was right or wrong**: what was asked, what had been said before, and what the agent
answered. The record is read up to the verdict, so what came after it is not taken for what was judged.

**These are candidates, not gold.** That an answer was wrong does not say what is right: a person or a check in code
does. And they are the tenant's own: `cross_tenant_use` says whether one may serve anyone else.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Any

from rag_wright.api import TrajectoryStore
from rag_wright.harness.trajectories import EXTENSION
from rag_wright.harness.verdicts import RunVerdict, store_of, verdict_in

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class JudgedTurn:
    """One turn of a run, with the last verdict on it."""

    scope: tuple[str, ...]
    run_id: str
    #: Which of the run's turns, from 1.
    turn: int
    #: What was asked, as the agent was given it.
    request: str
    #: The turns before it: what each asked, and what was answered.
    earlier: tuple[tuple[str, str], ...]
    #: What the agent asked a person during it, and what they said; empty while nobody has.
    asked: tuple[tuple[str, str], ...]
    #: Its last word to whoever asked, or as JSON, the report it ended on. Empty when it had none.
    answer: str
    verdict: RunVerdict
    #: Whether every part of the run may be used for anyone but its tenant.
    cross_tenant_use: bool
    #: The other runs, of the same scope, where the same was asked and judged the same.
    repeats: tuple[str, ...] = ()

    @property
    def id(self) -> str:
        """The same for the same request after the same earlier ones, in the same scope, whatever the run."""
        return _named(self.scope, [*(request for request, _ in self.earlier), self.request])

    @property
    def conversation(self) -> str:
        """The same for every turn of a conversation, and for others that began with the same request."""
        return _named(self.scope, [self.earlier[0][0] if self.earlier else self.request])


def _named(scope: tuple[str, ...], requests: list[str]) -> str:
    alike = [" ".join(request.split()).casefold() for request in requests]
    return hashlib.sha256(json.dumps([scope, alike]).encode()).hexdigest()[:16]


def judged_turns(scope: tuple[str, ...], *, passed: bool = False, store: TrajectoryStore | None = None,
                 limit: int = 100) -> list[JudgedTurn]:
    """The turns whose last verdict says they did not pass, or with `passed=True` that they did, of `scope` and of the
    narrower scopes in it, from at most `limit` runs, the latest first. The same request after the same earlier ones is
    one turn, its latest, with the others' run ids in `repeats`. A turn nobody has judged is in neither list.

    Reads each run's record, so it may block: from async code, use `asyncio.to_thread`."""
    if not scope:
        raise ValueError("an empty scope is every tenant's")
    kept = store_of(store)
    found: dict[str, JudgedTurn] = {}
    for within, run_id in kept.judged(scope, passed=passed, limit=limit):
        for turn in _turns_judged(kept, within, run_id):
            if turn.verdict.passed is not passed:
                continue
            latest = found.setdefault(turn.id, turn)
            if run_id not in (latest.run_id, *latest.repeats):
                found[turn.id] = replace(latest, repeats=(*latest.repeats, run_id))
    return list(found.values())


@dataclass(slots=True)
class _Turn:
    request: str
    answer: str = ""
    #: By the question's action.
    asked: dict[str, tuple[str, str]] = field(default_factory=dict)
    #: The report each agent's last step may be: a call, and its last word only if the turn then completes.
    reports: dict[str, str] = field(default_factory=dict)


def _turns_judged(store: TrajectoryStore, scope: tuple[str, ...], run_id: str) -> list[JudgedTurn]:
    turns: list[_Turn] = []
    judged: dict[int, JudgedTurn] = {}
    root, for_others = None, True
    #: The run's own agent, and with a pattern, the members its work is done by.
    speakers: set[str] = set()

    def whole(held: dict[str, Any], name: str) -> Any:
        """`held[name]`, or where the record has only its beginning, all of it."""
        cut = ((held.get("modified_fields") or {}).get(name) or {}).get("truncation")
        if cut is None:
            return held.get(name)
        return store.kept(scope, run_id, cut["blob"]["digest"].removeprefix("urn:sha256:")).decode()

    for record in store.read(scope, run_id):
        ours = record["extension"]["data"] if (record.get("extension") or {}).get("namespace") == EXTENSION else {}
        if "started" in ours:
            root = root or record["trajectory_id"]
            speakers.add(root)
            for_others = for_others and ours.get("cross_tenant_use") is True
            if "request" in ours:
                turns.append(_Turn(whole(ours["request"], "text")))
        elif (verdict := verdict_in(ours)) is not None and verdict.passed is not None:
            of = verdict.turn or len(turns)
            if not 0 < of <= len(turns):
                logger.warning("harness_judged_turn_unknown: run %s does not say what was asked", run_id)
                continue
            one = turns[of - 1]
            judged[of] = JudgedTurn(scope, run_id, of, one.request, tuple((t.request, t.answer) for t in turns[:of - 1]),
                                    tuple(one.asked.values()), one.answer, verdict, False)
        elif turns and record["type"] == "event":
            speaker, about = record["trajectory_id"], record["event"].get("trajectory") or {}
            if (about.get("parent_trajectory_id") == root and about.get("parent_reason") == "subagent"
                    and "parent_action_id" not in about):  # a model asked on the side, a judge say, speaks for nobody
                speakers.add(speaker)
            if speaker in turns[-1].reports and (about.get("extensions") or {}).get(EXTENSION, {}).get("returned"):
                turns[-1].reports = {speaker: turns[-1].reports[speaker]}  # the attempt whose answer a vote returned
            if speaker in speakers:
                _heard(turns[-1], speaker, record["event"], whole)
            if speaker == root and about.get("status") == "completed" and turns[-1].reports:
                turns[-1].answer = turns[-1].reports.get(root) or list(turns[-1].reports.values())[-1]
    return [replace(turn, cross_tenant_use=for_others) for turn in judged.values()]


def _heard(turn: _Turn, speaker: str, event: dict[str, Any], whole: Any) -> None:
    """Take in one event of an agent that speaks for the run."""
    step, action = event.get("step") or {}, event.get("action") or {}
    if action.get("action_id") in turn.asked and action.get("output"):
        question, _ = turn.asked[action["action_id"]]
        turn.asked[action["action_id"]] = (question, _said(action["output"], whole))
    if step.get("source") != "agent":
        return
    actions = step.get("actions") or []
    questions = {one["action_id"]: (one["arguments"]["question"], "") for one in actions if one["type"] == "user_interaction"}
    turn.asked.update(questions)
    if questions:
        return
    turn.reports.pop(speaker, None)
    if actions:
        held = whole(actions[-1], "arguments")
        turn.reports[speaker] = held if isinstance(held, str) else json.dumps(held, ensure_ascii=False)
    elif said := _said(step.get("content") or [], whole):
        turn.answer = said


def _said(parts: Iterable[dict[str, Any]], whole: Any) -> str:
    return "\n".join(whole(part, "text") if part["type"] == "text" else json.dumps(part["data"], ensure_ascii=False)
                     for part in parts if part["type"] in ("text", "data"))
