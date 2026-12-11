"""OD-8: Emit. A proposal becomes (1) schema proposals for the new classes the store must hold, each property and edge
with its reason, and (2) an additions `.ttl` under the run's own namespace: OWL and SKOS for each new term with its
evidence, the covered wordings as `skos:altLabel` on the seed term, and the schema proposals as `eng:` declarations, so
the additions load as a pack with `load_kg_schema`. The seed is never given a type, a parent or a label of its own.
Hermetic."""

from __future__ import annotations

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SKOS

from rag_wright.contracts.ontology_derivation import CoveredTerm, Evidence, OntologyProposal, ProposedTerm
from rag_wright.ontology.derivation import emit_additions, schema_proposals
from rag_wright.ontology.pack_schema import load_kg_schema

NS, SEED = "http://derived.test/x#", "http://seed.test/o#"
EV = [Evidence(unit_id="u1", span_id="s3", quote="the site survey records each borehole")]


def _proposal() -> OntologyProposal:
    return OntologyProposal(namespace=NS, seed=SEED, new_terms=[
        ProposedTerm(id=NS + "SiteSurvey", kind="class", label="Site survey", parent=SEED + "Document",
                     definition="A survey of a site.", evidence=EV),
        ProposedTerm(id=NS + "Borehole", kind="class", label="Borehole", alt_labels=["Bore hole"]),
        ProposedTerm(id=NS + "HasDepth", kind="datatype_property", label="has depth", domain=[NS + "Borehole"]),
        ProposedTerm(id=NS + "HasDepth_2", kind="datatype_property", label="has Depth", domain=[NS + "Borehole"]),
        ProposedTerm(id=NS + "RecordsBorehole", kind="object_property", label="records borehole",
                     domain=[NS + "SiteSurvey"], range=[NS + "Borehole"]),
        ProposedTerm(id=NS + "HasRating", kind="datatype_property", label="has rating", domain=[SEED + "Lot"]),
        ProposedTerm(id=NS + "Clay", kind="value", label="Clay", parent=SEED + "Soil", in_scheme=SEED + "Soils"),
        ProposedTerm(id=NS + "Class3", kind="class", label="3 class")],
        covered=[CoveredTerm(seed_term=SEED + "Lot", label="tender lot")],
        uncertain=[ProposedTerm(id="t9", kind="class", label="Lot part")])


def test_EACH_NEW_CLASS_IS_A_VERTEX_WITH_A_UNIQUE_KEY_ITS_PROPERTIES_AND_ITS_EDGES() -> None:
    by_term = {s.term: s for s in schema_proposals(_proposal())}
    assert set(by_term) == {NS + "SiteSurvey", NS + "Borehole", NS + "Class3"}, "classes only: no values, no seed"
    bore = by_term[NS + "Borehole"]
    assert bore.vertex_name == "Borehole" and bore.unique_index == "borehole_id"
    assert [(p.name, p.type) for p in bore.properties] == [("borehole_id", "STRING"), ("has_depth", "STRING")]
    assert by_term[NS + "SiteSurvey"].edges == ["RECORDS_BOREHOLE"]
    assert by_term[NS + "Class3"].vertex_name == "_3Class", "a store name never starts with a digit"
    assert all(s.reason for s in by_term.values())


def test_THE_ADDITIONS_LOAD_AS_A_PACK_WHOSE_DECLARATIONS_ARE_THE_SCHEMA_PROPOSALS(tmp_path) -> None:
    proposal = _proposal()
    path = tmp_path / "additions.ttl"
    path.write_text(emit_additions(proposal))
    vertices, edges = load_kg_schema(str(path))
    want = schema_proposals(proposal)
    assert [(v.name, dict(v.properties), v.unique_index) for v in vertices] == sorted(
        (s.vertex_name, {p.name: p.type for p in s.properties}, s.unique_index) for s in want)
    assert edges == {e for s in want for e in s.edges}


def test_EVERY_NEW_TERM_IS_OWL_OR_SKOS_UNDER_THE_RUNS_NAMESPACE_WITH_ITS_EVIDENCE() -> None:
    g = Graph().parse(data=emit_additions(_proposal()), format="turtle")
    survey, clay = URIRef(NS + "SiteSurvey"), URIRef(NS + "Clay")
    assert (survey, RDF.type, OWL.Class) in g and (survey, RDFS.subClassOf, URIRef(SEED + "Document")) in g
    assert (survey, SKOS.definition, Literal("A survey of a site.", lang="en")) in g
    assert (URIRef(NS + "Borehole"), SKOS.altLabel, Literal("Bore hole", lang="en")) in g
    assert (clay, RDF.type, SKOS.Concept) in g and (clay, SKOS.inScheme, URIRef(SEED + "Soils")) in g
    assert (clay, SKOS.broader, URIRef(SEED + "Soil")) in g
    prop = URIRef(NS + "RecordsBorehole")
    assert (prop, RDF.type, OWL.ObjectProperty) in g and (prop, RDFS.range, URIRef(NS + "Borehole")) in g
    quotes = {str(q) for e in g.objects(survey, URIRef("https://ragwright.local/ontology/engine#evidence"))
              for q in g.objects(e, URIRef("https://ragwright.local/ontology/engine#quote"))}
    assert quotes == {EV[0].quote}


def test_THE_SEED_ONLY_GAINS_THE_COVERED_WORDINGS_AND_REVIEW_ITEMS_ARE_NOT_EMITTED() -> None:
    g = Graph().parse(data=emit_additions(_proposal()), format="turtle")
    about_seed = {(p, o) for s, p, o in g if str(s).startswith(SEED)}
    assert about_seed == {(SKOS.altLabel, Literal("tender lot", lang="en"))}
    assert not any("Lot part" in str(o) for o in g.objects())
