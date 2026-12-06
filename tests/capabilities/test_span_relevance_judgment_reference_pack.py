"""The reference pack's relevance-guidance test, moved out of test_span_relevance_judgment.py (RX-2, ADR-0150): it
asserts the contracts pack's own guidance and leaves the engine with the pack."""
from __future__ import annotations


def test_the_reference_pack_supplies_its_contract_guidance():
    from rag_wright.packs.contracts.skills.guidance import contract_guidance

    assert "clause type" in contract_guidance("relevance") and "carve-outs" in contract_guidance("generation")
