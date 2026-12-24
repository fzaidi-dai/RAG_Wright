"""Engine LLM tracing to Langfuse (engine issue 0017).

The engine owns its model calls, so it owns their instrumentation: one Langfuse **generation** per model call,
carrying model id, token usage, latency, and the semantic metadata only the engine holds (the ADR-0058 `label`
plus role/stage and any caller correlation id). The product queries Langfuse directly -- this module is an
EMISSION contract, never a read API.

Gating (two independent conditions, BOTH required to emit):
  1. `RAG_TRACE_LEVEL` in {generations, verbose} (default `off`).
  2. `LANGFUSE_*` credentials actually configured.
Activation hinges on real CONFIGURATION, never on importability -- langfuse (and its transitive opentelemetry-sdk)
being installed says nothing about whether the operator wants telemetry (the FastMCP/OTel lesson, restated by the
issue). `generations` emits model+usage+latency+metadata; `verbose` also captures the input prompt and output.

Tracing must NEVER break a model call: every langfuse touch is wrapped and degrades to a no-op on any error.

**No secret is sent, at either level** (`util/redaction.py`): every observation is opened by `_open` and handed out as
`_Cleaned`, which clean what they are given. Langfuse's own `mask` is not relied on: clients of one key share the first
one's settings, so a product that made its client first would switch the engine's mask off, and a mask never sees the
error that ends a span.
"""

from __future__ import annotations

import json
import os
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from typing import Any, Iterator, Optional

from rag_wright.util.redaction import Redaction

_LEVELS = ("off", "generations", "verbose")


def trace_level() -> str:
    lvl = os.environ.get("RAG_TRACE_LEVEL", "off").strip().lower()
    return lvl if lvl in _LEVELS else "off"


def _configured() -> bool:
    """Gate on REAL config -- the credentials -- not on `import langfuse` succeeding."""
    return bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))


def tracing_on() -> bool:
    return trace_level() != "off" and _configured()


_client: Any = None
_client_tried = False


def _get_client() -> Any:
    """Lazy process-lifetime Langfuse client, constructed only when tracing is on AND configured. Constructing it
    initializes langfuse's OWN OpenTelemetry provider -- we never touch the engine's dormant observability seam."""
    global _client, _client_tried
    if _client is not None or _client_tried:
        return _client
    _client_tried = True
    if not tracing_on():
        return None
    try:
        from langfuse import Langfuse
        _client = Langfuse()  # reads LANGFUSE_PUBLIC_KEY / SECRET_KEY / HOST from env
    except Exception:  # noqa: BLE001 - tracing must never break the engine
        _client = None
    return _client


#: Sent in place of a value whose secrets could not be looked for.
UNCHECKED = "[NOT SENT: it could not be checked for secrets]"
#: What an observation is given that may hold text of a run's.
_TEXTS = ("name", "input", "output", "metadata", "status_message")


def cleaned(value: Any) -> Any:
    """`value` as JSON, the way Langfuse writes it, with its secrets taken out."""
    try:
        if not _is_plain(value):
            from langfuse._utils.serializer import EventSerializer  # so that a trace reads as it did
            value = json.loads(json.dumps(value, cls=EventSerializer))
        return Redaction().of(value)
    except Exception:  # noqa: BLE001 - tracing must never break the engine, nor send what it could not check
        return UNCHECKED


def _is_plain(value: Any) -> bool:
    """Whether `value` is JSON already, media included: the SDK uploads that itself, so it is left where it is."""
    if isinstance(value, dict):
        return all(isinstance(key, str) and _is_plain(held) for key, held in value.items())
    if isinstance(value, list):
        return all(map(_is_plain, value))
    return value is None or isinstance(value, (str, int, float)) or type(value).__name__ == "LangfuseMedia"


def _clean_texts(given: dict[str, Any]) -> dict[str, Any]:
    """What an observation is `given`, cleaned where it may hold a run's text."""
    clean = {field: cleaned(value) if field in _TEXTS and value is not None else value
             for field, value in given.items()}
    if clean.get("metadata") == UNCHECKED:
        clean["metadata"] = {"unchecked": UNCHECKED}  # Langfuse takes only fields
    return clean


class _Cleaned:
    """A Langfuse observation that is given nothing before its secrets are taken out."""

    def __init__(self, observation: Any) -> None:
        self._observation = observation

    def update(self, **given: Any) -> "_Cleaned":
        self._observation.update(**_clean_texts(given))
        return self

    def __getattr__(self, name: str) -> Any:
        return getattr(self._observation, name)


