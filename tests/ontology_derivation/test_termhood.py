"""OD-7e: one termhood test. Flags computed without a model (a digit in the label, four or more words, a seed label
with one word more) are shown to the decision model, which answers literal questions once per term (a generic word? a
fragment of a sentence? a value describing something?). Code combines the answers into one action: reject (a generic
word or a fragment), demote (kept as a value) or keep. Generalising is left to review. Hermetic: a fake decide."""

from __future__ import annotations

from rag_wright.ontology.derivation import judge_terms, termhood, termhood_flags
from rag_wright.ontology.matching import Term
from tests.ontology_derivation.test_judge import _t

YES, NO = 0.9, 0.1


class Decide:
    """Answers keyed by the term's label (defaults: a kept class); records the states and questions."""

    def __init__(self, table=None):
        self.table, self.calls = table or {}, []

    async def __call__(self, state, questions):
        self.calls.append((state, questions))
        a = {"generic": NO, "fragment": NO, "value_of": NO, "kind": "class",
             **self.table.get(state["term"]["label"], {})}
        return {**{q: {"noul": a[q]} for q in ("generic", "fragment", "value_of")},
                "kind": {"choice": a["kind"], "probabilities": {a["kind"]: 0.9}}}


def test_FLAGS_NEED_NO_MODEL() -> None:
    seed = {"excavator", "fence"}
    assert termhood_flags("Stage 5", seed) == ["its label has a digit"]
    assert termhood_flags("Material of archaeological significance", seed) == ["its label has four or more words"]
    assert termhood_flags("Large Excavator", seed) == ["its label is the existing term 'excavator' with a word more"]
    assert termhood_flags("Footpath", seed) == []


async def test_EACH_ANSWER_COMBINES_INTO_ONE_ACTION() -> None:
    decide = Decide({"Response": {"generic": YES}, "has level": {"fragment": YES}, "Modular": {"value_of": YES},
                     "Lot": {"value_of": 0.7}})
    terms = [_t(f"t{i}", "class", label) for i, label in enumerate(["Footpath", "Response", "has level", "Modular",
                                                                     "Lot"])]
    judged = await termhood(terms, decide=decide)
    assert [a for a, _ in judged] == ["keep", "reject", "reject", "demote", "keep"], "demoting needs 0.75"
    assert judged[3][1].kind == "value"


async def test_THE_FLAGS_ARE_SHOWN_TO_THE_DECISION_MODEL() -> None:
    decide = Decide()
    await termhood([_t("t1", "class", "Heritage Glasshouse")], decide=decide,
                   seed=[Term("x:G", "class", "Glasshouse", "")])
    assert decide.calls[0][0]["term"]["flags"] == ["its label is the existing term 'glasshouse' with a word more"]


async def test_JUDGE_KEEPS_DEMOTED_TERMS_AND_REJECTS_THE_REST() -> None:
    decide = Decide({"Response": {"generic": YES}, "Modular": {"value_of": YES}})
    kept, rejected = await judge_terms([_t("t1", "class", "Response"), _t("t2", "class", "Modular")], decide=decide)
    assert [(t.label, t.kind) for t in kept] == [("Modular", "value")] and [t.label for t in rejected] == ["Response"]
