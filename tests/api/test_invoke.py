"""EP-API-2 (ADR-0117): the capability invoker (an ARD client over the metadata catalog). Hermetic tests cover the
light index, name/kind validation, the drift guard (every wired adapter is in the ARD catalog with a matching kind),
and that the invoker opens usage accounting around the call. The tests register their own neutral capabilities
(`neutral_subgraph`, `neutral_model`, `neutral_model_b`) into a copy of the catalog, so no domain pack is needed."""
from __future__ import annotations

import pytest

import asyncio
import threading

from rag_wright.api import (
    EngineConfig,
    StoreConfig,
    WorkspaceHandle,
    ainvoke_model,
    ainvoke_subgraph,
    capability_index,
    invoke_model,
)
from rag_wright.api import invoke as _invoke
from rag_wright.capabilities import manifests as m
from rag_wright.capabilities.manifests import CapabilityManifest, register_capability
from rag_wright.models.usage import usage_capturing


async def _neutral_subgraph(resources, inputs):
    return {"echo": inputs}


def _neutral_model(resources, inputs):
    return [{"dimension": "d", "value": "v", "confidence": "EXTRACTED"}]


_NEUTRAL_CAPS = (
    CapabilityManifest(slug="neutral_subgraph", kind="subgraph", display_name="Neutral subgraph",
                       description="A test subgraph capability that echoes its inputs.",
                       representative_queries=("echo the inputs", "run a test subgraph"),
                       impl_ref="tests.api.test_invoke:_neutral_subgraph"),
    CapabilityManifest(slug="neutral_model", kind="model", display_name="Neutral model",
                       description="A test model capability that returns one fixed soft tag.",
                       representative_queries=("tag a text", "run a test model"),
                       impl_ref="tests.api.test_invoke:_neutral_model"),
    CapabilityManifest(slug="neutral_model_b", kind="model", display_name="Neutral model B",
                       description="A second test model capability.",
                       representative_queries=("tag another text", "run a second test model"),
                       impl_ref="tests.api.test_invoke:_neutral_model"),
)


@pytest.fixture(autouse=True)
def _neutral_catalog(monkeypatch):
    # register into a COPY of the runtime catalog so the global one is untouched
    monkeypatch.setattr(m, "MANIFEST_SPECS", dict(m.MANIFEST_SPECS))
    for cap in _NEUTRAL_CAPS:
        register_capability(cap)


def _handle():
    return WorkspaceHandle(store=object(), config=EngineConfig(store=StoreConfig(host="h", port="1", user="u", password="p")), corpus="c")


# --- light index + validation + drift guard ---

def test_capability_index_is_built_from_the_ard_specs():
    idx = capability_index()
    assert idx["neutral_subgraph"]["kind"] == "subgraph"
    assert idx["neutral_model"]["kind"] == "model"
    assert idx["neutral_model_b"]["kind"] == "model"  # a second model capability, also indexed by kind
    assert idx["neutral_subgraph"]["description"]  # the 'card' carries a description


def test_every_wired_adapter_is_in_the_catalog_with_matching_kind():
    """Drift guard: the client's adapter binding must not diverge from the ARD catalog."""
    idx = capability_index()
    for name, kind in _invoke._invocable_names().items():
        assert name in idx, f"adapter {name!r} not in the ARD catalog"
        assert idx[name]["kind"] == kind, f"adapter {name!r} kind {kind!r} != catalog {idx[name]['kind']!r}"


async def test_ainvoke_subgraph_rejects_unknown_name_and_wrong_kind():
    with pytest.raises(KeyError):
        await ainvoke_subgraph("not_a_capability", {}, resources=_handle())
    with pytest.raises(ValueError):  # a model capability invoked via the subgraph invoker
        await ainvoke_subgraph("neutral_model", {}, resources=_handle())


def test_invoke_model_rejects_a_de_registered_or_unknown_capability():
    # 'embedding' was de-registered from ARD (EP-CORE-1a/ADR-0118 — it's a core primitive now, not a capability),
    # so it is no longer invocable by name: the catalog lookup fails.
    with pytest.raises(KeyError):
        invoke_model("embedding", {}, resources=_handle())


async def test_ainvoke_subgraph_dispatches_the_inputs(monkeypatch):
    seen = {}

    async def _stub(resources, inputs):
        seen["inputs"] = inputs
        return {"ok": True}

    # EP-CORE-2: the invoker resolves the impl via `capability_impl` (no central adapter dict) -> stub it.
    # 'neutral_subgraph' is a registered subgraph slug in the catalog (validated), so _validate passes.
    monkeypatch.setattr(_invoke, "capability_impl", lambda name: _stub)
    out = await ainvoke_subgraph("neutral_subgraph", {"q": 1}, resources=_handle())
    assert out == {"ok": True} and seen["inputs"] == {"q": 1}
    # usage is the CALLER's concern now (EP-API-5): the invoker opens no scope of its own
    assert not usage_capturing()


