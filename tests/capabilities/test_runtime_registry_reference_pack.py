"""The reference pack's runtime-registry test, moved out of test_runtime_registry.py (RX-2, ADR-0150): it pins the
reference pack's contents and leaves the engine with the pack."""
from __future__ import annotations

from rag_wright.capabilities import manifests as m
from rag_wright.capabilities.manifests import reference_pack


def test_reference_pack_is_opt_in_and_contains_the_contract_worked_example():
    # the conftest loaded the reference pack for the engine's own suite; a downstream product would not.
    assert "contract_ingestion_pipeline" in m.MANIFEST_SPECS
    assert {s.slug for s in reference_pack()} <= set(m.MANIFEST_SPECS)   # every reference cap registered
    assert len(reference_pack()) == 35  # EP-CORE-1b-i: -3, -iii: -3; +1 jev_decision (ADR-0119); -1 okf_navigate (ADR-0127)
