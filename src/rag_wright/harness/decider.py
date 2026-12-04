"""The routing decider: a decision model asked the harness's routing questions (ADR-0146, HD-4).

**A routing decision is a classification, so it is asked of a model that classifies.** The decision model (Jev,
through the capability layer) answers a `choice` among options or a yes/no per question, calibrated, in under a
second, and its probability is what `Decision.confidence` has been waiting for. Measured on the routing gold sets
(HD-2): it matches the tiers' own model on D1 and B1 and beats it on D2.

**The decision model is the harness's own, so a product registers nothing** (HD-9). The decider registers the engine's
`jev_decision` capability on first use and calls it through the capability layer by name; what it needs is the
engine's configuration, the decision model's profile and credentials (`OPENROUTER_API_KEY` by default).

**Unavailable is an answer, not an error.** No credentials, or a failed call: the decider returns None and the
caller decides as it did before there was a decider. After one failure the run stops asking, and the process warns
once, so a deployment without the decision model's credentials is told once and routes as before.

**A down model is asked once a run** (PS-89). The capability falls back to the profile's `fallback` and says which
answered; the run then asks that model on every tier, through the run's ledger that each tier's decider shares, and the
ledger records which answered, or that none could. Measured live: with the default down, each routed call had asked it
again first, 647 ms a call on a fast refusal and up to the 60 s timeout on a hanging one.

**One record per run** (`run_key`), as the call record and the decision ledger keep theirs: the decision model flips
about 3% of answers between identical calls, so a question asked twice in one run gets the first answer again.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Mapping

logger = logging.getLogger(__name__)

#: The engine capability asked. A product registers it from `engine_capabilities()`, like any engine capability.
CAPABILITY = "jev_decision"
#: The key on a reply's `response_metadata` that carries the route the decider chose and its probability, so the
#: decision ledger can record that probability when the reply settles a decision.
ROUTED = "routed"


@dataclass(frozen=True)
class Routed:
    """A `choice` and the probability the decision model gave it."""

    choice: str
    confidence: float


@dataclass
class _RunRecord:
    answers: dict[str, dict] = field(default_factory=dict)
    unavailable: bool = False
    #: The decision model that answered this run first, asked from then on (PS-89): a model that is down is asked
    #: once a run, not before every call's fallback, and the run keeps one model's calibration.
    model: str | None = None


@dataclass
class Decider:
    """Asks the decision model, caching each run's answers. `model` names a decision-model profile (None: the
    capability's default); `ledger`, the run's `WhatTheRunDecided`, is told which model answered, or that none could
    (PS-89)."""

    model: str | None = None
    runs: dict[str, _RunRecord] = field(default_factory=dict)
    ledger: Any = None

    async def choose(self, run: str, state: str, instructions: str, options: Mapping[str, str]) -> Routed | None:
        """One option of `options` (`{option: what choosing it means}`) for `state`, or None when unavailable."""
        answers = await self._ask(run, state, {"choice": {"type": "choice", "instructions": instructions,
                                                          "criteria": dict(options)}})
        return None if answers is None else answers["choice"]

    async def yes_no(self, run: str, state: Any, questions: Mapping[str, tuple[Any, ...]]) -> dict[str, float] | None:
        """The probability of yes for each question (`{id: (question, what a yes means[, what a no means])}`), asked
        in one call, or None when unavailable. The state and a question may be text or an object whose fields name
        their parts (PS-95)."""
        return await self._ask(run, state, {
            qid: {"type": "noul", "instructions": question, "criteria": {"true": yes, "false": no[0] if no else "no"}}
            for qid, (question, yes, *no) in questions.items()})

    async def _ask(self, run: str, state: Any, questions: dict) -> dict | None:
        """Each question's answer, already read into its value: a `choice` as `Routed`, a yes/no as
        its probability. None when unavailable, including an answer that is not one of the questions' own."""
        from rag_wright.api import ainvoke_model

        record = self.runs.setdefault(run, _RunRecord())
        # the run's ledger is every tier's: what one tier's decider learned, the others' need not learn again (PS-89)
        shared = self.ledger.of(run) if self.ledger is not None else None
        if record.unavailable or (shared is not None and shared.decision_model_unavailable):
            return None
        key = json.dumps([state, questions], sort_keys=True)
        if key in record.answers:
            return record.answers[key]
        model = record.model or (shared.decision_model if shared is not None else None) or self.model
        inputs = {"state": state, "questions": questions, **({"model": model} if model else {})}
        try:
            _ensure_registered()
            out = await ainvoke_model(CAPABILITY, inputs, resources=None)
        except Exception:  # noqa: BLE001 - any failure means "decide as before", never a failed turn
            _warn_once()
            record.unavailable = True
            if shared is not None:  # every model it may ask failed: no tier of the run asks again (PS-89)
                shared.decision_model_unavailable = True
            return None
        try:
            # every question answered, in the shape asked, or the whole answer is unusable
            answers = {qid: _read(out["answers"][qid], question) for qid, question in questions.items()}
        except Exception:  # noqa: BLE001 - an unusable answer stops this decider, as before; the model is not down
            _warn_once()
            record.unavailable = True
            return None
        record.model = record.model or out.get("answered_by")
        if shared is not None:
            shared.decision_model = out.get("answered_by")
        record.answers[key] = answers
        return answers


def _ensure_registered() -> None:
    """The engine's decision model in the catalog, registered from its own manifest if nothing has yet."""
    from rag_wright.api import capability_index, engine_capabilities, register_capability

    if CAPABILITY not in capability_index():
        register_capability(next(m for m in engine_capabilities() if m.slug == CAPABILITY))


_warned = False


def _warn_once() -> None:
    """One warning per process with the reason, so a deployment without the credentials hears it once."""
    global _warned
    if not _warned:
        _warned = True
        logger.warning("decision_model_unavailable: deciding as before", exc_info=True)


def _read(answer: dict, question: dict) -> Any:
    """One answer as its value, or an error when it is not an answer to `question`."""
    if question["type"] == "noul":
        return float(answer["noul"])
    choice = answer["choice"]
    if choice not in question["criteria"]:
        raise ValueError(f"{choice!r} is not one of the options")
    return Routed(choice=choice, confidence=float((answer.get("probabilities") or {}).get(choice, 0.0)))
