"""Tests for the ontology and extraction-target models (T4, FR-C.8, RAC-4).

The ontology is the closed vocabulary the graph conforms to: the 41 CUAD clause categories
(ADR-0002, authoritative) plus the party/entity types and relationship types. The extraction-target
models (EntityNode, ClauseFact, RelationshipFact) are what graph extraction (T5) produces and graph
storage (T24) writes; because their type fields are the ontology enums, a fact whose type is not in
the ontology is rejected at construction. T8 populates/derives the ontology from CUAD + EDGAR and
finalizes the entity/relationship membership.
"""

import pytest
from pydantic import ValidationError

from rag_wright.contracts.identifiers import ChunkId, EntityId
from rag_wright.contracts.graph import EntityNode, RelationshipFact
from rag_wright.contracts.provenance import ConfidenceTag, Provenance


def _prov(source="doc-1"):
    return Provenance.of(ChunkId.of(source, 0, "body"))


def _eid(value="0000000001"):
    return EntityId.of(value)


# --- EntityNode: canonical node, carries an opaque entity-type string (RAC-4, DD-5) ---------


def test_entity_node_valid():
    node = EntityNode(entity_id=_eid(), entity_type="Organization", name="Acme Corp")
    assert node.entity_type == "Organization"
    assert node.name == "Acme Corp"


def test_entity_node_accepts_any_domain_entity_type():
    # DD-5: the engine no longer constrains the type -- a non-contract domain's type is equally valid
    node = EntityNode(entity_id=_eid(), entity_type="Vehicle", name="Unit 7")
    assert node.entity_type == "Vehicle"


def test_entity_node_requires_id_type_and_name():
    with pytest.raises(ValidationError):
        EntityNode(entity_type="Organization", name="Acme")  # missing entity_id
    with pytest.raises(ValidationError):
        EntityNode(entity_id=_eid(), entity_type="Organization")  # missing name


# --- RelationshipFact: directed, pre-resolution mention refs, conformance (RAC-4) -----------
# Endpoints are pre-resolution entity mentions (surface forms), directed source_ref -> target_ref.


def _rel(**overrides):
    base = dict(
        source_ref="Acme Corp",
        relationship_type="Contracts With",
        target_ref="Beta LLC",
        provenance=_prov(),
        confidence=ConfidenceTag.INFERRED,
    )
    base.update(overrides)
    return RelationshipFact(**base)


def test_relationship_fact_valid_carries_direction_provenance_confidence():
    fact = _rel()
    assert fact.source_ref == "Acme Corp"
    assert fact.target_ref == "Beta LLC"
    assert fact.relationship_type == "Contracts With"
    assert fact.confidence is ConfidenceTag.INFERRED


def test_relationship_fact_accepts_any_domain_edge_type():
    # DD-5: relationship_type is an opaque string; a non-contract edge is equally valid
    assert _rel(relationship_type="Owns").relationship_type == "Owns"


def test_relationship_fact_is_directed_not_symmetric():
    # source and target are distinct roles; swapping them yields a different fact.
    a = _rel(source_ref="Acme Corp", target_ref="Beta LLC")
    b = _rel(source_ref="Beta LLC", target_ref="Acme Corp")
    assert a != b


def test_relationship_fact_rejects_ref_level_self_loop():
    with pytest.raises(ValidationError):
        _rel(source_ref="Acme Corp", target_ref="Acme Corp")


def test_relationship_fact_allows_distinct_mentions_that_may_resolve_to_one_entity():
    # Two distinct surface forms are allowed here; whether they resolve to the same entity_id is
    # entity resolution's concern (T24), not this contract's.
    fact = _rel(source_ref="Acme Corp", target_ref="Acme Corporation")
    assert fact.source_ref != fact.target_ref


@pytest.mark.parametrize("ref", ["", "   "])
def test_relationship_fact_rejects_blank_ref(ref):
    with pytest.raises(ValidationError):
        _rel(source_ref=ref)


def test_contracts_with_references_agreement_via_provenance():
    # The agreement a CONTRACTS_WITH fact derives from is its provenance source document, which is
    # what makes shared-party multi-hop answerable ("which companies share an agreement with X").
    fact = _rel(provenance=_prov("agreement-7"))
    assert fact.provenance.source_doc_id == "agreement-7"
