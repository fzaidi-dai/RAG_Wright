"""A refused tool call on a real model (TexWright's request, 2026-12-19): the recording keeps the refusal as
`status: "error"`, and `reached_elsewhere_after_a_refusal` reads the calls that followed it. A handful of cheap
OpenRouter calls."""
from __future__ import annotations

import pytest

from types import SimpleNamespace

from rag_wright.harness import RecordTheContext, reached_elsewhere_after_a_refusal
from rag_wright.harness.models import GenerationRecorder
from rag_wright.models.profiles import ModelRole, model_for
from rag_wright.models.seam import build_model

pytestmark = pytest.mark.model

MODEL = model_for(ModelRole.GENERAL)


async def test_a_refusal_on_a_real_model_is_recorded_and_read():
    from langchain.agents import create_agent
    from langchain.agents.middleware import ToolErrorMiddleware
    from langchain_core.tools import tool as make_tool

    @make_tool
    def read_case(case: str) -> str:
        """Read one recorded case by its number."""
        raise LookupError(f"no case {case} is recorded; the recorded cases are 3015 and 3016")

    @make_tool
    def search_reports(query: str) -> str:
        """Search the lab reports by free text."""
        return "[]"

    recording: dict = {}
    agent = create_agent(build_model(MODEL), tools=[read_case, search_reports],
                         system_prompt="You answer questions about recorded cases with your tools.",
                         middleware=[ToolErrorMiddleware(on_error=lambda error, _request: str(error)),
                                     RecordTheContext(recording, "refusal-live")])
    # Traced like a harness run: an agent built here has no recorder of its own.
    await agent.ainvoke({"messages": [{"role": "user", "content": "What does case 9999 say about shrinkage?"}]},
                        config={"callbacks": [GenerationRecorder(SimpleNamespace(), MODEL)]})

    history = [*recording["turns"][-1]["messages"], *recording["turns"][-1]["said"]]
    refusals = [m for m in history if m["role"] == "tool" and m.get("status") == "error"]
    after = [c["name"] for m in history[history.index(refusals[0]) + 1:] for c in m.get("tool_calls") or []]
    gap = reached_elsewhere_after_a_refusal()(recording)
    print(f"\nlive refusal run (cost in Langfuse): calls after the refusal: {after}; "
          f"detector: {gap}")
    assert refusals and refusals[0]["name"] == "read_case", "the refusal was not recorded as one"
    assert bool(gap) == any(name != "read_case" for name in after)


async def test_a_bulk_call_on_a_real_model_with_supplied_ids_is_not_a_guess():
    """`guessed_identifiers` over a list argument a real model wrote: the ids came from the question, so nothing is
    reported (TexWright, 2026-12-19: every honest bulk call was)."""
    from langchain.agents import create_agent
    from langchain_core.tools import tool as make_tool

    from rag_wright.harness import guessed_identifiers

    @make_tool
    def compare_cases(case_numbers: list[str]) -> str:
        """Compare several recorded cases, given their numbers."""
        return "both cases shrank under 3%"

    recording: dict = {}
    agent = create_agent(build_model(MODEL), tools=[compare_cases],
                         system_prompt="You answer questions about recorded cases with your tools.",
                         middleware=[RecordTheContext(recording, "bulk-live")])
    await agent.ainvoke({"messages": [{"role": "user", "content": "Compare case 3015 with case 3016."}]},
                        config={"callbacks": [GenerationRecorder(SimpleNamespace(), MODEL)]})

    calls = [c for t in recording["turns"] for m in t["said"] for c in m.get("tool_calls") or []]
    print(f"\nlive bulk run: {calls}")
    assert any(isinstance(c["args"].get("case_numbers"), list) for c in calls), "the model made no bulk call"
    assert guessed_identifiers({"compare_cases": "case_numbers"})(recording) is None
