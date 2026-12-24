"""PS-113: no secret reaches Langfuse, at any trace level, by any way the engine sends to it.

Driven through the real SDK with its spans kept in memory, and with the product's own client made first: clients of one
key share the first one's settings, so a mask given to the engine's own would be ignored without a word.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from rag_wright.models import tracing

KEY = "sk-proj-" + "Ab1_" * 12


class Reply(BaseModel):
    said: str


@pytest.fixture()
def sent(monkeypatch: pytest.MonkeyPatch) -> Any:
    """What Langfuse is sent, as one text."""
    from langfuse import Langfuse
    from langfuse._client.resource_manager import LangfuseResourceManager
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    kept = InMemorySpanExporter()
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-test-secrets")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "not-a-real-one")
    monkeypatch.setenv("LANGFUSE_HOST", "http://127.0.0.1:9")
    monkeypatch.setattr(tracing, "_client", None)
    monkeypatch.setattr(tracing, "_client_tried", False)
    Langfuse(span_exporter=kept, tracer_provider=TracerProvider())

    def spans() -> list[Any]:
        tracing.flush_tracing()
        return list(kept.get_finished_spans())

    yield spans
    LangfuseResourceManager._instances.pop("pk-lf-test-secrets").shutdown()


def _all(spans: list[Any]) -> str:
    return "\n".join(span.to_json() for span in spans)


@pytest.mark.parametrize("level", ["generations", "verbose"])
def test_A_PLANTED_KEY_REACHES_NO_TRACE(sent: Any, monkeypatch: pytest.MonkeyPatch, level: str) -> None:
    monkeypatch.setenv("RAG_TRACE_LEVEL", level)
    with pytest.raises(ValueError, match="sk-proj"):
        with tracing.traced_run(job_id="job", name="run", metadata={"note": KEY}, one_trace=True):
            with tracing.traced_step("read", metadata={"note": KEY}), tracing.traced_item("step", metadata={"n": KEY}) as span:
                span.update(metadata={"later": KEY}, output=KEY)
                generation = tracing.start_generation(model="m", label="ask", metadata={"note": KEY},
                                                      input=[HumanMessage(f"use {KEY}")])
                tracing.finish_generation(generation, output=Reply(said=KEY), metadata={"error": KEY})
                raise ValueError(f"refused {KEY}")
    spans = sent()

    assert {span.name for span in spans} == {"run", "read", "step", "ask"}
    assert KEY not in _all(spans) and "[REDACTED]" in _all(spans)
    failed = next(span for span in spans if span.name == "step").attributes
    assert failed["langfuse.observation.level"] == "ERROR"
    assert failed["langfuse.observation.status_message"] == "ValueError: refused [REDACTED]"


def test_WHAT_HOLDS_NO_SECRET_IS_SENT_AS_IT_WAS(sent: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from langfuse._utils.serializer import EventSerializer

    monkeypatch.setenv("RAG_TRACE_LEVEL", "verbose")
    values = ["plain", {"a": [1, 2.5, None, True, "é"], "password_hint": 3}, [HumanMessage("hi", id="1")], Reply(said="x"),
              {"r": Reply(said="x"), 7: float("nan")}, ("a", 1)]
    for value in values:
        tracing.finish_generation(tracing.start_generation(model="m", input=value), output=value)

    for value, span in zip(values, sent(), strict=True):
        as_sent = value if isinstance(value, str) else json.dumps(value, cls=EventSerializer)
        assert span.attributes["langfuse.observation.input"] == as_sent
        assert span.attributes["langfuse.observation.output"] == as_sent


def test_A_VALUE_THAT_CANNOT_BE_CHECKED_IS_NOT_SENT(sent: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RAG_TRACE_LEVEL", "verbose")
    monkeypatch.setattr(tracing.Redaction, "of", lambda self, value: 1 / 0)
    tracing.finish_generation(tracing.start_generation(model="m", input=KEY), output=KEY)

    (span,) = sent()
    assert KEY not in span.to_json() and span.attributes["langfuse.observation.input"] == tracing.UNCHECKED


def test_A_SETTING_AND_A_PRODUCTS_OWN_KIND_ARE_TAKEN_OUT(sent: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from rag_wright.api import register_secret_patterns

    monkeypatch.setenv("RAG_TRACE_LEVEL", "verbose")
    monkeypatch.setenv("MILL_API_KEY", "plain words here")
    register_secret_patterns([r"MILL-\d{6}"])
    try:
        tracing.finish_generation(tracing.start_generation(model="m", input="MILL-123456 says plain words here"))
    finally:
        register_secret_patterns([])

    assert sent()[0].attributes["langfuse.observation.input"] == "[REDACTED] says [REDACTED]"


def test_A_STEP_THAT_FAILS_STILL_RAISES_ITS_OWN_ERROR(sent: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RAG_TRACE_LEVEL", "generations")
    error = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError) as raised:
        with tracing.traced_item("step"):
            raise error

    assert raised.value is error and len(sent()) == 1
