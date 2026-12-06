"""ADR-0100: a model STRING resolves to a PROFILE that carries how to reach it (backend + base_url + key +
served id). A string can PIN a backend (mix OpenRouter + self-hosted vLLM/Modal per stage); an un-pinned string
falls back to the global `RAG_SERVING` (back-compat). Hermetic -- only env + the pure resolver."""

from __future__ import annotations

import pytest



@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setenv("VLLM_BASE_URL", "https://myqwen.modal.run/v1")
    monkeypatch.setenv("VLLM_API_KEY", "rw-vllm-key")
    monkeypatch.delenv("RAG_SERVING", raising=False)


def test_default_extraction_model_routes_via_profile():
    from rag_wright.packs.contracts.capabilities.dg_extraction import default_extraction_model

    m = default_extraction_model("clause-extract", "qwen3.8-27b-modal")
    assert m.provider == "hosted_vllm" and m.model == "Qwen/Qwen3.8-27B"
    assert m.base_url == "https://myqwen.modal.run/v1"
    # and the OpenRouter-pinned variant of the SAME model routes to OpenRouter (mix per stage)
    m2 = default_extraction_model("claim-extract", "qwen3.8-27b-or")
    assert m2.provider == "openrouter" and m2.model == "qwen/qwen3.8-27b"
