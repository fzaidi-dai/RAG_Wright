"""OD-6: Link -- consolidated terms against a read-only seed: covered (a synonym of a seed term), uncertain (review),
or new with its relations resolved to the seed or to other new terms. Classes and values are one concept family.
Hermetic: a fake embedder and a fake judge."""

from __future__ import annotations

from rag_wright.contracts.ontology_derivation import CandidateTerm, ConsolidatedTerm, Evidence
from rag_wright.ontology.derivation import link_terms
from rag_wright.ontology.matching import Term

NS = "http://derived.example/proc#"
SEED = [Term("x:Procedure", "class", "Procedure", "A procurement procedure."),
        Term("x:Lot", "class", "Lot", "A part of a procurement."),
        Term("x:Buyer", "class", "Buyer", "Who buys."),
        Term("x:Works", "class", "Works", "Construction work."),
        Term("x:hasEstimatedValue", "datatype_property", "has Estimated Value", "The value estimated.")]


def _t(tid, kind, label, *, parent=None, domain=None, definition="", docs=1) -> ConsolidatedTerm:
    member = CandidateTerm(unit_index=0, kind=kind, label=label, quote=label,
                           evidence=Evidence(unit_id="0", span_id="s0", quote=label))
    return ConsolidatedTerm(id=tid, kind=kind, label=label, definition=definition or f"what {label} is",
                            members=[member], support_documents=docs, support_units=docs,
                            parent=parent or {}, domain=domain or {})


class Judge:
    def __init__(self, verdicts):
        self.verdicts = verdicts  # {(wording label, seed label): (relation, p_same)}

    async def __call__(self, wording, candidates):
        return {t.id: self.verdicts.get((wording.label, t.label), ("unrelated", 0.0)) for t in candidates}


def _embed(texts):
    return [[1.0, float(len(t) % 5)] for t in texts]


async def _link(terms, verdicts):
    return await link_terms(terms, SEED, namespace=NS, embed=_embed, judge=Judge(verdicts))


async def test_A_SEED_TERM_BY_KEY_OR_BY_THE_JUDGE_IS_COVERED_NOT_NEW() -> None:
    proposal = await _link([_t("t1", "class", "lots"), _t("t2", "class", "Contracting authority")],
                           {("Contracting authority", "Buyer"): ("same", 0.92)})
    assert {(c.seed_term, c.label) for c in proposal.covered} == {("x:Lot", "lots"),
                                                                  ("x:Buyer", "Contracting authority")}
    assert proposal.new_terms == [] and proposal.covered[0].evidence


async def test_A_NEW_TERM_IS_MINTED_IN_THE_NAMESPACE_WITH_ITS_PARENT_FROM_VOTES_OR_THE_JUDGE() -> None:
    proposal = await _link([
        _t("t1", "class", "Road works", parent={"works": 2}),                     # vote -> seed term by key
        _t("t2", "class", "Paving"),                                              # no vote: the judge's broader
        _t("t3", "class", "Kerb laying", parent={"Road works": 1}),               # vote -> another new term
        _t("t4", "datatype_property", "Completion date", domain={"Lot": 1})],
        {("Paving", "Works"): ("broader", 0.05)})
    new = {t.label: t for t in proposal.new_terms}
    assert all(t.id.startswith(NS) for t in new.values()) and len({t.id for t in new.values()}) == 4
    assert new["Road works"].parent == "x:Works" and new["Paving"].parent == "x:Works"
    assert new["Kerb laying"].parent == new["Road works"].id
    assert new["Completion date"].domain == ["x:Lot"] and new["Road works"].evidence


async def test_A_SAME_BELOW_THE_CUT_OR_TWICE_GOES_TO_REVIEW() -> None:
    proposal = await _link([_t("t1", "class", "Purchaser"), _t("t2", "class", "Tenderer organisation")],
                           {("Purchaser", "Buyer"): ("same", 0.6),
                            ("Tenderer organisation", "Buyer"): ("same", 0.9),
                            ("Tenderer organisation", "Procedure"): ("same", 0.85)})
    assert {t.label for t in proposal.uncertain} == {"Purchaser", "Tenderer organisation"}
    assert proposal.new_terms == [] and proposal.covered == []


