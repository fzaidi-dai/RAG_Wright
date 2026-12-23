"""MR-1 live: the models of the routing pool each complete a tool-calling turn, and report a repeated prompt as cached.

12 calls, about $0.08, nearly all of it Gemini's.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
from langchain_core.messages import HumanMessage, ToolMessage
from langchain_core.tools import tool

from rag_wright.api import agent_chat_model, measure_usage, profile_for

pytestmark = pytest.mark.model

POOL = ("mr_test-deepseek-flash", "mr_test-qwen4-35b", "mr_test-gemini-4-neon")


@tool
def shrinkage_of(fabric: str) -> str:
    """The measured shrinkage of a fabric."""
    return f"{fabric}: 2.7%"


async def _tool_turn(model_id: str) -> tuple[Any, Any]:
    model = agent_chat_model(model_id, trace=False, max_tokens=2000).bind_tools([shrinkage_of])
    messages: list = [HumanMessage("What is the measured shrinkage of cotton poplin? Use the tool.")]
    with measure_usage() as usage:
        messages.append(asked := await model.ainvoke(messages))
        messages += [ToolMessage(shrinkage_of.invoke(call["args"]), tool_call_id=call["id"]) for call in asked.tool_calls]
        answer = await model.ainvoke(messages)
    return answer, usage


async def _repeated(model_id: str) -> list:
    prompt = f"Notes {uuid.uuid4()}. " + " ".join(
        f"Row {n}: cotton poplin, {100 + n % 60} gsm, mill {n % 17}." for n in range(400)) + " Reply with OK."
    model, seen = agent_chat_model(model_id, trace=False, max_tokens=300), []
    for _ in range(2):
        with measure_usage() as usage:
            await model.ainvoke(prompt)
        seen.append(usage)
        await asyncio.sleep(3)
    return seen


def test_EACH_MODEL_COMPLETES_A_TOOL_CALLING_TURN() -> None:
    async def every() -> list:
        return await asyncio.gather(*(_tool_turn(model_id) for model_id in POOL))

    for model_id, (answer, usage) in zip(POOL, asyncio.run(every()), strict=True):
        expected = profile_for(model_id).expected_cost(usage.input_tokens, usage.output_tokens,
                                                       cached_input_tokens=usage.cached_input_tokens)
        print({"model": model_id, "cost": usage.cost_usd, "expected": expected, "answer": str(answer.text)[:80]})
        assert usage.calls == 2 and usage.calls_without_cost == 0 and "2.7" in answer.text, (model_id, answer)
        # routed so that no provider dearer than the profile's price is used
        full = profile_for(model_id).expected_cost(usage.input_tokens, usage.output_tokens)
        assert usage.cost_usd <= full * 1.001, (model_id, usage.cost_usd, full)


def test_A_REPEATED_LONG_PROMPT_REPORTS_ITS_CACHED_TOKENS() -> None:
    async def every() -> list:
        return await asyncio.gather(*(_repeated(model_id) for model_id in POOL))

    found = dict(zip(POOL, asyncio.run(every()), strict=True))
    for model_id, (first, second) in found.items():
        print({"model": model_id, "input": second.input_tokens, "cached": (first.cached_input_tokens, second.cached_input_tokens),
               "cost": (first.cost_usd, second.cost_usd), "served": second.by_model[model_id].served_models})
        assert second.cached_input_tokens <= second.input_tokens
    # a repeat may reach a provider that has not seen the prompt, and is then charged in full: which model's repeat is
    # cached changes from run to run (all but Gemini's, then only Gemini's, on 2026-12-24)
    cached = [pair for pair in found.values() if pair[1].cached_input_tokens > 0]
    assert cached and all(second.cost_usd < first.cost_usd for first, second in cached), found
