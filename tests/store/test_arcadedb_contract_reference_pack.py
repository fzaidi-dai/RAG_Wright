"""CU-B3 (ADR-0029): the reference pack's Contract vertex (live ArcadeDB, -m store). Moved verbatim from
tests/store/test_arcadedb_contract.py by RX-2 (ADR-0150); leaves with the pack."""

from __future__ import annotations

import json

import pytest

from rag_wright.packs.contracts.capabilities.contract_kg_store import ContractKGStore
from rag_wright.packs.contracts.schemas.contract_meta import ContractRecord
from rag_wright.store.arcadedb import ArcadeDBStore

_TEST_DB = "ragwright_test_contract"


@pytest.fixture
def store():
    s = ArcadeDBStore.from_env(database=_TEST_DB, reset=True)
    s.ensure_schema()
    ContractKGStore(s)  # ING-8a: the contract pack ensures its own types + typed edges (not in the default)
    yield s
    s.drop()
    s.close()


@pytest.mark.store
def test_contract_schema_created(store):
    assert "Contract" in store.type_names()
    assert "Contract[contract_id]" in store.index_names()
    assert {"contract_id", "name", "agreement_type", "parties_json", "page_count"} <= store.property_names("Contract")


@pytest.mark.store
def test_upsert_and_lookup_contract(store):
    ContractKGStore(store).upsert_contract(ContractRecord(contract_id="C1", name="Distributor Agreement",
                                         agreement_type="Distribution", parties=["Acme", "Beta"], page_count=12))
    row = ContractKGStore(store).contract_by_id("C1")
    assert row["contract_id"] == "C1" and row["name"] == "Distributor Agreement"
    assert json.loads(row["parties_json"]) == ["Acme", "Beta"]
    assert row["page_count"] == 12
    assert ContractKGStore(store).contract_by_id("nope") is None  # absent -> None