async def test_A_VALUE_AND_A_CLASS_ARE_ONE_CONCEPT_SO_A_PROPOSED_VALUE_CAN_BE_COVERED_BY_A_SEED_CLASS() -> None:
    proposal = await _link([_t("t1", "value", "Works")], {})
    assert [(c.seed_term, c.label) for c in proposal.covered] == [("x:Works", "Works")] and proposal.conflicts == []


async def test_A_CLASS_SHARING_A_KEY_WITH_A_SEED_PROPERTY_IS_NEW_NOT_A_CONFLICT() -> None:
    proposal = await _link([_t("t1", "class", "Estimated value")], {})
    assert [t.label for t in proposal.new_terms] == ["Estimated value"] and proposal.conflicts == []


async def test_THE_PROPOSAL_NEVER_MINTS_IN_THE_SEED_NAMESPACE_AND_TWO_LABELS_NEVER_SHARE_AN_ID() -> None:
    proposal = await _link([_t("t1", "class", "Site works!"), _t("t2", "class", "Site-works")], {})
    ids = [t.id for t in proposal.new_terms]
    assert len(ids) == len(set(ids)) == 2 and proposal.namespace == NS


async def test_A_SEED_PARENT_THE_JUDGE_FOUND_BEATS_A_VOTE_FOR_A_NEW_WRAPPER() -> None:
    proposal = await _link([_t("t1", "class", "Associated works"),
                            _t("t2", "class", "Excavation", parent={"Associated works": 3})],
                           {("Excavation", "Works"): ("broader", 0.05)})
    new = {t.label: t for t in proposal.new_terms}
    assert new["Excavation"].parent == "x:Works"


async def test_A_VALUE_JOINS_ITS_SEED_PARENTS_VALUE_SET_DIRECTLY_OR_THROUGH_A_NEW_PARENT() -> None:
    seed = [*SEED, Term("cpv:45200000", "value", "Civil works", "Works of civil engineering.", "cpv:scheme")]
    proposal = await link_terms([_t("t1", "value", "Road surfacing", parent={"Civil works": 1}),
                                 _t("t2", "value", "Pothole repair", parent={"Road surfacing": 1})],
                                seed, namespace=NS, embed=_embed, judge=Judge({}))
    new = {t.label: t for t in proposal.new_terms}
    assert new["Road surfacing"].parent == "cpv:45200000" and new["Road surfacing"].in_scheme == "cpv:scheme"
    assert new["Pothole repair"].parent == new["Road surfacing"].id and new["Pothole repair"].in_scheme == "cpv:scheme"


async def test_A_PROPERTYS_DOMAIN_KEEPS_BOTH_ITS_SEED_AND_ITS_NEW_CLASSES() -> None:
    """OD-9 live: an imported `title` column on `lot` and `tender` kept only the seed's Lot."""
    proposal = await _link([_t("t1", "class", "Tender notice"),
                            _t("t2", "datatype_property", "has title", domain={"Lot": 1, "Tender notice": 1})], {})
    new = {t.label: t for t in proposal.new_terms}
    assert new["has title"].domain == ["x:Lot", new["Tender notice"].id]


async def test_A_KEY_THE_LEMMATISER_GIVES_TWO_TERMS_GOES_TO_THE_CLOSEST_WORDING() -> None:
    from rag_wright.ontology.matching import TermMatcher, Wording

    seed = [Term("x:Tender", "class", "Tender", "An offer."), Term("x:Tenderer", "class", "Tenderer", "Who offers."),
            Term("x:defines", "object_property", "defines Lot", ""),
            Term("x:specifies", "object_property", "specifies Lot", "")]
    matcher = TermMatcher(seed, embed=_embed, judge=Judge({}))
    found = await matcher.match([Wording("w1", "class", "tenders"), Wording("w2", "class", "tenderer"),
                                 Wording("w3", "object_property", "has Lot")])
    assert [(m.term, m.step) for m in found][:2] == [("x:Tender", 1), ("x:Tenderer", 1)]
    assert found[2].step != 1, "two properties equally close (their verbs dropped) decide nothing"
