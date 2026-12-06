"""MS1-3 (ADR-0039): the production ingestion is fully vLLM-routable. The chunker reaches the product LLM through
the seam. Hermetic -- no model, no network. The pack's extraction-model and semantic-judge tests are in
`test_serving_wiring_reference_pack.py`."""

from __future__ import annotations

import pytest

from rag_wright.models import profiles
from rag_wright.capabilities.rlm_chunking import SingleCallBoundaryDiscoverer


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    monkeypatch.delenv("RAG_SERVING", raising=False)
    monkeypatch.delenv("VLLM_BASE_URL", raising=False)


# --- (chunk) the boundary discoverer defaults to the product LLM via the GENERAL role ---

def test_single_call_chunker_defaults_to_product_llm():
    assert SingleCallBoundaryDiscoverer()._model_id == profiles._PRODUCT_LLM
