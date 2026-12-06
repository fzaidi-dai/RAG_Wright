"""DD-1a (ADR-0117 / ADR-0067): the generic, backend-agnostic typed-node read primitive `Store.kg_read`, and the
parity of the first three domain reads re-expressed onto it. Hermetic — `object.__new__(ArcadeDBStore)` with a
captured `_query` (the established store-test pattern); no ArcadeDB connection.

`kg_read(node_type, *, where, fields, distinct, order_by, limit)` is the generic read the domain store extensions
(DD-1b) will delegate to, so a domain pack never emits ArcadeDB SQL. These tests pin its SQL contract, then prove
`spans_by_document` emits the IDENTICAL SQL through it (no behavior change). The reference pack's two re-expressed
reads have their parity tests in test_kg_read_reference_pack.py (RX-2, ADR-0150).
"""
from __future__ import annotations

from rag_wright.store.arcadedb import ArcadeDBStore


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
    return s, captured, calls, (lambda r: rows_to_return.__iadd__(r))


# --- kg_read SQL contract ---

def test_kg_read_equality_filter_and_fields():
    s, cap, _, _ = _store_capturing_sql()
    s.kg_read("T", fields=["a", "b"], where={"x": "v"})
    assert cap["sql"] == "SELECT a, b FROM T WHERE `x` = 'v'"


def test_kg_read_no_fields_selects_star():
    s, cap, _, _ = _store_capturing_sql()
    s.kg_read("T")
    assert cap["sql"] == "SELECT * FROM T"


def test_kg_read_in_filter_for_list_value():
    s, cap, _, _ = _store_capturing_sql()
    s.kg_read("T", fields=["a"], where={"s": ["x", "y"]})
    assert cap["sql"] == "SELECT a FROM T WHERE `s` IN ['x','y']"


def test_kg_read_empty_list_value_returns_empty_without_querying():
    s, _, calls, _ = _store_capturing_sql()
    out = s.kg_read("T", where={"s": []})
    assert out == [] and calls == []  # scope-to-nothing: never issue an invalid `IN []`


def test_kg_read_multi_filter_is_anded_in_insertion_order_with_order_by():
    s, cap, _, _ = _store_capturing_sql()
    s.kg_read("Span", fields=["span_id"], where={"contract_id": "c1", "function": ["cap"]}, order_by="doc_start")
    assert cap["sql"] == "SELECT span_id FROM Span WHERE `contract_id` = 'c1' AND `function` IN ['cap'] ORDER BY doc_start"


def test_kg_read_distinct_and_limit():
    s, cap, _, _ = _store_capturing_sql()
    s.kg_read("Requirement", distinct="source", limit=5)
    assert cap["sql"] == "SELECT DISTINCT(source) AS source FROM Requirement LIMIT 5"


def test_kg_read_returns_rows_unshaped():
    s, _, _, add = _store_capturing_sql()
    add([{"a": 1}, {"a": 2}])
    assert s.kg_read("T", fields=["a"]) == [{"a": 1}, {"a": 2}]


# --- parity: the generic span read emits the identical SQL (no behavior change) ---

def test_spans_by_contract_parity():
    s, cap, calls, _ = _store_capturing_sql()
    assert s.spans_by_document("c1", []) == [] and calls == []  # empty functions -> [] without a query
    s.spans_by_document("c1", ["cap_on_liability"])
    assert cap["sql"] == (
        "SELECT span_id, parent_chunk_id, span_index, text, primary_tag, document_id, doc_start,"
        " doc_end, pages, bbox FROM Span WHERE `document_id` = 'c1' AND `primary_tag` IN ['cap_on_liability']"
        " ORDER BY doc_start")


def test_kg_read_drops_the_stores_projection_type_hint():
    """PS-13: projecting a list field makes ArcadeDB add an `@props` type hint to each row; it is not data, so
    `kg_read` drops it (the record keys `@rid` / `@type` / `@cat` of a `SELECT *` are kept, as before)."""
    s, _, _, set_rows = _store_capturing_sql()
    set_rows([{"doc_id": "d1", "tags": ["q3"], "@props": "tags:9"}])
    assert s.kg_read("Document", fields=["doc_id", "tags"]) == [{"doc_id": "d1", "tags": ["q3"]}]
