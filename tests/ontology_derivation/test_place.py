"""OD-7d: parent choice as ranking. After Link splits covered from new, a decision model chooses each new class or
value's parent among seed candidates (its nearest seed concepts, the ones the judge called broader, the ones its votes
name, and each one's own parent), each shown with its parent chain and its children: the MOST SPECIFIC candidate the
term is a kind of, or `none` (then a new-term parent from the votes, as before). The ranked candidates are kept for
top-k scoring. Hermetic: a fake embedder, judge and decide."""

from __future__ import annotations

from rag_wright.contracts.ontology_derivation import OntologyProposal, ProposedTerm
from rag_wright.evals.ontology import GoldTerm, OntologyGold, score_ontology_proposal
from rag_wright.ontology.derivation import link_terms
from rag_wright.ontology.matching import Term
from tests.ontology_derivation.test_link import NS, _embed, _t

SEED = [Term("x:Works", "class", "Works", "Construction work."),
        Term("x:Building", "value", "Building construction work", "", "x:cpv", parents=("x:Works",)),
        Term("x:Health", "value", "Construction work for health buildings", "", "x:cpv", parents=("x:Building",)),
        Term("x:Clinic", "value", "Clinic construction work", "", "x:cpv", parents=("x:Health",))]


class Judge:
    """Link's matcher judge: every candidate unrelated; records what it was shown."""

    def __init__(self):
        self.shown = []

    async def __call__(self, wording, candidates):
        self.shown.extend(candidates)
        return {t.id: ("unrelated", 0.0) for t in candidates}


class Decide:
    """Chooses by the candidate's label; records the state and the questions."""

    def __init__(self, pick, probabilities=None):
        self.pick, self.probabilities, self.calls = pick, probabilities or {}, []

    async def __call__(self, state, questions):
        self.calls.append((state, questions))
        options = questions["parent"]["criteria"]
        chosen = next((o for o, text in options.items() if text.startswith(self.pick)), "none")
        named = {o: self.probabilities.get(text.split(" (")[0], 0.0) for o, text in options.items()}
        return {"parent": {"choice": chosen, "probabilities": {**named, chosen: 0.9}}}


async def _link(terms, decide, judge=None):
    return await link_terms(terms, SEED, namespace=NS, embed=_embed, judge=judge or Judge(), place=decide)


async def test_THE_DECISION_MODELS_MOST_SPECIFIC_CANDIDATE_IS_THE_PARENT_OVER_A_VOTE() -> None:
    proposal = await _link([_t("t1", "value", "Hospital construction work", parent={"Works": 3})],
                           Decide("Construction work for health buildings"))
    assert proposal.new_terms[0].parent == "x:Health" and proposal.new_terms[0].in_scheme == "x:cpv"


async def test_EACH_CANDIDATE_SHOWS_ITS_PARENT_CHAIN_AND_CHILDREN_AND_NONE_IS_AN_OPTION() -> None:
    decide = Decide("Construction work for health buildings")
    await _link([_t("t1", "value", "Hospital construction work")], decide)
    state, questions = decide.calls[0]
    options = questions["parent"]["criteria"]
    health = next(text for text in options.values() if text.startswith("Construction work for health buildings"))
    assert "a kind of Building construction work < Works" in health and "Clinic construction work" in health
    assert "none" in options and state["term"]["label"] == "Hospital construction work"


async def test_NONE_FALLS_BACK_TO_A_NEW_TERM_PARENT_FROM_THE_VOTES() -> None:
    proposal = await _link([_t("t1", "class", "Site works"), _t("t2", "class", "Kerb laying", parent={"Site works": 2})],
                           Decide("no such candidate"))
    new = {t.label: t for t in proposal.new_terms}
    assert new["Kerb laying"].parent == new["Site works"].id


