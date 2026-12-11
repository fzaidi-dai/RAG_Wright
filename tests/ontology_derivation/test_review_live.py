"""OD-10a live: a review round trip on the 60-notice run's proposal (`eval_outputs/od6/proposal.json`): its review
items exported, a reviewer's decisions applied and saved as JSON, read back, emitted, and the additions opened as a
pack in a live ArcadeDB with the reviewed store schema. No model calls."""

from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

import pytest

from rag_wright.api import EngineConfig, StoreConfig, open_workspace
from rag_wright.contracts.ontology_derivation import OntologyProposal, ReviewDecision
from rag_wright.ontology.derivation import emit_additions
from rag_wright.ontology.pack_schema import load_kg_schema
from rag_wright.ontology.review import apply_decisions, review_items

pytestmark = [pytest.mark.store]

RUN = Path(__file__).resolve().parents[2] / "eval_outputs" / "od6" / "proposal.json"


def test_A_REVIEW_ROUND_TRIP_ON_THE_RUNS_PROPOSAL(tmp_path) -> None:
    from dotenv import load_dotenv

    if not RUN.exists():
        pytest.skip("run the OD-7 gate first: no proposal to review")
    load_dotenv()
    proposal = OntologyProposal.model_validate_json(RUN.read_text())
    items = review_items(proposal)
    print(f"[review] {len(items)} items: {dict(Counter(i.item for i in items))}", flush=True)
    by_kind = {k: [i for i in items if i.item == k] for k in ("new_term", "uncertain", "store_property")}
    classes = [i for i in by_kind["new_term"] if i.proposed["kind"] == "class"]
    gone = next(i for i in by_kind["store_property"] if i.reason.startswith(f"the new class {classes[0].label!r}"))
    key = next(i for i in by_kind["store_property"]
               if i.label.endswith("_id") and i.proposed["vertex"] != gone.proposed["vertex"])
    decisions = [ReviewDecision(id=classes[0].id, action="reject", direction="not a kind of thing records are kept for"),
                 ReviewDecision(id=by_kind["uncertain"][0].id, action="accept", reviewer="od10a-live"),
                 ReviewDecision(id=key.id, action="accept", type="LONG")]
    saved = tmp_path / "reviewed.json"
    saved.write_text(apply_decisions(proposal, decisions).model_dump_json())
    reviewed = OntologyProposal.model_validate_json(saved.read_text())
    assert reviewed.decisions == decisions and classes[0].id in {t.id for t in reviewed.rejected}

    pack = tmp_path / "additions.ttl"
    pack.write_text(emit_additions(reviewed))
    vertices = {v.name: dict(v.properties) for v in load_kg_schema(str(pack))[0]}
    vertex, name = key.id.split(".", 1)
    assert vertices[vertex][name] == "LONG" and gone.proposed["vertex"] not in vertices
    ws = open_workspace(EngineConfig(pack=str(pack), store=StoreConfig(
        host=os.environ["ARCADEDB_HOST"], port=os.environ["ARCADEDB_PORT"], user=os.environ["ARCADEDB_USER"],
        password=os.environ["ARCADEDB_PASSWORD"], protocol=os.getenv("ARCADEDB_PROTOCOL", "http"))),
        corpus="ragwright_od10a_review", reset=True)
    assert set(vertices) <= ws._store.type_names()
    print(f"[review] {len(reviewed.new_terms)} new terms after review; {len(vertices)} vertex types created",
          flush=True)
