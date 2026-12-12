"""OD-17 live: review drift on a live ArcadeDB workspace and the ePO + CPV pack, with no model call (the reviewer
gives every parent)."""

from __future__ import annotations

import os

import pytest
from rdflib import Graph

from tests.ontology_derivation.test_flags_live import GOLD, log

pytestmark = [pytest.mark.store]

NS = "https://example.org/procurement/derived#"


async def test_DELTAS_ON_A_TERM_THE_PACK_DROPS_ARE_LEFT_OUT(tmp_path) -> None:
    """OD-17 live (no model calls: the reviewer gives every parent): on a live ArcadeDB workspace and the ePO + CPV
    pack, a value is accepted under a CPV code, a second under the first, and a third wording made a synonym of an ePO
    class; then the CPV code is dropped from the pack. The first two deltas are incompatible, the synonym is not, and
    the merged additions point at nothing the pack lacks and load with it as a pack."""
    from dotenv import load_dotenv
    from rdflib import URIRef

    from rag_wright.api import (EngineConfig, ReviewDecision, StoreConfig, TermFlag, flag_terms, open_workspace,
                                term_additions, term_deltas, update_term)
    from rag_wright.ontology.pack_schema import load_kg_schema

    load_dotenv()
    ws = open_workspace(EngineConfig(store=StoreConfig(
        host=os.environ["ARCADEDB_HOST"], port=os.environ["ARCADEDB_PORT"], user=os.environ["ARCADEDB_USER"],
        password=os.environ["ARCADEDB_PASSWORD"], protocol=os.getenv("ARCADEDB_PROTOCOL", "http"))),
        corpus="ragwright_od17_drift", reset=True)
    seed = sorted(str(p) for p in GOLD.glob("epo/*.ttl")) + sorted(str(p) for p in GOLD.glob("cpv/*.ttl"))
    code, tender = "http://data.europa.eu/cpv/cpv/45314310", "http://data.europa.eu/a4g/ontology#Tender"
    await flag_terms(ws, [TermFlag(kind="value", label=label, documents=["live"])
                          for label in ("Cable trench backfilling", "Sand bedding of cable trenches", "Bid")])
    first = await update_term(ws, ReviewDecision(id="concept:cabletrenchbackfill", action="accept", parent=code),
                              seed=seed, namespace=NS)
    await update_term(ws, ReviewDecision(id="concept:sandbeddingofcabletrench", action="accept", parent=first.term),
                      seed=seed, namespace=NS)
    await update_term(ws, ReviewDecision(id="concept:bid", action="synonym", seed_term=tender), seed=seed,
                      namespace=NS)
    assert [d.incompatible for d in term_deltas(ws, seed=seed)] == [[], [], []]

    pack = Graph()
    for path in seed:
        pack.parse(path)
    pack.remove((URIRef(code), None, None))
    pack.remove((None, None, URIRef(code)))
    dropped = tmp_path / "pack_v2.ttl"
    dropped.write_text(pack.serialize(format="turtle"), encoding="utf-8")
    deltas = term_deltas(ws, seed=[str(dropped)])
    log(f"[od17] {[(d.version, d.decision.action, d.relies_on, d.incompatible) for d in deltas]}")
    assert [d.incompatible for d in deltas] == [[code], [first.term], []]
    additions = term_additions(ws, seed=[str(dropped)])
    assert code not in additions and first.term not in additions and tender in additions
    merged = tmp_path / "merged.ttl"
    merged.write_text((pack + Graph().parse(data=additions, format="turtle")).serialize(format="turtle"))
    load_kg_schema(str(merged))
