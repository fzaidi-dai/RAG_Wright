"""EP-CORE-3 (ADR-0118): the ARD catalog ships EMPTY and is developer-populated at runtime. A product registers its
own capabilities (manifest + impl_ref) and they become invocable with zero engine edits; the engine's own
capabilities are opt-in too (`engine_capabilities()`)."""
from __future__ import annotations

from rag_wright.capabilities import manifests as m
from rag_wright.capabilities.invoke import capability_impl
from rag_wright.capabilities.manifests import CapabilityManifest


def test_a_registered_capability_becomes_invocable_over_an_empty_catalog(monkeypatch):
    # simulate a FRESH install: an empty catalog (the conftest-loaded reference pack is swapped out for this test).
    monkeypatch.setattr(m, "MANIFEST_SPECS", {})
    from rag_wright.api.invoke import capability_index

    assert capability_index() == {}  # ships empty

    man = CapabilityManifest(
        slug="demo_cap", kind="model", display_name="Demo", description="a product capability",
        representative_queries=("do the demo thing", "run demo"),
        impl_ref="rag_wright.capabilities.invoke:capability_impl")  # any importable callable (the resolver itself)
    m.register_capability(man)

    assert "demo_cap" in capability_index()                 # the developer's cap is now in the catalog
    assert capability_impl("demo_cap") is capability_impl   # and resolves via its impl_ref -- zero engine edits
