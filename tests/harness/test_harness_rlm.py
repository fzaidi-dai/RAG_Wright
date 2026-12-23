"""RLM as a code-acting mode (AG-C4, ADR-0161): a worker's program asks a model about the pieces it chooses.

`rlm` is `codeact` plus `llm_query` and `llm_query_batch`, the one sub-model call the engine's RLM capabilities use
(`rag_wright.api.SubQueries`). Each sub-call is one of the tier's model calls, refused past its share; a batch streams
X/N progress as run events. In both runtimes: QuickJS, and Python in a sandbox profile over the tool bridge.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import uuid
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from rag_wright.harness import (CodeActing, HostCopy, RunBudget, SandboxProfile, WhatTheRunSpent, build_chat_agent,
                                register_output_store, register_sandbox_backend, register_sandbox_profile, start_run,
                                worker_spec)
from rag_wright.harness.budget import SpendTheRunBudget
from rag_wright.harness.events import translate
from tests.harness.fabric import FabricFindings, FabricToolSurface, _a_context, _fabric, _resources, _settings
from tests.harness.precedents import recording
from tests.harness.sandboxes import FakeSandboxes, MemoryStore

SUB = "sub-model-for-tests"


class Upper:
    """The sub-model: answers a prompt with it in capitals, and counts what it was asked."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    async def ainvoke(self, prompt: str) -> AIMessage:
        self.asked.append(prompt)
        return AIMessage(content=prompt.upper(), usage_metadata={"input_tokens": 3, "output_tokens": 2,
                                                                 "total_tokens": 5})


@pytest.fixture
def sub(monkeypatch: pytest.MonkeyPatch) -> Upper:
    """`CodeActing(sub_model=SUB)` asks this, not a provider."""
    from rag_wright.harness import models

    upper, real = Upper(), models.agent_chat_model
    monkeypatch.setattr(models, "agent_chat_model",
                        lambda settings, model_id: upper if model_id == SUB else real(settings, model_id))
    return upper


