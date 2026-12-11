"""OD-8 live: the 60-notice run's proposal (`eval_outputs/od6/proposal.json`, written by the OD-7 gate) emitted as an
additions pack, which a live ArcadeDB workspace opens: every proposed vertex and edge type is created, and a record
written to one is read back. No model calls."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from rag_wright.api import EngineConfig, StoreConfig, kg_read, kg_write, open_workspace
from rag_wright.contracts.ontology_derivation import OntologyProposal
from rag_wright.ontology.derivation import emit_additions, schema_proposals
from rag_wright.ontology.pack_schema import load_kg_schema
from rag_wright.store.seam import KgNode

pytestmark = [pytest.mark.store]

RUN = Path(__file__).resolve().parents[2] / "eval_outputs" / "od6" / "proposal.json"


def test_THE_RUNS_ADDITIONS_OPEN_AS_A_PACK_IN_A_LIVE_STORE(tmp_path) -> None:
    from dotenv import load_dotenv

    if not RUN.exists():
        pytest.skip("run the OD-7 gate first: no proposal to emit")
    load_dotenv()
    proposal = OntologyProposal.model_validate(json.loads(RUN.read_text()))
    wanted = schema_proposals(proposal)
    pack = tmp_path / "additions.ttl"
    pack.write_text(emit_additions(proposal))
    vertices, edges = load_kg_schema(str(pack))
    print(f"[emit] {len(proposal.new_terms)} new terms; {len(vertices)} vertex types, {len(edges)} edge types; "
          f"{sum(len(v.properties) for v in vertices)} properties", flush=True)
    assert len(vertices) == len(wanted) == sum(t.kind == "class" for t in proposal.new_terms)

    ws = open_workspace(EngineConfig(pack=str(pack), store=StoreConfig(
        host=os.environ["ARCADEDB_HOST"], port=os.environ["ARCADEDB_PORT"], user=os.environ["ARCADEDB_USER"],
        password=os.environ["ARCADEDB_PASSWORD"], protocol=os.getenv("ARCADEDB_PROTOCOL", "http"))),
        corpus="ragwright_od8_additions", reset=True)
    types = ws._store.type_names()
    missing = ({v.name for v in vertices} | set(edges)) - types
    assert not missing, missing
    first = wanted[0]
    kg_write(ws, [KgNode(first.vertex_name, first.unique_index, {first.unique_index: "r1"})], [])
    assert [r[first.unique_index] for r in kg_read(ws, first.vertex_name)] == ["r1"]
