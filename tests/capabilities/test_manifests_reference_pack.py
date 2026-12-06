"""The reference pack's manifest tests, moved out of test_manifests.py (RX-2, ADR-0150): they pin the kinds and bounds
of the contracts pack's capabilities and leave the engine with the pack."""

from __future__ import annotations

import pytest

from rag_wright.capabilities.manifests import author


def test_reclassified_models_and_subgraph_stay_callable_with_bounds():
    for slug in ("clause_function_classification", "clause_property_classification"):
        assert author(slug).response_bounds is not None  # model kinds are callable


# --- CAP-REG-2: register the built contract-KG capabilities -----------------------------------

_CAP_REG_2_KINDS = {
    "extraction_grounding_judge": "function",
    "intra_document_scoped_query": "function",
    "clause_disambiguation": "function",
    "typed_value_normalization": "function",
    "clause_function_classification": "model",
    "query_function_classification": "agent_skill",
}


@pytest.mark.parametrize("slug,kind", sorted(_CAP_REG_2_KINDS.items()))
def test_cap_reg_2_capabilities_author_with_the_right_kind(slug, kind):
    entry = author(slug)
    assert entry.kind == kind
    # callable kinds (function/model) carry bounds; the agent_skill does not
    assert (entry.response_bounds is not None) == (kind != "agent_skill")


def test_cap_reg_2_register_functions_register_the_right_kind():
    from rag_wright.packs.contracts.capabilities.contract_kg_serve import (
        register_clause_disambiguation,
        register_intra_document_scoped_query,
    )
    from rag_wright.packs.contracts.capabilities.query_function_classifier import register_query_function_classification
    from rag_wright.capabilities.registry import CapabilityRegistry
    from rag_wright.packs.contracts.schemas.value_match import register_typed_value_normalization
    from rag_wright.packs.contracts.spans.legalbert_classifier import register_clause_function_classification
    from rag_wright.packs.contracts.spans.property_grounding import register_extraction_grounding_judge

    reg = CapabilityRegistry()
    register_typed_value_normalization(reg)
    register_extraction_grounding_judge(reg)
    register_intra_document_scoped_query(reg)
    register_clause_disambiguation(reg)
    register_clause_function_classification(reg)
    register_query_function_classification(reg)
    assert len(reg) == 6  # operative_span_segmentation de-registered (EP-CORE-1a)
    for slug, kind in _CAP_REG_2_KINDS.items():
        assert reg.get(slug).kind == kind


# RX-2: the engine's copy of this check now runs over the engine's own capabilities; the pack's 27 manifests are
# checked here, so none of them loses it when the pack moves.
def _pack_slugs() -> list[str]:
    from rag_wright.packs.compliance.pack import COMPLIANCE_SPECS
    from rag_wright.packs.contracts.pack import CONTRACT_SPECS

    return sorted(m.slug for m in CONTRACT_SPECS + COMPLIANCE_SPECS)


@pytest.mark.parametrize("slug", _pack_slugs())
def test_every_pack_spec_authors_and_publishes_a_valid_manifest(slug, tmp_path):
    import json

    from rag_wright.capabilities.ard import CALLABLE_KINDS, RegistryEntry
    from rag_wright.capabilities.manifests import publish

    entry = author(slug)
    assert entry.envelope.identifier == f"urn:air:dreamai.io:rag_wright:{slug}"
    assert (entry.response_bounds is not None) == (entry.kind in CALLABLE_KINDS)
    path = publish(slug, root=tmp_path)
    assert path == tmp_path / f"{slug}.json"
    RegistryEntry.model_validate(json.loads(path.read_text()))