def _call(name: str, args: dict, ident: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": ident, "type": "tool_call"}])


def _run(acting: CodeActing, tool: str, program: str, *, budget: RunBudget | None = None):
    def worker(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("composition_worker", "Reads many reports.", "You work in code.",
                           FabricToolSurface().build(context, resources), FabricFindings, ledger=ledger,
                           definition=_fabric(), code=acting)

    definition = dataclasses.replace(_fabric(), workers=(worker,), routing=None,
                                     **({"budget": budget} if budget else {}))
    model, offered = recording(
        _call("task", {"description": "Summarise.", "subagent_type": "orchestrator"}, "c1"),
        _call("task", {"description": "Summarise.", "subagent_type": "composition_worker"}, "o1"),
        _call(tool, {"code": program}, "w1"),
        _call("FabricFindings", {"status": "done", "swatches": []}, "w2"),
        AIMessage(content="done."), AIMessage(content="done."))
    spent = WhatTheRunSpent()
    agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=definition, model=model, spent=spent)
    run = asyncio.run(start_run(agent, _a_context(), message="Summarise.", run_id=uuid.uuid4().hex))
    return run, offered, spent


def _worker(spent: WhatTheRunSpent) -> Any:
    (run,) = spent.runs.values()
    return run.tiers["composition_worker"]


def test_AN_RLM_WORKER_ACTS_THROUGH_CODE_WITH_LLM_QUERY(sub: Upper) -> None:
    _ran, offered, _spent = _run(CodeActing(mode="rlm", sub_model=SUB), "eval", "1")

    worker = next(names for names in offered if "eval" in names)
    assert "eval" in worker and not {"list_mills", "llm_query", "llm_query_batch"} & set(worker), worker


def test_A_PROGRAMS_SUB_CALLS_ARE_ANSWERED_IN_ORDER_AND_ARE_THE_TIERS_MODEL_CALLS(sub: Upper) -> None:
    program = ("const parts = await tools.llmQueryBatch({prompts: ['mill a', 'mill b', 'mill c']});"
               " const one = await tools.llmQuery({prompt: 'summary'}); JSON.stringify([...parts, one])")
    _ran, _offered, plain = _run(CodeActing(mode="codeact"), "eval", "1")
    _ran, _offered, spent = _run(CodeActing(mode="rlm", sub_model=SUB), "eval", program)

    assert sorted(sub.asked) == ["mill a", "mill b", "mill c", "summary"], sub.asked
    assert _worker(spent).model_calls == _worker(plain).model_calls + 4, "each sub-call is one of the tier's calls"
    assert _worker(spent).output_tokens >= 8


def test_A_SUB_CALL_PAST_THE_TIERS_SHARE_IS_REFUSED_NOT_MADE(sub: Upper) -> None:
    from rag_wright.api import SubQueries, SubQueryRefused

    spent = WhatTheRunSpent()
    budget = SpendTheRunBudget(spent, RunBudget(model_calls=7, reserve=1), tier="composition_worker", depth=2)
    meter = budget.meter("run-1")
    queries = SubQueries(sub)

    async def ask() -> list[str]:
        return [await queries.query(f"p{i}", meter=meter) for i in range(10)]

    with pytest.raises(SubQueryRefused, match="budget ran out"):
        asyncio.run(ask())
    assert len(sub.asked) == 5 and spent.of("run-1").of("composition_worker").stopped_by_budget, sub.asked


def test_A_BATCHS_SUB_CALLS_IN_FLIGHT_COUNT_TOWARDS_THE_SHARE() -> None:
    """Sub-calls made together are held to the share as calls made in turn are, and a failed one is given back (WP-1)."""
    from rag_wright.api import SubQueries, SubQueryRefused

    spent = WhatTheRunSpent()
    meter = SpendTheRunBudget(spent, RunBudget(model_calls=7, reserve=1), tier="w", depth=2).meter("run-1")
    asked: list[str] = []

    class Slow:
        async def ainvoke(self, prompt: str) -> AIMessage:
            asked.append(prompt)
            await asyncio.sleep(0.01)
            if prompt == "fails":
                raise TimeoutError("the provider went quiet")
            return AIMessage(content=prompt.upper())

    queries = SubQueries(Slow())
    with pytest.raises(TimeoutError):
        asyncio.run(queries.query("fails", meter=meter))
    assert spent.of("run-1").of("w").model_calls == 0

    async def together() -> list:
        return await asyncio.gather(*(queries.query(f"p{i}", meter=meter) for i in range(8)), return_exceptions=True)

    answers = asyncio.run(together())
    assert len(asked) == 1 + 5 and spent.of("run-1").of("w").model_calls == 5, asked
    assert sum(isinstance(answer, SubQueryRefused) for answer in answers) == 3


def test_A_BATCHS_PROGRESS_IS_A_RUN_EVENT() -> None:
    (event,) = translate((), "custom", {"progress": {"of": "llm_query_batch", "done": 2, "total": 3}})
    assert event.name == "progress" and event.data["done"] == 2 and event.data["total"] == 3
    assert translate((), "custom", {"type": "subagent", "phase": "start"}) == []


def test_AN_RLM_WORKER_IN_A_SANDBOX_CALLS_LLM_QUERY_FROM_PYTHON(sub: Upper, monkeypatch: pytest.MonkeyPatch) -> None:
    from rag_wright.harness import sandbox

    register_sandbox_backend("fake", FakeSandboxes())
    register_output_store("rlm-store", MemoryStore())
    register_sandbox_profile(SandboxProfile(name="py-rlm", provider="fake", outputs=HostCopy(store="rlm-store")))
    results: list[dict] = []
    real = sandbox.SandboxedPython.run

    async def keeping(self: Any, code: str, **where: Any) -> dict:
        results.append(await real(self, code, **where))
        return results[-1]

    monkeypatch.setattr(sandbox.SandboxedPython, "run", keeping)
    _run(CodeActing(mode="rlm", runtime="sandbox", sandbox="py-rlm", sub_model=SUB), "run_python",
         "import json\nfrom tools import llm_query, llm_query_batch\n"
         "print(json.dumps(llm_query_batch(prompts=['a', 'b']) + [llm_query(prompt='c')]))")

    (result,) = results
    assert json.loads(result["stdout"]) == ["A", "B", "C"], result


def test_RLM_NEEDS_A_MODEL_FOR_ITS_SUB_CALLS() -> None:
    from rag_wright.harness.code import with_its_code

    spec = worker_spec("composition_worker", "Reads.", "You work in code.", [], FabricFindings, definition=_fabric(),
                       code=CodeActing(mode="rlm"))
    with pytest.raises(ValueError, match="llm_query"):
        with_its_code(spec, profile=None)
