"""OD-2: the ontology derivation eval -- the gold split, the seed graph and every gate, on a hand-made proposal."""

from __future__ import annotations

from pathlib import Path

import pytest
import rdflib
from pydantic import ValidationError

from rag_wright.contracts.ontology_derivation import (CoveredTerm, Evidence, OntologyProposal, ProposedTerm,
                                                      SchemaProperty, SchemaProposal)
from rag_wright.evals.ontology import build_ontology_gold, key_matches, normalise, score_ontology_proposal, seed_graph
from rag_wright.ontology.matching import Term, TermMatcher, Wording, term_key

EX = "http://example.org/o#"
TTL = f"""
@prefix ex: <{EX}> . @prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> . @prefix skos: <http://www.w3.org/2004/02/skos/core#> .
ex:Procedure a owl:Class ; skos:prefLabel "Procedure" .
ex:Lot a owl:Class ; skos:prefLabel "Lot" .
ex:Buyer a owl:Class ; skos:prefLabel "Buyer" .
ex:Tender a owl:Class ; skos:prefLabel "Tender" ; rdfs:subClassOf ex:Procedure .
ex:Fund a owl:Class ; skos:prefLabel "Fund" .
ex:hasLot a owl:ObjectProperty ; skos:prefLabel "has Lot" ; rdfs:domain ex:Procedure ; rdfs:range ex:Lot .
ex:hasEstimatedValue a owl:DatatypeProperty ; skos:prefLabel "has Estimated Value" ;
    rdfs:domain [ owl:unionOf ( ex:Lot ex:Procedure ) ] .
ex:Unused a owl:Class ; skos:prefLabel "Never Mentioned" .
ex:Works a skos:ConceptScheme .
ex:Paving a skos:Concept ; skos:prefLabel "Paving" ; skos:inScheme ex:Works .
"""
CORPUS = ["Paving. A procedure with one lot, run by a buyer. The tender closes soon; the estimated value is high; fund."]


def _gold(**kw):
    graph = rdflib.Graph().parse(data=TTL, format="turtle")
    return graph, build_ontology_gold(graph, CORPUS, **kw)


def test_ONLY_SUPPORTED_TERMS_ARE_ASKED_FOR_AND_THE_HOLD_OUT_IS_REPEATABLE() -> None:
    _, gold = _gold()
    assert normalise("has Estimated Value") == "estimated value"
    assert {i.removeprefix(EX) for i in gold.supported} == {
        "Procedure", "Lot", "Buyer", "Tender", "Fund", "hasLot", "hasEstimatedValue", "Paving"}
    assert _gold()[1].held_out == gold.held_out and gold.held_out <= gold.supported
    assert len([i for i in gold.held_out if gold.terms[i].kind == "class"]) == 2  # round(5 / 3)
    assert gold.terms[EX + "hasEstimatedValue"].domain == {EX + "Lot", EX + "Procedure"}


def test_THE_SEED_GRAPH_HAS_NO_TRACE_OF_A_HELD_OUT_TERM_AND_NO_BROKEN_UNION() -> None:
    graph, gold = _gold(hold_out=1.0, also_supported=[])
    held_lot = build_ontology_gold(graph, ["lot"], hold_out=1.0)
    seed = seed_graph(graph, held_lot)
    assert held_lot.held_out == {EX + "Lot", EX + "hasLot"}
    assert not any(rdflib.URIRef(EX + "Lot") in (s, o) for s, _, o in seed)
    union = seed.value(seed.value(rdflib.URIRef(EX + "hasEstimatedValue"), rdflib.RDFS.domain),
                       rdflib.OWL.unionOf)
    assert list(rdflib.collection.Collection(seed, union)) == [rdflib.URIRef(EX + "Procedure")]
    assert not [c for c in seed.subjects(rdflib.RDF.rest) if (c, rdflib.RDF.first, None) not in seed], "no orphan cell"


def _term(tid, kind, label, **kw):
    return ProposedTerm(id=tid, kind=kind, label=label, evidence=[Evidence(unit_id="u1", quote=label)], **kw)


