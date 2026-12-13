"""OD-5: Consolidate -- grounded candidates from the whole corpus become consolidated terms: one per concept, with its
label variants, members, support and relation votes. Hermetic: a fake embedder and a fake judge."""

from __future__ import annotations

from rag_wright.contracts.ontology_derivation import CandidateTerm, Evidence
from rag_wright.ontology.derivation import consolidate_terms


def _c(unit: int, kind: str, label: str, definition: str = "", **kw) -> CandidateTerm:
    return CandidateTerm(unit_index=unit, kind=kind, label=label, definition=definition or f"what {label} is",
                         quote=label, evidence=Evidence(unit_id=str(unit), span_id=f"s{unit}", quote=label), **kw)


DOCS = {0: "d1", 1: "d1", 2: "d2", 3: "d3"}


class FakeJudge:
    """Says `same` (0.9) for the pairs in `same`, `related` otherwise; records who was asked about whom."""

    def __init__(self, *same: tuple[str, str]):
        self.same = {frozenset(p) for p in same}
        self.asked: list[tuple[str, list[str]]] = []

    async def __call__(self, wording, candidates):
        self.asked.append((wording.label, [t.label for t in candidates]))
        return {t.id: (("same", 0.9) if frozenset((wording.label, t.label)) in self.same else ("related", 0.1))
                for t in candidates}


def _embed(texts):
    return [[1.0, float(len(t) % 7)] for t in texts]


async def test_ONE_KEY_IS_ONE_TERM_WITH_ITS_VARIANTS_MEMBERS_AND_SUPPORT() -> None:
    terms = await consolidate_terms([_c(0, "class", "Lot"), _c(2, "class", "lots"), _c(3, "class", "Lot"),
                                     _c(1, "class", "Tender")], document_of=DOCS, embed=_embed, judge=FakeJudge())
    lot = next(t for t in terms if t.label == "Lot")
    assert lot.alt_labels == ["lots"] and len(lot.members) == 3
    assert (lot.support_documents, lot.support_units) == (3, 3)
    assert [t.label for t in terms] == ["Lot", "Tender"], "most supported first"


async def test_THE_JUDGE_MERGES_NEAR_DUPLICATES_TRANSITIVELY_AND_NEVER_ACROSS_FAMILIES() -> None:
    judge = FakeJudge(("Contracting authority", "Buyer"), ("Buyer", "Purchaser"))
    terms = await consolidate_terms([
        _c(0, "class", "Contracting authority"), _c(1, "class", "Buyer"), _c(2, "class", "Purchaser"),
        _c(3, "object_property", "Buyer")], document_of=DOCS, embed=_embed, judge=judge)
    merged = next(t for t in terms if t.kind == "class")
    assert len([t for t in terms if t.kind == "class"]) == 1
    assert set([merged.label, *merged.alt_labels]) == {"Contracting authority", "Buyer", "Purchaser"}
    assert any(t.kind == "object_property" and t.label == "Buyer" for t in terms), "a property never merges a class"
    assert all(label not in candidates for label, candidates in judge.asked), "a term is never its own candidate"


async def test_A_SAME_BELOW_THE_CUT_OR_TWO_SAMES_DO_NOT_MERGE() -> None:
    class Unsure(FakeJudge):
        async def __call__(self, wording, candidates):
            return {t.id: ("same", 0.6) for t in candidates}

    terms = await consolidate_terms([_c(0, "class", "Works"), _c(2, "class", "Building works")], document_of=DOCS,
                                    embed=_embed, judge=Unsure())
    assert len(terms) == 2


async def test_RELATION_VOTES_ARE_COUNTED_BY_LABEL_AND_THE_MOST_SUPPORTED_DEFINITION_KEPT() -> None:
    terms = await consolidate_terms([
        _c(0, "datatype_property", "estimated value", "The value a buyer estimates.", domain="Lot"),
        _c(2, "datatype_property", "Estimated values", "Estimated.", domain="Lot"),
        _c(3, "datatype_property", "estimated value", "The value a buyer estimates.", domain="Procedure")],
        document_of=DOCS, embed=_embed, judge=FakeJudge())
    (value,) = terms
    assert value.domain == {"Lot": 2, "Procedure": 1} and value.definition == "The value a buyer estimates."


async def test_A_MUTUAL_MATCH_MERGES_ONCE_AND_TERMINATES() -> None:
    import asyncio

    judge = FakeJudge(("Contracting authority", "Buyer"))
    terms = await asyncio.wait_for(consolidate_terms([_c(0, "class", "Contracting authority"), _c(2, "class", "Buyer")],
                                                     document_of=DOCS, embed=_embed, judge=judge), timeout=5)
    assert len(terms) == 1 and len(terms[0].members) == 2


async def test_SUPPORT_COUNTS_DOCUMENTS_AND_UNITS_APART() -> None:
    (lot,) = await consolidate_terms([_c(0, "class", "Lot"), _c(1, "class", "Lot")], document_of=DOCS,
                                     embed=_embed, judge=FakeJudge())
    assert (lot.support_documents, lot.support_units) == (1, 2), "units 0 and 1 are both in document d1"


async def test_A_DECLARED_MEMBER_GIVES_THE_TERM_ITS_LABEL_KIND_AND_DEFINITION() -> None:
    """OD-19d: a schema's or a bundle's term merged with read wordings keeps the form it was declared in, however
    often the text words it otherwise; the read wordings stay its alternative labels."""
    declared = [_c(0, "class", "BigQuery Dataset", "as declared"),
                _c(0, "datatype_property", "has privacy info", "as declared")]
    read = [_c(1, "class", "Dataset"), _c(2, "class", "Dataset"), _c(3, "class", "Dataset"),
            _c(1, "object_property", "has privacy info"), _c(2, "object_property", "has privacy info")]
    judge = FakeJudge(("BigQuery Dataset", "Dataset"))
    terms = await consolidate_terms([*read, *declared], document_of=DOCS, embed=_embed, judge=judge,
                                    declared=declared)
    by = {t.label: t for t in terms}
    assert by["BigQuery Dataset"].alt_labels == ["Dataset"] and by["BigQuery Dataset"].definition == "as declared"
    assert by["has privacy info"].kind == "datatype_property"
