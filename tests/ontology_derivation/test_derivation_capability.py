"""OD-10b: the derivation pipeline as one subgraph, registered as `ontology_registry_derivation`. Units (and a DDL
script) in; Propose, Ground, Consolidate, Judge, Link and Emit in order; the proposal, its additions `.ttl` and its
review items out. The seed is read from pack `.ttl` files and never written. Hermetic: a fake proposer, embedder,
judge and decision model."""

from __future__ import annotations

from rdflib import Graph

from rag_wright.capabilities.invoke import capability_impl
from rag_wright.capabilities.manifests import engine_capabilities
from rag_wright.contracts.ingestion import Span, Unit
from rag_wright.contracts.ontology_derivation import DerivationRequest, OntologyProposal
from rag_wright.subgraphs.ontology_registry_derivation import ainvoke, production_ontology_registry_derivation

NS = "http://derived.test/x#"
SEED_TTL = """@prefix owl: <http://www.w3.org/2002/07/owl#> . @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
<http://seed.test/o#Site> a owl:Class ; rdfs:label "Site" ; rdfs:comment "A place where work is done." ."""


def _unit(index: int, text: str) -> Unit:
    span = Span(span_id=f"d{index}#c0#0", parent_chunk_id=f"d{index}#c0", span_index=0, start=0, end=len(text),
                text=text)
    return Unit(index=index, anchor=span, spans=[span], text=text)


class _Proposals:
    def __init__(self, candidates):
        self.candidates = candidates


class _Candidate:
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def model_dump(self):
        return dict(self.__dict__)


def _structured(model, schema, **_):
    class Runnable:
        async def ainvoke(self, prompt):
            if "borehole" in str(prompt):
                return _Proposals([_Candidate(kind="class", label="Borehole", definition="A drilled hole.",
                                              quote="each borehole", parent="Site", domain=None, range=None)])
            if "trial pit" in str(prompt):
                return _Proposals([_Candidate(kind="class", label="trial pits", definition="A dug pit.",
                                              quote="each trial pit", parent=None, domain=None, range=None)])
            return _Proposals([])
    return Runnable()


async def _judge(wording, candidates):
    return {t.id: ("unrelated", 0.0) for t in candidates}


async def _decide(state, questions):
    out = {q: {"noul": 0.1} for q in questions if q != "kind" and q != "parent"}
    if "kind" in questions:
        out["kind"] = {"choice": state["term"]["proposed_kind"], "probabilities": {}}
    if "parent" in questions:
        out["parent"] = {"choice": "c0", "probabilities": {}}
    return out


def _embed(texts):
    return [[1.0, float(len(t) % 5)] for t in texts]


async def test_THE_PIPELINE_RUNS_EVERY_STAGE_AND_RETURNS_THE_PROPOSAL_ADDITIONS_AND_REVIEW(tmp_path) -> None:
    seed = tmp_path / "seed.ttl"
    seed.write_text(SEED_TTL)
    graph = production_ontology_registry_derivation(embed=_embed, judge=_judge, decide=_decide,
                                                     structured=_structured, model="m")
    request = DerivationRequest(namespace=NS, seed=[str(seed)], units=[_unit(0, "The survey logs each borehole.")],
                                ddl="CREATE TABLE trial_pit (id INT PRIMARY KEY, depth NUMERIC);")
    out = await graph.ainvoke({"request": request})
    proposal = OntologyProposal.model_validate(out["proposal"])
    new = {t.label: t for t in proposal.new_terms}
    assert set(new) == {"Borehole", "Trial pit", "has depth"}
    assert new["has depth"].range == ["http://www.w3.org/2001/XMLSchema#decimal"], "the declared type survives"
    assert '"has_depth:DECIMAL"' in out["additions"], "and becomes the store property's type"
    assert new["Borehole"].parent == "http://seed.test/o#Site" and new["Borehole"].evidence[0].quote == "each borehole"
    assert {str(s) for s in Graph().parse(data=out["additions"], format="turtle").subjects()} >= {NS + "Borehole"}
    assert {i["item"] for i in out["review"]} == {"new_term", "store_property"}
    assert seed.read_text() == SEED_TTL, "the seed is never written"


def test_IT_IS_REGISTERED_AS_A_SUBGRAPH_INVOKED_BY_NAME() -> None:
    manifest = next(m for m in engine_capabilities() if m.slug == "ontology_registry_derivation")
    assert manifest.kind == "subgraph" and len(manifest.representative_queries) >= 2
    assert manifest.input_contract == "rag_wright.contracts.ontology_derivation:DerivationRequest"
    assert manifest.impl_ref == "rag_wright.subgraphs.ontology_registry_derivation:ainvoke"
    from rag_wright.api import register_capability
    register_capability(manifest)
    assert capability_impl("ontology_registry_derivation") is ainvoke


async def test_A_TABLE_THE_TEXT_ALSO_NAMES_IS_ONE_TERM_WITH_BOTH_SOURCES_AND_IS_NOT_JUDGED() -> None:
    """OD-11 live: the text's `batch` and the schema's `Batch` were two new terms."""
    judged = []

    async def decide(state, questions):
        judged.append(state["term"]["label"])
        return await _decide(state, questions)

    graph = production_ontology_registry_derivation(embed=_embed, judge=_judge, decide=decide,
                                                     structured=_structured, model="m")
    out = await graph.ainvoke({"request": DerivationRequest(
        namespace=NS, units=[_unit(0, "The crew logs each trial pit.")],
        ddl="CREATE TABLE trial_pit (id INT PRIMARY KEY, depth NUMERIC);")})
    new = OntologyProposal.model_validate(out["proposal"]).new_terms
    pits = [t for t in new if t.kind == "class"]
    assert len(pits) == 1 and {e.unit_id for e in pits[0].evidence} == {"0", "trial_pit"}
    assert next(t for t in new if t.label == "has depth").domain == [pits[0].id]
    assert judged == [], "a term a schema declares is kept unjudged"