def test_EVERY_GATE_ON_A_HAND_MADE_PROPOSAL() -> None:
    graph = rdflib.Graph().parse(data=TTL, format="turtle")
    gold = build_ontology_gold(graph, ["lot tender estimated value procedure buyer paving"], hold_out=1.0)
    seed_only = {EX + "Procedure", EX + "Buyer"}
    gold = type(gold)(gold.terms, gold.supported, gold.held_out - seed_only, gold.seed_namespaces)
    # held out: Lot, Tender, hasLot, hasEstimatedValue; Procedure and Buyer stay in the seed
    proposal = OntologyProposal(namespace="http://derived.example/", new_terms=[
        _term("n1", "class", "Lotz"),                                           # no key match: for review
        _term("n2", "class", "tender", parent=EX + "Procedure"),               # rediscovered, parent right
        _term("n3", "class", "Lot"),                                            # rediscovered, no relations
        _term("n4", "object_property", "has lot", domain=[EX + "Procedure"], range=["n3"]),  # both right
        _term("n5", "datatype_property", "Estimated value", domain=[EX + "Buyer"]),          # domain wrong
        _term("n7", "value", "paving", in_scheme=EX + "Works"),                 # scheme: an IRI, not a term
        _term("n6", "class", "Buyer")],                                         # a seed term: a duplicate
        covered=[CoveredTerm(seed_term=EX + "Procedure", label="tendering procedure"),
                 CoveredTerm(seed_term=EX + "Lot", label="lot")],                # Lot is not in the seed
        schema_proposals=[SchemaProposal(term="n3", vertex_name="Lot", properties=[
            SchemaProperty(name="lot_id", type="STRING")], unique_index="lot_id", reason="a lot is stored"),
            SchemaProposal(term="missing", vertex_name="Ghost", reason="names no new term")])
    result = score_ontology_proposal(gold, proposal, matches=key_matches(gold, proposal), recall=0.75,
                                     non_duplicate=0.8, attachment=0.75)
    assert result.gate == {"recall": 1.0, "non_duplicate": pytest.approx(6 / 7), "attachment": 0.75,
                           "seed_untouched": 1.0, "schema_valid": 0.5}
    assert not result.passed  # schema_valid must be 1.0
    d = result.diagnostics
    assert d["for_review"] == ["Lotz"] and d["duplicates"] == [f"Buyer = {EX}Buyer"]
    assert d["covered_not_in_seed"] == [EX + "Lot"] and len(d["attachment_errors"]) == 1
    assert d["attachment_by_relation"]["scheme"] == 1.0, "value-set membership is reported, not gated (OD-7c)"


def test_A_REDISCOVERED_TERM_WITH_NO_PARENT_SCORES_ITS_PARENT_WRONG() -> None:
    graph = rdflib.Graph().parse(data=TTL, format="turtle")
    gold = build_ontology_gold(graph, ["lot tender estimated value procedure buyer paving"], hold_out=1.0)
    proposal = OntologyProposal(namespace="http://derived.example/", new_terms=[_term("n2", "class", "tender")])
    d = score_ontology_proposal(gold, proposal, matches=key_matches(gold, proposal), recall=0, non_duplicate=0,
                                attachment=0).diagnostics
    assert d["attachment_by_relation"]["parent"] == 0.0 and d["attachment_parent_top3"] == 0.0


def test_A_TERM_MINTED_IN_THE_SEED_NAMESPACE_FAILS_THE_SEED_GATE() -> None:
    _, gold = _gold()
    proposal = OntologyProposal(namespace=EX, new_terms=[_term(EX + "Fresh", "class", "Fresh")])
    result = score_ontology_proposal(gold, proposal, matches=key_matches(gold, proposal), recall=0,
                                     non_duplicate=0, attachment=0)
    assert result.gate["seed_untouched"] == 0.0 and result.diagnostics["minted_in_seed"] == [EX + "Fresh"]


def test_SCHEMA_PROPOSALS_ONLY_TAKE_REAL_ARCADEDB_TYPES_AND_STORE_IDENTIFIERS() -> None:
    with pytest.raises(ValidationError):
        SchemaProperty(name="lot_id", type="TEXT")
    with pytest.raises(ValidationError):
        SchemaProperty(name="lot id", type="STRING")


def test_THE_KEY_LEMMATISES_AND_JOINS_BUT_DECIDES_ONLY_A_UNIQUE_KEY() -> None:
    assert term_key("Award criteria") == term_key("award criterion")
    assert term_key("has Lots") == term_key("lot") and term_key("Framework agreements") == term_key("framework agreement")
    assert term_key("privacy_info") == term_key("Privacy info") == term_key("has_privacy_info"), \
        "a column name's underscores part its words (OD-19d)"
    terms = [Term("x:definesReviewer", "object_property", "defines Reviewer"),
             Term("x:specifiesReviewer", "object_property", "specifies Reviewer"), Term("x:Lot", "class", "Lot")]
    matcher = TermMatcher(terms, embed=lambda t: [[1.0, 0.0]] * len(t), judge=None)
    assert matcher._unique == {("concept", "lot"): "x:Lot"}, "the two Reviewer properties share a key: it decides nothing"


VECTORS = {"Lot of a contract: ": [1.0, 0.1], "Lot: a part": [1.0, 0.0], "Contract: an agreement": [0.9, 0.4],
           "Buyer: who buys": [0.0, 1.0], "has Lot: the lot": [1.0, 0.0]}