async def test_THE_RANKED_CANDIDATES_ARE_KEPT_MOST_LIKELY_FIRST() -> None:
    proposal = await _link([_t("t1", "value", "Hospital construction work")],
                           Decide("Construction work for health buildings",
                                  {"Building construction work": 0.6, "Works": 0.05}))
    assert proposal.new_terms[0].parent_candidates[:3] == ["x:Health", "x:Building", "x:Works"]


async def test_PROPERTIES_ARE_NOT_PLACED_AND_SEED_TERMS_SHOW_THEIR_PARENT_TO_THE_MATCHER() -> None:
    decide, judge = Decide("Works"), Judge()
    await _link([_t("t1", "datatype_property", "Completion date")], decide)
    await _link([_t("t2", "value", "Hospital construction work")], Decide("Works"), judge)
    assert decide.calls == [], "a property's place is its domain and range"
    assert any(t.definition.startswith("A kind of Construction work for health buildings") for t in judge.shown)


def test_TOP_3_ATTACHMENT_COUNTS_THE_GOLD_PARENT_AMONG_THE_FIRST_THREE_CANDIDATES() -> None:
    g = "http://g.example/"
    gold = OntologyGold(terms={g + "A": GoldTerm(g + "A", "class", ("A",)),
                               g + "B": GoldTerm(g + "B", "class", ("B",), frozenset({g + "A"}))},
                        supported=frozenset({g + "A", g + "B"}), held_out=frozenset({g + "B"}))
    term = ProposedTerm(id="n:B", kind="class", label="B", parent=g + "X", parent_candidates=[g + "X", g + "Y", g + "A"])
    result = score_ontology_proposal(gold, OntologyProposal(namespace="n:", new_terms=[term]), matches={"n:B": g + "B"},
                                     recall=0, non_duplicate=0, attachment=0)
    assert result.gate["attachment"] == 0.0 and result.diagnostics["attachment_parent_top3"] == 1.0


async def test_A_CANDIDATE_UNDER_ANOTHER_CANDIDATE_IS_MARKED_AS_ITS_NARROWER_KIND() -> None:
    decide = Decide("Works")
    await _link([_t("t1", "value", "Hospital construction work")], decide)
    options = decide.calls[0][1]["parent"]["criteria"]
    slot = {text.split(" (")[0]: o for o, text in options.items()}
    assert f"a narrower kind of candidate {slot['Construction work for health buildings']}" in \
        options[slot["Clinic construction work"]]


async def test_A_CANDIDATE_NAMED_BY_THE_TERMS_WORDS_AND_MORE_IS_NEVER_ITS_PARENT() -> None:
    """OD-15: 'Construction work' was placed under 'Structures construction work', its own narrower kind: a label
    with every word of the term's and more names a narrower kind (Clinic construction work is a construction work),
    so it is never offered as the term's parent; a candidate that adds no words to it still is."""
    from rag_wright.contracts.ontology_derivation import CandidateTerm, ConsolidatedTerm
    from rag_wright.ontology.derivation import place_terms

    seed = [Term("x:Struct", "value", "Structures construction works", ""),
            Term("x:Site", "value", "Site preparation work", ""),
            Term("x:Engineering", "value", "Engineering and construction", ""),
            Term("x:Union", "value", "Construction and demolition work", "")]  # a union: broader, still offered
    decide = Decide("Site preparation work")
    term = ConsolidatedTerm(id="t", kind="value", label="Construction work", members=[
        CandidateTerm(unit_index=0, kind="value", label="Construction work", quote="construction work")])
    ranked = (await place_terms([term], seed, {"t": ["x:Struct", "x:Site", "x:Engineering", "x:Union"]}, decide))["t"]
    offered = " ".join(decide.calls[0][1]["parent"]["criteria"].values())
    assert "Structures construction works" not in offered
    assert "Site preparation work" in offered and "Engineering and construction" in offered
    assert "Construction and demolition work" in offered, "a label joining kinds names their union, a broader kind"
    assert "x:Struct" not in ranked
