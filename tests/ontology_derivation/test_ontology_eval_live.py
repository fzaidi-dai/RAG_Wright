"""OD-2 live: the three-step matcher (lemma key, BGE-M3 candidates, Jev judging the relation) on real data.

1. On the matcher gold (business terms from eForms against ePO terms, labelled): merges are mostly right and rarely
   wrong at the default cut. Jev is not bit-repeatable, so the bands sit a little outside the measured 48 right / 2
   wrong of 78.
2. The derivation eval scores a paraphrased proposal over the procurement gold through the same matcher.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
import rdflib

from rag_wright.contracts.ontology_derivation import OntologyProposal, ProposedTerm
from rag_wright.evals.ontology import (build_ontology_gold, gold_terms, match_proposal, score_ontology_proposal)
from rag_wright.ontology.matching import TermMatcher, Wording, jev_judge

pytestmark = [pytest.mark.embed, pytest.mark.model]

GOLD = Path(__file__).parent / "gold"
EPO = "http://data.europa.eu/a4g/ontology#"
CPV = "http://data.europa.eu/cpv/cpv/"


def _graph() -> rdflib.Graph:
    graph = rdflib.Graph()
    for path in sorted(json.loads((GOLD / "manifest.json").read_text())["sha256"]):
        if path.endswith(".ttl"):
            graph.parse(GOLD / path)
    return graph


@pytest.fixture(scope="module")
def matcher_parts():
    from dotenv import load_dotenv

    from rag_wright.api import engine_capabilities, register_capability
    from rag_wright.capabilities.embedding import BGEM3Embedder

    load_dotenv()
    register_capability(next(c for c in engine_capabilities() if c.slug == "jev_decision"))
    embedder = BGEM3Embedder()
    return _graph(), (lambda texts: embedder.encode_batch(texts)[0])


async def test_THE_MATCHER_MERGES_MOSTLY_RIGHT_AND_RARELY_WRONG(matcher_parts) -> None:
    graph, embed = matcher_parts
    gold = build_ontology_gold(graph, [])
    labels: dict[tuple[str, str], dict[str, str]] = {}
    for r in csv.DictReader(open(GOLD / "matcher" / "relation_labels.csv")):
        labels.setdefault((r["bt_id"], r["business_term"]), {})[EPO + r["epo_term"]] = r["relation"]
    described = {r["bt_id"]: r["description"] for r in csv.DictReader(open(GOLD / "matcher" / "business_terms.csv"))}
    kinds = {iri: gold.terms[iri].kind for pairs in labels.values() for iri in pairs if iri in gold.terms}
    wordings = [Wording(f"{bt}|{name}", kinds.get(next(iter(pairs)), "object_property"), name, described.get(bt, ""))
                for (bt, name), pairs in labels.items()]
    matcher = TermMatcher([t for t in gold_terms(gold) if t.kind != "value"], embed=embed, judge=jev_judge())
    merged = {m.wording: m.term for m in await matcher.match(wordings)}
    right = sum(labels[tuple(w.split("|", 1))].get(t) == "same" for w, t in merged.items() if t)
    wrong = sum(labels[tuple(w.split("|", 1))].get(t) not in (None, "same") for w, t in merged.items() if t)
    n_same = sum(rel == "same" for pairs in labels.values() for rel in pairs.values())
    print(f"[live] merges: right {right}, wrong {wrong}, of {n_same} same pairs over {len(wordings)} wordings",
          flush=True)
    assert right >= 40 and wrong <= 3


async def test_A_PARAPHRASED_PROPOSAL_IS_SCORED_THROUGH_THE_MATCHER(matcher_parts) -> None:
    graph, embed = matcher_parts
    notices = [json.loads(line) for line in (GOLD / "ted" / "notices.jsonl").read_text().splitlines()]
    gold = build_ontology_gold(graph, [json.dumps({k: v for k, v in n.items() if k != "classification-cpv"})
                                       for n in notices],
                               also_supported={CPV + c for n in notices for c in n["classification-cpv"]})
    proposal = OntologyProposal(namespace="http://derived.example/", new_terms=[
        ProposedTerm(id="n1", kind="value", label="Road access construction", in_scheme=CPV.rstrip("/")),
        ProposedTerm(id="n2", kind="value", label="Installing boilers"),
        ProposedTerm(id="n3", kind="class", label="Contractors", definition="A firm a contract is awarded to."),
        ProposedTerm(id="n4", kind="class", label="Buyer organisation",
                     definition="The public body that buys works, supplies or services."),
        ProposedTerm(id="n5", kind="class", label="Weather forecast")])
    matcher = TermMatcher(gold_terms(gold), embed=embed, judge=jev_judge())
    matches = await match_proposal(gold, proposal, matcher)
    result = score_ontology_proposal(gold, proposal, matches=matches, recall=0.0, non_duplicate=0.0, attachment=0.0)
    d = result.diagnostics
    print(f"[live] matches={matches} gate={result.gate} duplicates={d['duplicates']} review={d['for_review']}",
          flush=True)
    assert matches["n3"] == EPO + "Contractor", "the lemma key: Contractors -> Contractor"
    assert matches["n5"] is None and "Weather forecast" in d["for_review"]
    assert matches["n4"] in (None, EPO + "Buyer"), "ePO's Buyer is a role, not an organisation: merge or review"
