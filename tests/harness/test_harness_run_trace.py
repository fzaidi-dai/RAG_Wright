"""WP-3: one agent run is one Langfuse trace, and a member of a pattern is a span in it.

Every model call used to be a trace of its own, joined to the run's others only by the session, so nothing showed what
ran inside what. Driven through the real Langfuse client with its spans kept in memory: nothing is sent.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest

from rag_wright.harness import Route
from rag_wright.models import tracing
from tests.harness.fabric import _a_context
from tests.harness.precedents import _call
from tests.harness.test_harness_patterns import (DISPATCH, MODELS, NoOperations, _always, _door, _reports,
                                                 ask_the_mill)


@pytest.fixture
def spans(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The spans a traced run made, as `{name, parent, trace, session, metadata, level}`, in the order they began."""
    from langfuse import Langfuse
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    monkeypatch.setenv("RAG_TRACE_LEVEL", "generations")
    key = f"pk-{uuid.uuid4().hex}"  # Langfuse keeps one client, with its exporter, for each key
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", key)
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk")
    kept = InMemorySpanExporter()
    client = Langfuse(public_key=key, secret_key="sk", base_url="http://localhost:9",
                      tracer_provider=TracerProvider(), span_exporter=kept)
    monkeypatch.setattr(tracing, "_client", client)

    def read() -> list[dict[str, Any]]:
        client.flush()
        made = sorted(kept.get_finished_spans(), key=lambda s: s.start_time)
        names = {s.context.span_id: s.name for s in made}
        return [{"name": s.name, "parent": names.get(s.parent.span_id) if s.parent else None,
                 "trace": s.context.trace_id, "session": s.attributes.get("session.id"),
                 "level": s.attributes.get("langfuse.observation.level"),
                 "metadata": {k.removeprefix("langfuse.observation.metadata."): v for k, v in s.attributes.items()
                              if k.startswith("langfuse.observation.metadata.")}} for s in made]

    return read


def test_A_RUN_IS_ONE_TRACE_AND_A_MEMBERS_CALLS_ARE_UNDER_IT(spans: Any) -> None:
    from langchain_core.messages import AIMessage

    door = _door(Route(MODELS, default="small", choose=_always("large")), DISPATCH,
                 _call("case_dossier", {"case": "1"}, "c1"), _reports("poplin"), AIMessage(content="Matched."),
                 entry="orchestrator")
    asyncio.run(door.ask(_a_context(), "Match poplin.", run_id="r"))

    made = spans()
    assert [(s["name"], s["parent"]) for s in made] == [
        ("agent-run", None), ("agent-llm", "agent-run"), ("matcher/large", "agent-run"),
        ("agent-llm", "matcher/large"), ("agent-llm", "matcher/large"), ("agent-llm", "agent-run")], made
    assert len({s["trace"] for s in made}) == 1 and {s["session"] for s in made} == {"r"}
    member = made[2]["metadata"]
    assert (member["worker"], member["member"], member["model_id"], member["why"], member["outcome"]) == (
        "matcher", "large", MODELS["large"], "the test's choice", "done"), member
    assert (int(member["model_calls"]), float(member["cost_usd"])) == (2, 0.002), member


def test_A_MEMBER_THAT_PAUSES_FOR_A_PERSON_IS_NOT_AN_ERROR(spans: Any) -> None:
    door = _door(Route(MODELS, default="small", choose=_always("large")), _call("ask_the_mill", {"mill": "Brightloom"}, "a1"),
                 _reports("poplin"), tools=[ask_the_mill], surface=NoOperations())
    asyncio.run(door.ask(_a_context(), "Match.", run_id="r"))
    asyncio.run(door.answer(_a_context(), "r", "yes"))

    members = [s for s in spans() if s["name"] == "matcher/large"]
    assert [(m["metadata"]["outcome"], m["level"]) for m in members] == [("waiting", None), ("done", None)], members
    assert len({m["trace"] for m in members}) == 2 and {m["session"] for m in members} == {"r"}, "one trace a segment"


def test_AN_AGENT_USED_AS_A_TOOL_KEEPS_A_TRACE_AND_A_SESSION_OF_ITS_OWN(spans: Any) -> None:
    """Measured on Langfuse: in its caller's trace, its session is lost and its spend is read as the caller's. **And
    each of its calls is recorded once**: it inherited its caller's recorder beside its own, so they were doubled."""
    from langchain_core.tools import tool

    inner = _door(None, _reports("twill"))

    @tool
    async def ask_another_agent(brief: str) -> str:
        """Ask another agent."""
        return str((await inner.ask(_a_context(), brief, run_id="inner")).outcome)

    outer = _door(Route(MODELS, default="small", choose=_always("large")),
                  _call("ask_another_agent", {"brief": "Twill?"}, "n1"), _reports("poplin"),
                  tools=[ask_another_agent], surface=NoOperations())
    asyncio.run(outer.ask(_a_context(), "Match.", run_id="outer"))

    made = spans()
    assert [(s["name"], s["parent"], s["session"]) for s in made] == [
        ("agent-run", None, "outer"), ("matcher/large", "agent-run", "outer"), ("agent-llm", "matcher/large", "outer"),
        ("agent-run", None, "inner"), ("agent-llm", "agent-run", "inner"), ("agent-llm", "matcher/large", "outer")]
    assert len({(s["trace"], s["session"]) for s in made}) == 2


def test_A_STREAMED_RUN_IS_ONE_TRACE_TOO(spans: Any) -> None:
    door = _door(Route(MODELS, default="small", choose=_always("large")), _reports("poplin"))
    asyncio.run(door.ask(_a_context(), "Match.", run_id="r", on_event=lambda event: None))

    assert [(s["name"], s["parent"]) for s in spans()] == [
        ("agent-run", None), ("matcher/large", "agent-run"), ("agent-llm", "matcher/large")]
