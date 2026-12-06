"""The reference pack's chunking-guidance test, moved out of test_chunking_prompts_neutral.py (RX-2, ADR-0150): it
asserts the contracts pack's own guidance and leaves the engine with the pack."""
from __future__ import annotations


def test_the_reference_pack_chunks_with_its_contract_guidance():
    from rag_wright.packs.contracts.skills.guidance import contract_guidance

    assert "clause" in contract_guidance("chunking")
