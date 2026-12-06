"""The reference pack's half of the ontology tests (T4, FR-C.8, RAC-4): the 41 CUAD clause categories (ADR-0002), the
contract entity/relationship taxonomy and `ClauseFact`. Moved verbatim from tests/contracts/test_ontology.py by RX-2
(ADR-0150); leaves with the pack.
"""

import pytest
from pydantic import ValidationError

from rag_wright.contracts.identifiers import ChunkId
from rag_wright.packs.contracts.schemas.ontology import ClauseCategory, ClauseFact
from rag_wright.contracts.provenance import ConfidenceTag, Provenance
from rag_wright.packs.contracts.ontology import contract_taxonomy as T


def _prov(source="doc-1"):
    return Provenance.of(ChunkId.of(source, 0, "body"))


# --- ClauseCategory: the 41 CUAD categories (RAC-4, ADR-0002) --------------------------------


def test_clause_category_has_exactly_41_members():
    assert len(list(ClauseCategory)) == 41


def test_clause_category_values_are_unique():
    values = [c.value for c in ClauseCategory]
    assert len(set(values)) == len(values)


def test_clause_category_includes_known_cuad_categories():
    # A spot-check of anchor categories from the CUAD label set.
    assert ClauseCategory.GOVERNING_LAW.value == "Governing Law"
    assert ClauseCategory.NON_COMPETE.value == "Non-Compete"
    assert ClauseCategory.THIRD_PARTY_BENEFICIARY.value == "Third Party Beneficiary"
    assert ClauseCategory.PARTIES.value == "Parties"


# --- Entity/relationship taxonomy: de-domained to the reference pack (DD-5, ADR-0066/0117) --
# The engine contracts are taxonomy-free (entity_type/relationship_type are plain strings); the reference
# CONTRACT pack declares the closed value sets. The hardcoded EntityType/RelationshipType enums are gone.


def test_engine_contracts_no_longer_export_the_hardcoded_taxonomy_enums():
    import rag_wright.packs.contracts.schemas.ontology as onto
    assert not hasattr(onto, "EntityType") and not hasattr(onto, "RelationshipType")


def test_reference_pack_declares_the_contract_entity_and_relationship_vocab():
    assert T.ENTITY_TYPES == {"Organization", "Person"}
    assert T.RELATIONSHIP_TYPES == {"Contracts With", "Affiliate Of"}


# --- ClauseFact: conforms to ClauseCategory, carries provenance + confidence (RAC-4) --------


def test_clause_fact_valid_and_carries_provenance_and_confidence():
    fact = ClauseFact(
        category=ClauseCategory.GOVERNING_LAW,
        provenance=_prov("doc-1"),
        confidence=ConfidenceTag.EXTRACTED,
    )
    assert fact.category is ClauseCategory.GOVERNING_LAW
    assert fact.provenance.source_doc_id == "doc-1"
    assert fact.confidence is ConfidenceTag.EXTRACTED


def test_clause_fact_rejects_category_outside_ontology():
    with pytest.raises(ValidationError):
        ClauseFact(category="Force Majeure", provenance=_prov(), confidence=ConfidenceTag.EXTRACTED)


def test_clause_fact_requires_confidence():
    with pytest.raises(ValidationError):
        ClauseFact(category=ClauseCategory.INSURANCE, provenance=_prov())


