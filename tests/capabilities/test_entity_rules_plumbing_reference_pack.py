"""The contracts pack's entity-rules test, moved out of test_entity_rules_plumbing.py (RX-2, ADR-0150): it asserts the
role words the pack declares in contract_bridge.ttl and leaves the engine with the pack."""
from __future__ import annotations


def test_the_contracts_pack_declares_its_entity_rules_in_its_ontology():
    from rag_wright.packs.contracts.ontology.loader import load_entity_rules

    rules = load_entity_rules()
    assert {"buyer", "seller", "licensee", "the parties"} <= rules.role_terms
    assert "together with" in rules.role_phrases and "collectively" in rules.role_phrases
