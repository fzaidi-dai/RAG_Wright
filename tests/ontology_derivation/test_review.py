"""OD-10a: review export and import. `review_items` lists what needs a person (new terms below a confidence bar,
uncertain, rejected and conflicting terms, every proposed store property); `apply_decisions` applies a reviewer's
decisions to a copy of the proposal and keeps them on it as labelled data; the emitted additions follow the reviewed
store schema. Hermetic."""

from __future__ import annotations

import pytest

from rag_wright.contracts.ontology_derivation import (Conflict, OntologyProposal, ProposedTerm, ReviewDecision)
from rag_wright.ontology.derivation import emit_additions
from rag_wright.ontology.pack_schema import load_kg_schema
from rag_wright.ontology.review import apply_decisions, review_items

NS, SEED = "http://derived.test/x#", "http://seed.test/o#"


def _proposal() -> OntologyProposal:
    return OntologyProposal(namespace=NS, new_terms=[
        ProposedTerm(id=NS + "Borehole", kind="class", label="Borehole", parent=SEED + "Site"),
        ProposedTerm(id=NS + "HasDepth", kind="datatype_property", label="has depth", domain=[NS + "Borehole"]),
        ProposedTerm(id=NS + "SoilType", kind="class", label="Soil type", confidence=0.9),
        ProposedTerm(id=NS + "Work", kind="class", label="Work")],
        uncertain=[ProposedTerm(id="t7", kind="class", label="Trial pit")],
        rejected=[ProposedTerm(id="t8", kind="class", label="Geotechnical report")],
        conflicts=[Conflict(seed_term=SEED + "Lot", note="used for a plot of land")])


def test_EVERYTHING_A_PERSON_DECIDES_IS_EXPORTED_WITH_WHAT_THE_RUN_PROPOSES() -> None:
    items = {i.id: i for i in review_items(_proposal())}
    assert {i: x.item for i, x in items.items()} == {
        NS + "Borehole": "new_term", NS + "HasDepth": "new_term", NS + "Work": "new_term", "t7": "uncertain",
        "t8": "rejected", "conflict:0": "conflict", "Borehole.borehole_id": "store_property",
        "Borehole.has_depth": "store_property", "SoilType.soil_type_id": "store_property",
        "Work.work_id": "store_property"}, "a sure new term (0.9) needs no review; its store property does"
    assert items[NS + "Borehole"].proposed["parent"] == SEED + "Site"
    assert items["Borehole.has_depth"].proposed == {"vertex": "Borehole", "name": "has_depth", "type": "STRING"}


def test_DECISIONS_ARE_APPLIED_TO_A_COPY_AND_KEPT_AS_LABELLED_DATA() -> None:
    proposal = _proposal()
    decisions = [
        ReviewDecision(id=NS + "Borehole", action="accept", parent=SEED + "Excavation"),
        ReviewDecision(id=NS + "Work", action="reject", direction="a generic word"),
        ReviewDecision(id=NS + "HasDepth", action="synonym", seed_term=SEED + "hasDepth"),
        ReviewDecision(id="t7", action="accept", kind="value", parent=NS + "SoilType"),
        ReviewDecision(id="t8", action="synonym", seed_term=SEED + "Report"),
        ReviewDecision(id="conflict:0", action="reject"),
        ReviewDecision(id="Borehole.borehole_id", action="accept", name="borehole_ref"),
        ReviewDecision(id="SoilType.soil_type_id", action="accept", type="INTEGER")]
    reviewed = apply_decisions(proposal, decisions)
    new = {t.label: t for t in reviewed.new_terms}
    assert set(new) == {"Borehole", "Soil type", "Trial pit"} and new["Borehole"].parent == SEED + "Excavation"
    trial = new["Trial pit"]
    assert trial.id == NS + "TrialPit" and trial.kind == "value" and trial.parent == NS + "SoilType"
    assert [t.label for t in reviewed.rejected] == ["Work"]
    assert {(c.seed_term, c.label) for c in reviewed.covered} == {(SEED + "hasDepth", "has depth"),
                                                                  (SEED + "Report", "Geotechnical report")}
    assert reviewed.uncertain == [] and reviewed.conflicts == [] and reviewed.decisions == decisions
    bore = next(s for s in reviewed.schema_proposals if s.vertex_name == "Borehole")
    assert bore.unique_index == "borehole_ref" and [p.name for p in bore.properties] == ["borehole_ref"]
    assert proposal.decisions == [] and len(proposal.new_terms) == 4, "the input proposal is untouched"


def test_THE_ADDITIONS_FOLLOW_THE_REVIEWED_STORE_SCHEMA(tmp_path) -> None:
    reviewed = apply_decisions(_proposal(), [ReviewDecision(id="SoilType.soil_type_id", action="accept",
                                                            type="INTEGER")])
    path = tmp_path / "additions.ttl"
    path.write_text(emit_additions(reviewed))
    vertices = {v.name: dict(v.properties) for v in load_kg_schema(str(path))[0]}
    assert vertices["SoilType"] == {"soil_type_id": "INTEGER"}


def test_A_DECISION_ON_NO_ITEM_OR_OUTSIDE_ITS_OPTIONS_IS_REFUSED() -> None:
    with pytest.raises(ValueError, match="no review item"):
        apply_decisions(_proposal(), [ReviewDecision(id="nope", action="reject")])
    with pytest.raises(ValueError, match="seed_term"):
        apply_decisions(_proposal(), [ReviewDecision(id="t7", action="synonym")])
    with pytest.raises(ValueError, match="store property"):
        apply_decisions(_proposal(), [ReviewDecision(id="Work.work_id", action="synonym", seed_term="x")])
