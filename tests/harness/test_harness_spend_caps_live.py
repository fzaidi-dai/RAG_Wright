"""MR-7 live: real calls hold and settle at the provider's own cost, decision model included, and a cap reached stops the
run or keeps a cascade from its stronger model (about 12 calls, $0.01)."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import uuid
from pathlib import Path
from typing import Any

import pytest

from rag_wright.api import SpendCap, SpendLimits, SqliteSpend, measure_usage, spend_scope
from rag_wright.harness import AgentDoor, Cascade, Route, RoutePolicy, RunOutcome, TaskKind, worker_spec
from rag_wright.models.spend import hold
from tests.harness.fabric import FabricFindings, FabricToolSurface, _a_context, _fabric, _resources, _settings

pytestmark = pytest.mark.model

QWEN, GEMINI = "mr_test-qwen4-35b", "mr_test-gemini-4-neon"
KINDS = {"lookup": TaskKind(when="Finding fabrics by composition or weight."), "other": TaskKind(when="Anything else.")}


def _run(limits: SpendLimits, pattern: Any) -> tuple[Any, Any]:
    def matcher(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("matcher", "Finds fabric compositions matching a requirement set.",
                           "Call match_compositions with the requirement, then report the matching ids in `swatches`.",
                           FabricToolSurface().build(context, resources), FabricFindings, ledger=ledger,
                           definition=_fabric(), pattern=pattern)

    door = AgentDoor(definition=dataclasses.replace(_fabric(), workers=(matcher,), routing=None,
                                                    model_id_for=lambda _settings: QWEN),
                     settings=_settings(), resources_for=lambda _context: _resources(), entry="worker", worker="matcher",
                     spend=limits)
    with measure_usage() as used:
        run = asyncio.run(door.ask(_a_context(), "Match: cotton poplin, 120 gsm.", run_id=f"live-{uuid.uuid4().hex[:8]}"))
    print(json.dumps({"outcome": str(run.outcome), "calls": used.calls, "cost": used.cost_usd,
                      "models": list(used.by_model), "last": str(run.state["messages"][-1].content)[:240],
                      "caps": [(str(s.cap), s.spent_usd, s.held_usd) for s in limits.status(_a_context())]}))
    return run, used


def test_WHAT_THE_STORE_COUNTS_IS_WHAT_THE_PROVIDERS_CHARGED(tmp_path: Path) -> None:
    limits = SpendLimits(caps=(SpendCap(0.5, "day"), SpendCap(0.2, "month", model=QWEN, of="tenant")),
                         store=SqliteSpend(tmp_path / "spend.db"))
    route = Route({"qwen": QWEN, "deepseek": "mr_test-deepseek-flash"}, default="qwen", choose=RoutePolicy(kinds=KINDS))
    run, used = _run(limits, route)
    every, qwen = limits.status(_a_context())
    assert run.outcome is RunOutcome.COMPLETE and used.calls >= 3 and not used.calls_without_cost
    assert every.spent_usd == pytest.approx(used.cost_usd, abs=1e-7) and every.held_usd == 0
    assert qwen.spent_usd == pytest.approx(used.by_model[QWEN].cost_usd, abs=1e-7) and qwen.spent_usd < every.spent_usd


def test_A_CAP_TOO_SMALL_FOR_ONE_CALL_STOPS_THE_RUN_BEFORE_IT_IS_SENT(tmp_path: Path) -> None:
    limits = SpendLimits(caps=(SpendCap(0.0001, "day"),), store=SqliteSpend(tmp_path / "spend.db"))
    run, used = _run(limits, None)
    assert run.outcome is RunOutcome.NOTHING_CAME_BACK and used.calls == 0
    assert "$0.00 a day" not in run.state["messages"][-1].content, "a cap under a cent is named in full"


def test_A_CASCADE_KEEPS_FROM_A_STRONGER_MODEL_WHOSE_MONEY_IS_SPENT(tmp_path: Path) -> None:
    limits = SpendLimits(caps=(SpendCap(1, "month", model=GEMINI),), store=SqliteSpend(tmp_path / "spend.db"))
    with spend_scope(limits, _a_context()):
        hold(GEMINI, 0.9).settle(0.9)
    _finished, used = _run(limits, Cascade({"cheap": QWEN, "strong": GEMINI}, check=lambda answer: "not good enough",
                                           repeat_safe=True))
    assert GEMINI not in used.by_model
