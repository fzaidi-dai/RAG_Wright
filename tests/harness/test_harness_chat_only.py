"""The chat-manager talks, delegates and relays; it holds no product tool (CM-1, ADR-0160).

Measured in TexWright (its ADR-0060): a chat-manager holding even one product tool resolved requests itself and
rarely delegated (0 of 10 until the last query tool moved), refused from a schema it could read, and duplicated what
the workers held. So every operation a product exposes is a worker's, and the conversation tier is built with the
same fixed tools whatever the product.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from langchain_core.messages import AIMessage

import rag_wright.harness as harness
from rag_wright.harness import CHAT_MANAGER_PROMPT, build_chat_agent
from tests.harness.fabric import _a_context, _fabric, _resources, _settings, scripted

#: What every chat-manager holds, whatever the product: ask, delegate, and the framework's own files and memory.
CHAT_TOOLS = {"ask_the_user", "task"}


def _tool_names(agent) -> set[str]:
    node = agent.get_graph().nodes["tools"].data
    return set(node.tools_by_name)


def test_THE_CHAT_MANAGER_HOLDS_NO_PRODUCT_TOOL() -> None:
    agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=_fabric(),
                             model=scripted(AIMessage(content="never invoked")))
    names = _tool_names(agent)
    product = {t.name for t in _fabric().surface.build(_a_context(), _resources())}

    assert CHAT_TOOLS <= names, f"the chat-manager cannot ask or delegate: {sorted(names)}"
    assert not names & product, f"the chat-manager holds product tools: {sorted(names & product)}"


def test_AN_EXPOSED_OPERATION_NO_WORKER_HOLDS_IS_REFUSED() -> None:
    """Nothing could run it: the chat-manager holds no product tool and the orchestrator calls none."""
    definition = replace(_fabric(), workers=())

    with pytest.raises(ValueError, match="no worker holds"):
        build_chat_agent(_a_context(), _resources(), _settings(), definition=definition,
                         model=scripted(AIMessage(content="never invoked")))


def test_A_DEFINITION_HAS_NO_PLANNING_SPLIT_TO_DECLARE() -> None:
    assert "planning" not in {f for f in _fabric().__dataclass_fields__}


def test_THE_TIER_SPLIT_HELPERS_ARE_GONE_FROM_THE_PUBLIC_TIER() -> None:
    assert not {"chat_manager_tools", "direct_names", "TheReportIsTheAnswer"} & set(harness.__all__)


def test_THE_ENGINE_WRITES_THE_CHAT_MANAGERS_ROLE_AND_THE_PRODUCT_ADDS_TO_IT() -> None:
    """The role is the same for every product, so it is the engine's; a product adds its vocabulary and screens."""
    from rag_wright.harness.agent import chat_prompt

    prompt = chat_prompt(_fabric())

    assert prompt.startswith(CHAT_MANAGER_PROMPT)
    assert _fabric().prompts.chat in prompt
    assert "delegate" in CHAT_MANAGER_PROMPT.lower() and "ask_the_user" in CHAT_MANAGER_PROMPT
