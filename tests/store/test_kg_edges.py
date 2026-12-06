"""EP-REF-1a-i (ADR-0117): the generic `kg_edges` edge-traversal primitive on the store.

One hermetic test proves scope-to-nothing short-circuits with no query. The `-m store` tests run against a live
ArcadeDB and prove the three idioms behind the one surface over a real record -> shared-value KG seeded with
`kg_write` over a tiny neutral pack declared here: out-traversal (exact key and document-scope key-range +
edge/target where), in-traversal, and the direct edge scan (span-id on the edge -> `inV().value`). The primitive
itself is domain-free -- the seeded graph is just a convenient real graph to traverse.
"""
from __future__ import annotations

import pytest

from rag_wright.contracts.identifiers import ChunkId
from rag_wright.store.arcadedb import ArcadeDBStore
from rag_wright.store.seam import KgEdge, KgNode

_TEST_DB = "ragwright_test_kg_edges"
RECORD_TYPE = "Record"
VALUE_TYPE = "Value"

# a neutral pack: records carrying typed property edges to shared value nodes (one value node per dimension=value)
_PACK_TTL = """\
@prefix eng: <https://ragwright.local/ontology/engine#> .
@prefix t: <https://example.test/kg-edges#> .
t:Record a eng:KgVertexType ; eng:vertexName "Record" ;
    eng:kgProperty "record_id:STRING", "function:STRING" ; eng:uniqueIndexOn "record_id" .
t:Value a eng:KgVertexType ; eng:vertexName "Value" ;
    eng:kgProperty "value_key:STRING", "dimension:STRING", "value:STRING" ; eng:uniqueIndexOn "value_key" .
t:HasColour a eng:KgStructuralEdge ; eng:edgeName "HAS_COLOUR" .
t:HasFinish a eng:KgStructuralEdge ; eng:edgeName "HAS_FINISH" .
"""


def _record(store, doc: str, idx: int, function: str, props) -> tuple[str, str]:
    """Write a one-span record whose record_id is document-prefixed (`<doc>:<idx>:<hash>`), so the document-scope
    key-range covers it, with one `HAS_<DIMENSION>` edge per (dimension, value) to the shared value node. Returns
    (record_id, span_id)."""
    rid = str(ChunkId.of(doc, idx, f"{doc} body {idx}"))
    span_id = f"{rid}#0"
    nodes = [KgNode(RECORD_TYPE, "record_id", {"record_id": rid, "function": function})]
    edges = []
    for dim, value in props:
        key = f"{dim}={value}"
        nodes.append(KgNode(VALUE_TYPE, "value_key", {"value_key": key, "dimension": dim, "value": value}))
        edges.append(KgEdge(f"HAS_{dim.upper()}", RECORD_TYPE, "record_id", rid, VALUE_TYPE, "value_key", key,
                            {"dimension": dim, "span_id": span_id, "confidence": "EXTRACTED"}))
    store.kg_write(nodes, edges)
    return rid, span_id


# --- hermetic: scope-to-nothing short-circuits (no query issued) --------------------------------


def test_empty_membership_returns_empty_without_querying():
    store = object.__new__(ArcadeDBStore)  # no DB; prove kg_edges never reaches _query

    def _boom(sql):  # pragma: no cover - must not be called
        raise AssertionError(f"kg_edges issued a query for an empty membership: {sql}")

    store._query = _boom  # type: ignore[attr-defined]
    # empty membership in the edge scan, the start where, and the target where each scope to nothing
    assert store.kg_edges(edge_type="HAS_COLOUR", edge_where={"span_id": []}, select={"v": "inV().value"}) == []
    assert store.kg_edges(RECORD_TYPE, where={"record_id": []}, select={"c": "c.record_id"}) == []
    assert store.kg_edges(RECORD_TYPE, where={"record_id": "x"}, target_where={"value": []},
                          select={"c": "c.record_id"}) == []


# --- live ArcadeDB (opt-in) ---------------------------------------------------------------------


@pytest.fixture
def store(tmp_path):
    pack = tmp_path / "pack.ttl"
    pack.write_text(_PACK_TTL)
    s = ArcadeDBStore.from_env(database=_TEST_DB, reset=True)
    s.ensure_schema()
    s.ensure_pack_schema(str(pack))
    yield s
    s.drop()
    s.close()


@pytest.mark.store
def test_out_traversal_from_exact_key(store):
    rid, _ = _record(store, "K", 0, "Fabric", [("colour", "red"), ("finish", "matte")])

    rows = store.kg_edges(
        RECORD_TYPE, where={"record_id": rid}, direction="out",
        select={"edge_type": "e.@type", "dimension": "e.dimension", "value": "v.value"})

    by_dim = {r["dimension"]: r for r in rows}
    assert by_dim["colour"]["edge_type"] == "HAS_COLOUR"
    assert by_dim["colour"]["value"] == "red"
    assert by_dim["finish"]["value"] == "matte"


@pytest.mark.store
def test_out_traversal_key_range_with_edge_and_target_where(store):
    # two records in ONE document "C"; only record 0 asserts colour=red
    rid0, _ = _record(store, "C", 0, "Fabric", [("colour", "red")])
    _record(store, "C", 1, "Fabric", [("colour", "blue")])

    rows = store.kg_edges(
        RECORD_TYPE, key_range=("record_id", "C:", "C;"), direction="out",
        edge_where={"dimension": "colour"}, target_where={"value": "red"},
        select={"record_id": "c.record_id"})

    assert [r["record_id"] for r in rows] == [rid0]  # the range + edge/target where select only record 0


@pytest.mark.store
def test_in_traversal_reaches_the_source_record(store):
    rid, _ = _record(store, "K", 0, "Fabric", [("colour", "red")])

    # from the shared Value node (value=red), follow the incoming HAS_COLOUR edge to its Record
    rows = store.kg_edges(
        VALUE_TYPE, where={"value": "red"}, direction="in", edge_type="HAS_COLOUR",
        select={"record_id": "v.record_id"})

    assert [r["record_id"] for r in rows] == [rid]


@pytest.mark.store
def test_edge_scan_projects_target_value_by_span_id(store):
    _, span_id = _record(store, "K", 0, "Fabric", [("colour", "red")])

    # the span_properties idiom: scan the edge table by the edge's span_id, project the target value
    rows = store.kg_edges(
        edge_type="HAS_COLOUR", edge_where={"span_id": [span_id]},
        select={"span_id": "span_id", "value": "inV().value"})

    assert rows == [{"span_id": span_id, "value": "red"}]
    assert store.kg_edges(edge_type="HAS_COLOUR", edge_where={"span_id": []},
                          select={"span_id": "span_id"}) == []  # scope-to-nothing
