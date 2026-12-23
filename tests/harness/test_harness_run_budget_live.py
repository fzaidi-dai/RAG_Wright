"""WP-1 live: two real workers dispatched in one turn are held to the run's budget together.

The planning tiers are scripted, so both workers start at once every time; the workers run on the engine's default
model. With room, both finish. With one call left, one real call is made. About 5 model calls in all.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from rag_wright.harness import RunBudget, WhatTheRunSpent, build_chat_agent, start_run, thread_for, worker_spec
from rag_wright.models.profiles import ModelRole, model_for
from tests.harness.fabric import FabricFindings, FabricToolSurface, _a_context, _fabric, _resources, _settings, scripted
from tests.harness.precedents import _delegate

pytestmark = pytest.mark.model

NAMES = ("worker_1", "worker_2")


def _named(name: str) -> Any:
    return lambda context, resources, ledger=None: worker_spec(
        name, "Finds fabric compositions matching a requirement set.",
        "Call match_compositions once with the requirement, then report the matching ids in `swatches`.",
        FabricToolSurface().build(context, resources), FabricFindings, ledger=ledger, definition=_fabric(),
        model_id=model_for(ModelRole.GENERAL))


@pytest.mark.parametrize(("model_calls", "all_finish"), [(30, True), (7, False)])
def test_TWO_REAL_WORKERS_TOGETHER_STAY_WITHIN_THE_SHARE(model_calls: int, all_finish: bool) -> None:
    both = AIMessage(content="", tool_calls=[
        {"name": "task", "id": f"t-{name}", "type": "tool_call",
         "args": {"description": "Match: cotton poplin, 120 gsm.", "subagent_type": name}} for name in NAMES])
    definition = dataclasses.replace(_fabric(), workers=tuple(_named(name) for name in NAMES), routing=None,
                                     budget=RunBudget(model_calls=model_calls, reserve=2))
    spent = WhatTheRunSpent()
    agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=definition, spent=spent,
                             model=scripted(_delegate("Match poplin."), both, AIMessage(content="Matched."),
                                            AIMessage(content="Matched.")))

    run = asyncio.run(start_run(agent, _a_context(), message="Match poplin twice."))

    workers = [spent.of(thread_for(_a_context(), run.run_id)).of(name) for name in NAMES]
    print(json.dumps([dataclasses.asdict(worker) for worker in workers]))
    calls = sum(worker.model_calls for worker in workers)
    if all_finish:
        assert calls >= 4 and not any(worker.stopped_by_budget for worker in workers), workers
    else:
        assert calls == 1 and any(worker.stopped_by_budget for worker in workers), workers
    assert all(worker.input_tokens for worker in workers if worker.model_calls), workers