def _open(client: Any, **given: Any) -> _Cleaned:
    return _Cleaned(client.start_observation(**_clean_texts(given)))


def start_generation(*, model: str, input: Any = None, label: Optional[str] = None,
                     role: Optional[str] = None, stage: Optional[str] = None,
                     metadata: Optional[dict[str, Any]] = None) -> Any:
    """Open a Langfuse generation AT THE CALL START and return the observation (or None when tracing is off).
    Its `start_time` is the moment this is called, so pairing it with `finish_generation` after the call makes
    the span's OWN duration the real wall-clock latency. This matters because langfuse v4 has no way to
    back-date a start: a post-hoc emit (open + immediately end) reports a ~0s duration and the real figure
    survives only in metadata -- the defect engine issue 0048 hit (Langfuse's latency column read 0 for
    `astream_text`/`span-relevance`). `input` is captured only at `verbose`; label/role/stage go into metadata.
    Document/job grouping comes from the ambient `traced_run`."""
    lf = _get_client()
    if lf is None:
        return None
    verbose = trace_level() == "verbose"
    md = {"label": label, "role": role, "stage": stage, **(metadata or {})}
    md = {k: v for k, v in md.items() if v is not None}
    try:
        return _open(
            lf, name=label or stage or "llm", as_type="generation",
            input=input if verbose else None, model=model, metadata=md or None,
        )
    except Exception:  # noqa: BLE001 - never let tracing break a model call
        return None


def finish_generation(gen: Any, *, output: Any = None, usage: Optional[dict[str, int]] = None,
                      cost: Optional[float] = None, latency_ms: Optional[float] = None,
                      completion_start_time: Any = None,
                      metadata: Optional[dict[str, Any]] = None) -> None:
    """Attach a completed call's results to a generation opened by `start_generation` and END it (end_time =
    now), so the observation's duration is the true latency. No-op when `gen` is None (tracing off). `output`
    captured only at `verbose`; `usage` = {"input": n, "output": n} and, when some of the input was read from a cache,
    `"cached_input"`: Langfuse adds a generation's usage types together, so it is sent as `input_cached_tokens` and
    left out of `input` there; `cost` is the provider's ACTUAL total USD
    (OpenRouter pass-through, not an engine price table) -> `cost_details` (None when the backend omits it, e.g.
    self-hosted vLLM, so Langfuse prices from its own table). `completion_start_time` (time to first token) lets
    Langfuse split queue+prefill from decode -- the attribution engine issue 0048 asked for. `latency_ms` is
    also kept in metadata (redundant with the now-correct span duration, but exact)."""
    if gen is None:
        return
    verbose = trace_level() == "verbose"
    late = {"latency_ms": latency_ms, **(metadata or {})}
    late = {k: v for k, v in late.items() if v is not None}
    if usage and usage.get("cached_input"):
        cached = usage["cached_input"]
        usage = {"input": usage["input"] - cached, "input_cached_tokens": cached, "output": usage["output"]}
    try:
        gen.update(output=output if verbose else None, usage_details=usage or None,
                   cost_details=({"total": cost} if cost is not None else None),
                   completion_start_time=completion_start_time, metadata=late or None)
        gen.end()
    except Exception:  # noqa: BLE001 - never let tracing break a model call
        pass


def record_generation(*, model: str, input: Any = None, output: Any = None,
                      usage: Optional[dict[str, int]] = None, cost: Optional[float] = None,
                      latency_ms: Optional[float] = None, label: Optional[str] = None,
                      role: Optional[str] = None, stage: Optional[str] = None,
                      metadata: Optional[dict[str, Any]] = None) -> None:
    """Post-hoc convenience: open + immediately end a generation. The measured span duration is ~0 (the real
    latency survives only in metadata) -- PREFER `start_generation`/`finish_generation` around the call so
    Langfuse's own latency is correct (issue 0048). Kept for a caller that genuinely has only post-call data."""
    gen = start_generation(model=model, input=input, label=label, role=role, stage=stage, metadata=metadata)
    finish_generation(gen, output=output, usage=usage, cost=cost, latency_ms=latency_ms)


def flush_tracing() -> None:
    """Hand the engine client's buffered spans to the exporter now (a caller emitting its own generations
    wants a stalled run visible while it stalls). A no-op when tracing is off; never raises."""
    lf = _get_client()
    if lf is None:
        return
    try:
        lf.flush()
    except Exception:  # noqa: BLE001 - tracing must never break the engine
        pass