async def test_THE_JUDGE_MERGES_ONE_SAME_ABOVE_THE_CUT_AND_NEVER_TWO() -> None:
    terms = [Term("x:Lot", "class", "Lot", "a part"), Term("x:Contract", "class", "Contract", "an agreement"),
             Term("x:Buyer", "class", "Buyer", "who buys"), Term("x:hasLot", "object_property", "has Lot", "the lot")]
    seen = {}
    verdicts = {"w1": {"x:Lot": ("same", 0.9), "x:Contract": ("related", 0.1)},
                "w2": {"x:Lot": ("same", 0.6), "x:Contract": ("related", 0.1)},
                "w3": {"x:Lot": ("same", 0.9), "x:Contract": ("same", 0.85)}}

    async def judge(wording, candidates):
        seen[wording.id] = [t.id for t in candidates]
        return {t.id: verdicts[wording.id].get(t.id, ("unrelated", 0.0)) for t in candidates}

    matcher = TermMatcher(terms, embed=lambda texts: [VECTORS.get(x, [1.0, 0.1]) for x in texts], judge=judge,
                          k=2, merge_at=0.8)
    out = {m.wording: m for m in await matcher.match([
        Wording("w1", "class", "Lot of a contract"), Wording("w2", "class", "Lot of a contract"),
        Wording("w3", "class", "Lot of a contract"), Wording("w4", "class", "lots")])}
    assert seen["w1"] == ["x:Lot", "x:Contract"], "top 2 of the same family; the property is never a candidate"
    assert (out["w1"].term, out["w1"].step) == ("x:Lot", 3)
    assert out["w2"].term is None and out["w2"].relations["x:Lot"] == ("same", 0.6), "below the cut: review"
    assert out["w3"].term is None, "two candidates judged same: ambiguous, no merge"
    assert (out["w4"].term, out["w4"].step) == ("x:Lot", 1) and "w4" not in seen, "the key decided; no judge call"


async def test_A_WORDING_WITH_NO_TERM_OF_ITS_FAMILY_IS_NEW_WITHOUT_A_JUDGE_CALL() -> None:
    async def judge(wording, candidates):
        raise AssertionError("a judge call with no candidates (a decision API refuses an empty question set)")

    matcher = TermMatcher([Term("x:Lot", "class", "Lot", "a part")], embed=lambda t: [[1.0, 0.0]] * len(t),
                          judge=judge)
    (match,) = await matcher.match([Wording("w", "object_property", "has Lot Title", "the lot's title")])
    assert match.term is None and match.relations == {}


GOLD = Path(__file__).parent / "gold"


def test_THE_PROCUREMENT_GOLD_IS_THE_TEXT_SUPPORTED_SUBSET_WITH_A_THIRD_HELD_OUT() -> None:
    from tests.ontology_derivation.procurement import graph, procurement_gold, text_supported_codes

    gold = procurement_gold()
    kinds = {k: sum(gold.terms[i].kind == k for i in gold.supported) for k in ("class", "value")}
    assert kinds["class"] >= 10 and kinds["value"] == len(text_supported_codes()) >= 60
    assert 0.3 <= len(gold.held_out) / len(gold.supported) <= 0.36
    assert not {str(s) for s in seed_graph(graph(), gold).subjects()} & gold.held_out


def test_A_COMPOUND_VALUE_IS_FOUND_FACTORED_WHEN_TWO_PROPOSED_TERMS_COVER_ITS_WORDS() -> None:
    ttl = f"""@prefix ex: <{EX}> . @prefix skos: <http://www.w3.org/2004/02/skos/core#> .
    ex:Works a skos:Concept ; skos:prefLabel "Construction work" .
    ex:School a skos:Concept ; skos:prefLabel "Construction work for school buildings" ; skos:broader ex:Works .
    ex:Airport a skos:Concept ; skos:prefLabel "Construction work for airports" ; skos:broader ex:Works ."""
    graph = rdflib.Graph().parse(data=ttl, format="turtle")
    gold = build_ontology_gold(graph, ["construction work for school buildings construction work for airports"],
                               hold_out=1.0)
    gold = type(gold)(gold.terms, gold.supported, gold.held_out - {EX + "Works"}, gold.seed_namespaces)
    proposal = OntologyProposal(namespace="http://derived.example/", new_terms=[
        _term("n1", "value", "Construction works"), _term("n2", "class", "special school building")],
        covered=[CoveredTerm(seed_term=EX + "Works", label="building works")])
    result = score_ontology_proposal(gold, proposal, matches=key_matches(gold, proposal), recall=0,
                                     non_duplicate=0, attachment=0)
    assert result.diagnostics["recall_exact"] == 0.0, "neither compound was proposed whole"
    assert result.gate["recall"] == 0.5 and result.diagnostics["factored"] == [
        "Construction work for school buildings"], "airports: no proposed term names an airport"


def test_A_TERM_WITHOUT_A_DEFINITION_IS_DESCRIBED_BY_ITS_BROADER_TERM_FOR_MATCHING() -> None:
    from rag_wright.evals.ontology import gold_terms

    _, gold = _gold()
    paving = next(t for t in gold_terms(gold) if t.id == EX + "Tender")
    assert paving.definition == "A kind of Procedure."


def test_A_TERM_THE_CORPUS_USES_ONLY_IN_ANOTHER_SENSE_IS_NOT_SUPPORTED() -> None:
    graph = rdflib.Graph().parse(data=TTL, format="turtle")
    gold = build_ontology_gold(graph, CORPUS, not_supported=[EX + "Fund"])
    assert EX + "Fund" not in gold.supported and EX + "Lot" in gold.supported
