"""DD-1a (ADR-0117 / ADR-0067): the reference pack's domain reads re-expressed onto the generic `Store.kg_read` emit
the IDENTICAL SQL (`all_requirements` / `contract_by_id`). Moved verbatim from tests/store/test_kg_read.py by RX-2
(ADR-0150); leaves with the pack. Hermetic: `object.__new__(ArcadeDBStore)` with a captured `_query`.
"""
from __future__ import annotations

from rag_wright.store.arcadedb import ArcadeDBStore
from rag_wright.packs.contracts.capabilities.contract_kg_store import ContractKGStore
from rag_wright.packs.compliance.capabilities.compliance_store import ComplianceStore


def _store_capturing_sql():
    """A connection-less store whose `_query` records the SQL it is handed and returns canned rows."""
    s = object.__new__(ArcadeDBStore)
    captured: dict[str, str] = {}
    calls: list[str] = []
    rows_to_return: list[dict] = []

    def fake_query(sql: str):
        captured["sql"] = sql
        calls.append(sql)
        return list(rows_to_return)

    s._query = fake_query  # type: ignore[attr-defined]
    # ING-8e: the pack stores (ContractKGStore / ComplianceStore) ensure their schema on construction; this store
    # already "has" both packs, so they issue no DDL and the captured SQL is only the read under test
    from rag_wright.packs.compliance.capabilities.compliance_store import _COMPLIANCE_TTL
    from rag_wright.packs.contracts.ontology.loader import reference_pack_ttl
    s._ensured_packs = [reference_pack_ttl(), _COMPLIANCE_TTL]  # type: ignore[attr-defined]
    return s, captured, calls, (lambda r: rows_to_return.__iadd__(r))


# --- parity: the three re-expressed reads emit the identical SQL (no behavior change) ---

_REQ_SQL = ("SELECT requirement_id, source, citation, deontic_type, actor, requirement_text, evidence_standard,"
            " severity, applicability_json, confidence, pages, bbox FROM Requirement")


def test_all_requirements_parity():
    s, cap, calls, _ = _store_capturing_sql()
    ComplianceStore(s).all_requirements()
    assert cap["sql"] == _REQ_SQL
    ComplianceStore(s).all_requirements(sources=["FTC-16CFR255"])
    assert cap["sql"] == _REQ_SQL + " WHERE `source` IN ['FTC-16CFR255']"
    calls.clear()
    assert ComplianceStore(s).all_requirements(sources=[]) == [] and calls == []  # empty scope -> [] without a query


def test_contract_by_id_parity():
    s, cap, _, add = _store_capturing_sql()
    assert ContractKGStore(s).contract_by_id("c1") is None  # no rows -> None
    assert cap["sql"] == (
        "SELECT contract_id, name, agreement_type, parties_json, agreement_date, effective_date,"
        " source_doc_id, content_hash, page_count FROM Contract WHERE `contract_id` = 'c1'")
    add([{"contract_id": "c1"}])
    assert ContractKGStore(s).contract_by_id("c1") == {"contract_id": "c1"}  # row -> the row