@contextmanager
def traced_step(name: str, *, metadata: Optional[dict[str, Any]] = None) -> Iterator[None]:
    """Time a NON-generation sub-step (e.g. retrieval: ArcadeDB + embedding + rerank) as its OWN Langfuse span,
    so its duration is separable from the generation in the same trace -- the retrieval/generation split engine
    issue 0048 asked for. No-op unless tracing is on. (Distinct from `subgraphs.observability.business_span`,
    which is an OTel-ambient span that no-ops under a Langfuse-only setup -- this one emits to Langfuse.)"""
    lf = _get_client()
    if lf is None:
        yield
        return
    obs = None
    try:
        obs = _open(lf, name=name, as_type="span", metadata=metadata or None)
    except Exception:  # noqa: BLE001 - never let tracing break the step
        obs = None
    try:
        yield
    finally:
        if obs is not None:
            try:
                obs.end()
            except Exception:  # noqa: BLE001
                pass


@contextmanager
def traced_item(name: str, *, metadata: Optional[dict[str, Any]] = None) -> Iterator[Any]:
    """A span that is the CURRENT context, so every generation emitted inside it (any client, any coroutine of this
    task) nests under it -- one eval item's model calls under that item. Yields the span, to add what is learned
    while it is open (`None` when tracing is off). Unlike `traced_step`, whose span is not current and so groups
    nothing."""
    lf = _get_client()
    cm = None
    if lf is not None:
        try:
            cm = lf.start_as_current_observation(as_type="span",
                                                 **_clean_texts({"name": name, "metadata": metadata or None}))
        except Exception:  # noqa: BLE001 - never let tracing break the item
            cm = None
    if cm is None:
        yield None
        return
    failed: Optional[Exception] = None
    with cm as observation:
        span = _Cleaned(observation)
        try:
            yield span
        except Exception as error:  # noqa: BLE001 - raised again below
            # Kept from the span's own exit, which would send the error's text and its stack as they are.
            failed = error
            try:
                span.update(level="ERROR", status_message=f"{type(error).__name__}: {error}")
            except Exception:  # noqa: BLE001 - never let tracing hide the error
                pass
    if failed is not None:
        raise failed


#: Whether an agent run is being traced here: one started inside it is an agent used as a tool.
_IN_A_RUN: ContextVar[bool] = ContextVar("in_a_traced_agent_run", default=False)


@contextmanager
def _one_trace(name: Optional[str]) -> Iterator[None]:
    """One span over the block, so its generations are one trace rather than one each."""
    token = _IN_A_RUN.set(True)
    try:
        with traced_item(name or "run"):
            yield
    finally:
        try:
            _IN_A_RUN.reset(token)
        except ValueError:  # a stream closed from another task: that task's context never had the mark
            pass


def _apart_from_the_callers() -> Any:
    """No current span inside, so a run begun here starts a trace of its own. Measured on Langfuse (WP-3): a trace has
    one session, so a nested run sharing its caller's loses its own, and its spend is read as the caller's."""
    from opentelemetry import trace

    return trace.use_span(trace.INVALID_SPAN)


@contextmanager
def traced_run(*, document_id: Optional[str] = None, job_id: Optional[str] = None,
               name: Optional[str] = None, metadata: Optional[dict[str, Any]] = None,
               one_trace: bool = False) -> Iterator[None]:
    """Group every generation emitted inside the block under one session -- the caller's correlation id
    (job/document). A no-op unless tracing is on. Flushes on exit so a short-lived run's spans are sent.

    `one_trace` also puts a span over the block, so its generations are one trace, in order and nested, rather than a
    trace each (an agent run). Inside another such run it starts a trace apart, keeping a session of its own."""
    if not tracing_on():
        yield
        return
    try:
        with (_apart_from_the_callers() if one_trace and _IN_A_RUN.get() else nullcontext(),
              _in_session(job_id or document_id, name, {"document_id": document_id, **(metadata or {})}),
              _one_trace(name) if one_trace else nullcontext()):
            yield
    finally:
        flush_tracing()  # after the run's own span has ended, or it would be left out


@contextmanager
def _in_session(session_id: Optional[str], name: Optional[str], metadata: dict[str, Any]) -> Iterator[None]:
    cm = None
    try:
        from langfuse import propagate_attributes
        md = {k: v for k, v in metadata.items() if v is not None}
        clean = _clean_texts({"name": name, "metadata": md or None})
        cm = propagate_attributes(session_id=session_id, metadata=clean["metadata"], trace_name=clean["name"])
        cm.__enter__()
    except Exception:  # noqa: BLE001
        cm = None
    try:
        yield
    finally:
        if cm is not None:
            try:
                cm.__exit__(None, None, None)
            except Exception:  # noqa: BLE001
                pass
