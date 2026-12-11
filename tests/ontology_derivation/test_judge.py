"""OD-7a: Judge -- a decision model, once per consolidated term: is it a domain term (no: rejected, kept for review), and
which kind is it (class, value, object property, datatype property; retyped when sure). Hermetic: a fake decide."""

from __future__ import annotations

from rag_wright.contracts.ontology_derivation import CandidateTerm, ConsolidatedTerm, Evidence
from rag_wright.ontology.derivation import judge_terms, link_terms
from rag_wright.ontology.matching import Term


def _t(tid, kind, label, quote=None) -> ConsolidatedTerm:
    quote = quote or label
    member = CandidateTerm(unit_index=0, kind=kind, label=label, quote=quote,
                           evidence=Evidence(unit_id="0", span_id="s0", quote=quote))
    return ConsolidatedTerm(id=tid, kind=kind, label=label, definition=f"what {label} is", members=[member],
                            support_documents=1, support_units=1)


class Decide:
    """Answers from a table keyed by the term's label; records each state it was shown."""

    def __init__(self, table):
        self.table, self.states = table, []

    async def __call__(self, state, questions):
        self.states.append((state, questions))
        domain, kind, probability = self.table[state["term"]["label"]]
        return {"generic": {"noul": 1 - domain}, "fragment": {"noul": 0.1}, "value_of": {"noul": 0.1},
                "kind": {"choice": kind, "probabilities": {kind: probability}}}


async def test_A_TERM_JUDGED_NOT_A_DOMAIN_TERM_IS_REJECTED_NOT_DROPPED() -> None:
    decide = Decide({"Lot": (0.9, "class", 0.9), "provides": (0.2, "object_property", 0.8)})
    kept, rejected = await judge_terms([_t("t1", "class", "Lot"), _t("t2", "object_property", "provides")],
                                       decide=decide)
    assert [t.label for t in kept] == ["Lot"] and [t.label for t in rejected] == ["provides"]
    assert decide.states[0][0]["term"]["quotes"] == ["Lot"], "the judge reads the term's own evidence"


async def test_A_SURE_KIND_RETYPES_THE_TERM_AND_AN_UNSURE_ONE_KEEPS_THE_PROPOSED_KIND() -> None:
    decide = Decide({"Certification": (0.9, "object_property", 0.8), "Paving": (0.9, "value", 0.4)})
    kept, _ = await judge_terms([_t("t1", "class", "Certification"), _t("t2", "class", "Paving")], decide=decide)
    assert {t.label: t.kind for t in kept} == {"Certification": "object_property", "Paving": "class"}


async def test_A_FAILED_DECISION_KEEPS_THE_TERM_AS_PROPOSED() -> None:
    async def down(state, questions):
        raise RuntimeError("decision model unavailable")

    kept, rejected = await judge_terms([_t("t1", "class", "Lot")], decide=down)
    assert [(t.label, t.kind) for t in kept] == [("Lot", "class")] and rejected == []


async def test_REJECTED_TERMS_REACH_THE_PROPOSAL_FOR_REVIEW() -> None:
    async def judge(wording, candidates):
        return {t.id: ("unrelated", 0.0) for t in candidates}

    proposal = await link_terms([_t("t1", "class", "Lot")], [Term("x:Works", "class", "Works", "Work.")],
                                namespace="http://derived.example/p#", embed=lambda texts: [[1.0, 0.0]] * len(texts),
                                judge=judge, rejected=[_t("t2", "object_property", "provides")])
    assert [t.label for t in proposal.rejected] == ["provides"] and [t.label for t in proposal.new_terms] == ["Lot"]
