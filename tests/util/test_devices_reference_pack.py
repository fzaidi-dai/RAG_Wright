"""PS-55 (TexWright, 2026-10-25): Metal is not safe for concurrent use, so the engine keeps one model family on it
(the BGE embedder and reranker, every call under one process-wide lock) and puts Docling and the pack classifiers on
CPU where Metal would otherwise be chosen. Explicit choices win. Hermetic: the device probes are monkeypatched."""
from __future__ import annotations


import pytest

from rag_wright.util import devices


@pytest.fixture
def metal_host(monkeypatch):
    monkeypatch.setattr(devices, "metal_available", lambda: True)
    monkeypatch.setattr(devices, "_cuda_available", lambda: False)
    for var in ("EMBED_DEVICE", "DOCLING_DEVICE", "RAG_SETFIT_DEVICE"):
        monkeypatch.delenv(var, raising=False)


def test_the_pack_classifiers_stay_off_metal(metal_host, monkeypatch):
    from rag_wright.packs.contracts.spans.dim_classifier import auto_device

    assert auto_device(None) == "cpu"
    assert auto_device("mps") == "mps"
    monkeypatch.setenv("RAG_SETFIT_DEVICE", "mps")
    assert auto_device(None) == "mps"
