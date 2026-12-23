"""WP-2 live: a routed worker on two real models, and the real decision model choosing under a real orchestrator.

About 12 model calls in all, on DeepSeek Flash, Qwen and the decision model.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from typing import Any

import pytest

from rag_wright.harness import AgentDoor, Route, RunOutcome, thread_for, worker_spec
from tests.harness.fabric import FabricFindings, FabricToolSurface, _a_context, _fabric, _resources, _settings

pytestmark = pytest.mark.model

MODELS = {"deepseek": "deepseek-flash", "qwen": "qwen3.8-27b-or"}


def _door(route: Route, entry: str) -> AgentDoor:
    def matcher(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("matcher", "Finds fabric compositions matching a requirement set.",
                           "Call match_compositions once with the requirement, then report the matching ids in `swatches`.",
                           FabricToolSurface().build(context, resources), FabricFindings, ledger=ledger,
                           definition=_fabric(), pattern=route)

    return AgentDoor(definition=dataclasses.replace(_fabric(), workers=(matcher,), routing=None,
                                                    model_id_for=lambda _settings: MODELS["deepseek"]),
                     settings=_settings(),
                     resources_for=lambda _context: _resources(), entry=entry,
                     **({"worker": "matcher"} if entry == "worker" else {}))


def _ask(door: AgentDoor, message: str) -> tuple[Any, Any]:
    door._agent(_a_context(), "live")  # opens the run's tally, held here: a finished run's is dropped
    thread = thread_for(_a_context(), "live")
    spent = door._carried[thread]["spent"].of(thread)
    run = asyncio.run(door.ask(_a_context(), message, run_id="live"))
    print(json.dumps({"outcome": str(run.outcome), "tiers": {name: t.model_calls for name, t in spent.tiers.items()},
                      "patterns": [dataclasses.asdict(p) for p in spent.patterns],
                      "last": str(run.state["messages"][-1].content)[:200]}))
    return run, spent


@pytest.mark.parametrize("member", sorted(MODELS))
def test_A_ROUTED_WORKER_DOES_ITS_TASK_ON_EACH_MODEL(member: str) -> None:
    run, spent = _ask(_door(Route(MODELS, default="deepseek", choose=lambda task: member), "worker"),
                      "Match: cotton poplin, 120 gsm.")

    assert run.outcome is RunOutcome.COMPLETE and run.state["structured_response"].swatches, run.state
    (attempt,) = spent.patterns[0].attempts
    assert (attempt.member, attempt.model_id, attempt.outcome) == (member, MODELS[member], "done"), attempt
    assert attempt.model_calls == spent.tiers[f"matcher/{member}"].model_calls > 0 and attempt.cost_usd > 0, attempt


def test_THE_DECISION_MODEL_CHOOSES_UNDER_A_REAL_ORCHESTRATOR() -> None:
    route = Route(MODELS, default="deepseek", when={
        "deepseek": "The task names one fabric and asks for its matches: a single lookup.",
        "qwen": "The task asks to compare several fabrics or weigh trade-offs between them."})

    run, spent = _ask(_door(route, "orchestrator"), "Which swatches match cotton poplin at 120 gsm?")

    attempt = spent.patterns[0].attempts[0]
    assert run.outcome is RunOutcome.COMPLETE and "poplin" in str(run.state["messages"][-1].content).lower()
    assert attempt.member == "deepseek" and "decision model chose" in attempt.why, attempt