def test_invoke_model_dispatches_through_the_single_model_binding(monkeypatch):
    """invoke_model validates against the ARD catalog then resolves the impl via `capability_impl` (the impl_ref
    path, EP-CORE-2) -- the same resolution the ingestion pipeline's dispatch uses. Hermetic: stub the resolver so
    no heavy fleet loads. Model factories take `(resources, inputs)`."""
    seen = {}

    def _stub(resources, inputs):
        seen["inputs"] = inputs
        return [{"dimension": "severity_basis", "value": "CUSTOMER_IMPACT", "confidence": "EXTRACTED"}]

    monkeypatch.setattr(_invoke, "capability_impl", lambda name: _stub)
    out = invoke_model("neutral_model_b", {"text": "liability cap", "functions": ("Cap",)},
                       resources=_handle())
    assert out[0]["dimension"] == "severity_basis"
    assert seen["inputs"] == {"text": "liability cap", "functions": ("Cap",)}


# --- EP-API-7: async model invocation on the API (`ainvoke_model`) ---

async def test_ainvoke_model_runs_a_sync_impl_off_the_event_loop(monkeypatch):
    """A SYNC model impl (CPU-bound local inference, e.g. a classifier/XGBoost fleet) must run OFF the event loop
    (in a worker thread), so a big batch never blocks the loop. Proven by the impl observing a different thread id
    than the caller's loop thread."""
    loop_thread = threading.get_ident()
    seen = {}

    def _sync_impl(resources, inputs):
        seen["thread"] = threading.get_ident()
        seen["inputs"] = inputs
        return [{"dimension": "x", "value": "y", "confidence": "EXTRACTED"}]

    monkeypatch.setattr(_invoke, "capability_impl", lambda name: _sync_impl)
    out = await ainvoke_model("neutral_model_b", {"text": "t", "functions": ()}, resources=_handle())
    assert out[0]["dimension"] == "x" and seen["inputs"] == {"text": "t", "functions": ()}
    assert seen["thread"] != loop_thread  # ran in a worker thread, not on the event loop


async def test_ainvoke_model_awaits_an_async_impl_directly(monkeypatch):
    """An ASYNC model impl (I/O-bound, e.g. an LLM-backed cap calling OpenRouter / a local vLLM client) must be
    AWAITED directly, NOT shoved through a thread -- so it runs on the event loop thread (real async I/O)."""
    loop_thread = threading.get_ident()
    seen = {}

    async def _async_impl(resources, inputs):
        seen["thread"] = threading.get_ident()
        return {"answer": inputs["q"]}

    monkeypatch.setattr(_invoke, "capability_impl", lambda name: _async_impl)
    out = await ainvoke_model("neutral_model", {"q": 42}, resources=_handle())
    assert out == {"answer": 42}
    assert seen["thread"] == loop_thread  # awaited on the loop, not off-loaded to a thread


async def test_ainvoke_model_bounds_fan_out_with_a_semaphore(monkeypatch):
    """`sem` bounds concurrent in-flight model calls -- the fan-out backpressure a product needs for a batch of
    LLM-backed model-cap calls. A Semaphore(2) must cap the observed concurrency at 2 regardless of timing."""
    live = 0
    peak = 0

    async def _async_impl(resources, inputs):
        nonlocal live, peak
        live += 1
        peak = max(peak, live)
        await asyncio.sleep(0.02)
        live -= 1
        return inputs["i"]

    monkeypatch.setattr(_invoke, "capability_impl", lambda name: _async_impl)
    sem = asyncio.Semaphore(2)
    outs = await asyncio.gather(*(
        ainvoke_model("neutral_model", {"i": i}, resources=_handle(), sem=sem) for i in range(6)))
    assert outs == [0, 1, 2, 3, 4, 5]  # order preserved by gather
    assert peak <= 2  # the semaphore held the ceiling


async def test_ainvoke_model_rejects_unknown_name_and_wrong_kind():
    with pytest.raises(KeyError):
        await ainvoke_model("not_a_capability", {}, resources=_handle())
    with pytest.raises(ValueError):  # a subgraph capability invoked via the model invoker
        await ainvoke_model("neutral_subgraph", {}, resources=_handle())


def test_invoke_model_rejects_an_async_impl(monkeypatch):
    """The sync `invoke_model` must not silently return a coroutine for an async impl -- it raises a clear redirect
    to `ainvoke_model` (no silent-coroutine footgun)."""
    async def _async_impl(resources, inputs):
        return {"ok": True}

    monkeypatch.setattr(_invoke, "capability_impl", lambda name: _async_impl)
    with pytest.raises(TypeError, match="ainvoke_model"):
        invoke_model("neutral_model", {}, resources=_handle())


def test_source_document_builds_a_text_doc():
    from rag_wright.api import source_document

    sd = source_document("ACME_MSA", text="Section 8. Limitation of Liability.")
    assert sd.source_doc_id == "ACME_MSA" and "Limitation of Liability" in sd.text

