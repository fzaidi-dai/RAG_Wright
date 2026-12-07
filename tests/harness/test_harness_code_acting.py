"""A worker may act by writing code (AG-C1, ADR-0161): programmatic tool calling and CodeAct in QuickJS.

The interpreter is `langchain_quickjs`'s, in-process and capability-free. **A call made from code is the harness's
call**: the bridge invokes a tool directly (`tool.arun`), past the agent's tool node, so the harness puts each bridged
call through the worker's own tool middleware -- the run's call record, its budget, its error policy -- and lets the
code reach only the worker's own tools. Driven through `build_chat_agent` with one scripted model for every tier.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import uuid
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from rag_wright.harness import CodeActing, WhatTheRunCalled, WhatTheRunSpent, build_chat_agent, start_run, worker_spec
from tests.harness.fabric import FabricFindings, FabricToolSurface, _a_context, _fabric, _resources, _settings
from tests.harness.precedents import recording


def _call(name: str, args: dict, ident: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": ident, "type": "tool_call"}])


def _coding_worker(acting: CodeActing, **overrides: Any):
    def factory(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("composition_worker", "Lists mills and matches compositions.", "You work in code.",
                           FabricToolSurface().build(context, resources), FabricFindings, ledger=ledger,
                           definition=_fabric(), code=acting, **overrides)
    return factory


def _run(acting: CodeActing, program: str, *, report: dict | None = None):
    """One delegated question; the worker runs `program` in `eval`, then reports. Returns what each call was offered,
    the run's call record and its tally, and the worker's `eval` result."""
    definition = dataclasses.replace(_fabric(), workers=(_coding_worker(acting),), routing=None)
    model, offered = recording(
        _call("task", {"description": "Which mills?", "subagent_type": "orchestrator"}, "c1"),
        _call("task", {"description": "Which mills?", "subagent_type": "composition_worker"}, "o1"),
        _call("eval", {"code": program}, "w1"),
        _call("FabricFindings", report or {"status": "done", "swatches": []}, "w2"),
        AIMessage(content="mill-a and mill-b."),
        AIMessage(content="mill-a and mill-b."),
    )
    seen, spent = WhatTheRunCalled(), WhatTheRunSpent()
    agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=definition, model=model,
                             seen=seen, spent=spent)
    asyncio.run(start_run(agent, _a_context(), message="Which mills?", run_id=uuid.uuid4().hex))
    return offered, seen, spent


def _worker_calls(seen: WhatTheRunCalled) -> list[str]:
    """The worker's calls made from code: its record holds `eval` too, the call that ran the program."""
    return [call.tool for record in seen.tiers.get("composition_worker", {}).values() for call in record.calls
            if call.tool != "eval"]


def _worker_spent(spent: WhatTheRunSpent) -> Any:
    (run,) = spent.runs.values()
    return run.tiers["composition_worker"]


def test_A_PTC_WORKER_IS_OFFERED_ITS_TOOLS_AND_EVAL() -> None:
    offered, _seen, _spent = _run(CodeActing(mode="ptc"), "1")

    worker = next(names for names in offered if "eval" in names)
    assert {"eval", "list_mills", "match_compositions"} <= set(worker), worker


def test_A_CODEACT_WORKER_ACTS_ONLY_THROUGH_CODE() -> None:
    offered, _seen, _spent = _run(CodeActing(mode="codeact"), "1")

    worker = next(names for names in offered if "eval" in names)
    assert "eval" in worker and not {"list_mills", "match_compositions"} & set(worker), worker


def test_A_CALL_MADE_FROM_CODE_IS_THE_RUNS_CALL() -> None:
    """Recorded in the run's call record and counted in its tally, though the result never entered the context."""
    program = "const m = await tools.listMills({}); const c = await tools.matchCompositions({requirements: 'poplin'}); m.mills.length"
    _offered, seen, spent = _run(CodeActing(mode="codeact"), program)

    assert _worker_calls(seen) == ["list_mills", "match_compositions"], _worker_calls(seen)
    assert _worker_spent(spent).tool_calls >= 3, "eval and the two calls it made are the worker's tool calls"


def test_A_PROGRAM_PAST_ITS_CALL_CAP_IS_STOPPED_AND_TOLD() -> None:
    program = "for (let i = 0; i < 5; i++) { await tools.matchCompositions({requirements: 'r' + i}); } 'done'"
    _offered, seen, _spent = _run(CodeActing(mode="codeact", calls_per_program=3), program)

    assert len(_worker_calls(seen)) == 3, _worker_calls(seen)


def test_CODE_REACHES_ONLY_ITS_OWN_TIERS_TOOLS() -> None:
    """PS-84 holds: a worker's program cannot call a tool the worker does not hold."""
    def narrow(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("composition_worker", "Matches compositions.", "You work in code.",
                           FabricToolSurface().build(context, resources, only=["fabric.match_compositions"]),
                           FabricFindings, ledger=ledger, definition=_fabric(), code=CodeActing(mode="codeact"))

    def mills(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("mill_worker", "Lists mills.", "You list mills.",
                           FabricToolSurface().build(context, resources, only=["fabric.list_mills"]),
                           FabricFindings, ledger=ledger, definition=_fabric())

    definition = dataclasses.replace(_fabric(), workers=(narrow, mills), routing=None)
    model, _offered = recording(
        _call("task", {"description": "Which mills?", "subagent_type": "orchestrator"}, "c1"),
        _call("task", {"description": "Which mills?", "subagent_type": "composition_worker"}, "o1"),
        _call("eval", {"code": "await tools.listMills({})"}, "w1"),
        _call("FabricFindings", {"status": "done", "swatches": []}, "w2"),
        AIMessage(content="none."), AIMessage(content="none."))
    seen = WhatTheRunCalled()
    agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=definition, model=model, seen=seen)
    run = asyncio.run(start_run(agent, _a_context(), message="Which mills?", run_id=uuid.uuid4().hex))

    assert "list_mills" not in _worker_calls(seen)
    assert run.state["messages"][-1].content == "none."


def test_A_MODE_A_MODELS_PROFILE_DOES_NOT_ALLOW_FALLS_BACK_TO_REACT(caplog: pytest.LogCaptureFixture) -> None:
    from rag_wright.api import ModelProfile
    from rag_wright.harness.code import code_mode_for

    plain = ModelProfile(model_id="plain-model")
    coder = ModelProfile(model_id="coding-model", code_modes=frozenset({"react", "ptc", "codeact"}))

    with caplog.at_level(logging.WARNING):
        assert code_mode_for(CodeActing(mode="codeact"), plain) == "react"
    assert "plain-model" in caplog.text and "codeact" in caplog.text
    assert code_mode_for(CodeActing(mode="codeact"), coder) == "codeact"
    assert code_mode_for(CodeActing(mode="ptc"), None) == "ptc", "a model passed in has no profile and is trusted"


def test_NO_CODE_SETTING_IS_REACT_AND_ADDS_NO_INTERPRETER() -> None:
    spec = worker_spec("w", "d", "p", FabricToolSurface().build(_a_context(), _resources()), FabricFindings,
                       definition=_fabric())

    assert "code_acting" not in spec
    assert not any(type(m).__name__ == "CodeInterpreterMiddleware" for m in spec["middleware"])


def test_AN_UNKNOWN_MODE_IS_REFUSED() -> None:
    with pytest.raises(ValueError, match="mode"):
        CodeActing(mode="rlm-but-not-yet")  # type: ignore[arg-type]
