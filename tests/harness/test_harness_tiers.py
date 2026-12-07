"""The three tiers, and which operations each one holds.

Ported from RuleWright under ADR-0139's handover (PS-48g); the substrate is `rag_wright.harness.tiers`, driven
through the fabric product. RuleWright's tests of its own classification (which of its operations need planning,
and why), its operations' signatures and its prompts stay in RuleWright: those are the product's judgements.

**Every operation is a worker's** (ADR-0160): the chat-manager holds no product tool (`test_harness_chat_only.py`)
and the orchestrator plans from the workers' descriptions and calls none (PS-84, `test_harness_orchestrator_plans.py`).
"""

from __future__ import annotations


import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langgraph.prebuilt.tool_node import ToolRuntime

from rag_wright.harness.tiers import (
    build_orchestrator,
    orchestrator_subagent,
    worker_operations,
)
from tests.harness.fabric import (
    FABRIC_EXPOSED,
    FabricContext,
    _a_context,
    _fabric,
    _resources,
    _settings,
    scripted,
)


def _card() -> dict:
    return orchestrator_subagent(_a_context(), _resources(), _settings(), definition=_fabric(),
                                 model=scripted(AIMessage(content="never invoked")))


# --- the orchestrator -------------------------------------------------------------------------------------


def test_THE_ORCHESTRATOR_IS_A_COMPILED_SUBAGENT_ON_THE_CHAT_MANAGER() -> None:
    """**Compiled, not a `SubAgent` spec**: a spec would have the parent build it, and the orchestrator's own
    middleware and workers would be the parent's to supply."""
    card = _card()

    assert set(card) == {"name", "description", "runnable"}, f"not a CompiledSubAgent: {sorted(card)}"
    assert card["name"] == "orchestrator"
    assert card["description"] == _fabric().prompts.orchestrator_description
    assert hasattr(card["runnable"], "ainvoke")


def test_THE_ORCHESTRATOR_DECLARES_THE_PRODUCTS_CONTEXT_SCHEMA() -> None:
    """Declared rather than inherited, so the tier can be driven DIRECTLY -- which `start_run` refuses
    without the schema."""
    assert _card()["runnable"].context_schema is FabricContext


@pytest.mark.asyncio
async def test_THE_SCOPE_REACHES_A_TOOL_INSIDE_THE_ORCHESTRATOR() -> None:
    """**The framework carries context across a compiled boundary; this proves the tier is wired to use it.** A
    `context_schema` omitted here would lose the scope exactly where it need not be lost."""
    seen: list = []

    @tool
    def probe(note: str, runtime: ToolRuntime[FabricContext]) -> str:
        """Record the scope this tier sees."""
        seen.append(runtime.context.scope)
        return "ok"

    context = _a_context()
    orchestrator = build_orchestrator(
        context, _resources(), _settings(), definition=_fabric(), tools=[probe],
        model=scripted(AIMessage(content="", tool_calls=[{"name": "probe", "args": {"note": "x"}, "id": "1",
                                                          "type": "tool_call"}]),
                       AIMessage(content="done")))

    await orchestrator.ainvoke({"messages": [{"role": "user", "content": "go"}]}, context=context)

    assert seen == [("acme-mills", "ss26", "resort")], f"the orchestrator's tool woke with {seen}"


# --- what the workers hold ---------------------------------------------------------------------------------


def test_THE_WORKER_HOLDS_EVERY_OPERATION_THE_PRODUCT_EXPOSES() -> None:
    held = worker_operations(_fabric(), _a_context())

    assert held == set(FABRIC_EXPOSED), f"the worker holds {sorted(held)}"
