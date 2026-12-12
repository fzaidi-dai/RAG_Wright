"""OD-16 (ADR-0163 decision 6): a user's question checked against the pack. The terms it names are proposed and
grounded in the question as in a document, then linked against the pack and its accepted deltas; each it lacks is
flagged into the review queue (`source="unresolved"`, the question its quote) and a coverage score returned.
Hermetic: the in-memory store of the OD-14 tests and the flagger tests' fake proposer, embedder and judge."""

from __future__ import annotations

from rag_wright.api import ainvoke_subgraph, engine_capabilities
from rag_wright.contracts.ontology_derivation import ReviewDecision
from rag_wright.ontology.coverage import question_coverage
from rag_wright.ontology.flags import set_flag_status, term_flags
from rag_wright.ontology.update import update_term
from tests.ontology_derivation.test_flags import _decide, _judge, _structured
from tests.ontology_derivation.test_update import NS, SITE, SPANS, _seed, _Ws

QUESTION = "At the site, who logged each borehole last week?"


def _embed(texts):
    return [[1.0, float(len(t) % 5)] for t in texts]


async def _ask(ws, tmp_path, question=QUESTION):
    return await question_coverage(ws, question, seed=_seed(tmp_path), embed=_embed, judge=_judge,
                                   decide=_decide, structured=_structured, model="m")


async def test_AN_UNCOVERED_TERM_IS_FLAGGED_WITH_THE_QUESTION_AND_COVERAGE_SCORED(tmp_path) -> None:
    ws = _Ws(SPANS)
    out = await _ask(ws, tmp_path)
    assert out.coverage == 0.5 and [c.seed_term for c in out.covered] == [SITE] and out.uncovered == ["Borehole"]
    (entry,) = term_flags(ws)
    assert entry.label == "Borehole" and entry.source == "unresolved" and entry.parent_candidates[0] == SITE
    assert entry.evidence[0].quote == "each borehole" and entry.documents[0].startswith("question:")
    assert out.flags == [entry]


async def test_THE_SAME_QUESTION_TWICE_IS_ONE_SUPPORT_AND_ANOTHER_ADDS_ONE(tmp_path) -> None:
    ws = _Ws(SPANS)
    await _ask(ws, tmp_path)
    await _ask(ws, tmp_path)
    await _ask(ws, tmp_path, "How deep is each borehole?")
    (entry,) = term_flags(ws)
    assert len(entry.documents) == 2


async def test_AN_ACCEPTED_DELTA_COVERS_THE_TERM_AND_A_REJECTED_ONE_IS_NOT_FLAGGED_AGAIN(tmp_path) -> None:
    ws = _Ws(SPANS)
    await _ask(ws, tmp_path)
    await update_term(ws, ReviewDecision(id="concept:borehole", action="accept", parent=SITE), seed=_seed(tmp_path),
                      namespace=NS)
    assert (await _ask(ws, tmp_path)).coverage == 1.0

    ws = _Ws(SPANS)
    await _ask(ws, tmp_path)
    set_flag_status(ws, "concept:borehole", "rejected")
    again = await _ask(ws, tmp_path)
    assert again.coverage == 0.5 and again.uncovered == ["Borehole"] and again.flags == []


async def test_A_QUESTION_NAMING_NO_TERM_HAS_NO_COVERAGE(tmp_path) -> None:
    out = await _ask(_Ws(SPANS), tmp_path, "What happened?")
    assert out.coverage is None and out.flags == []


def test_IT_IS_A_REGISTERED_SUBGRAPH_WITH_ITS_INPUT_CONTRACT() -> None:
    m = {m.slug: m for m in engine_capabilities()}["ontology_question_coverage"]
    assert m.kind == "subgraph" and m.input_contract.endswith(":CoverageRequest")
    assert len(m.representative_queries) >= 3


async def test_BY_NAME_IT_REFUSES_A_BLANK_QUESTION(tmp_path) -> None:
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        await ainvoke_subgraph("ontology_question_coverage", {"question": "", "seed": _seed(tmp_path)},
                               resources=_Ws(SPANS))


PROMPTS: list[str] = []


def _proposing(*candidates):
    """A proposer naming `candidates` (kind, label, quote) in every prompt."""
    from types import SimpleNamespace

    class Candidate(SimpleNamespace):
        def model_dump(self):
            return dict(vars(self))

    class Runnable:
        async def ainvoke(self, prompt):
            PROMPTS.append(str(prompt))
            return SimpleNamespace(candidates=[Candidate(kind=k, label=label, definition="", quote=q, parent=None,
                                                         domain=None, range=None) for k, label, q in candidates])
    return lambda model, schema, **_: Runnable()


async def test_ONLY_A_KEY_COVERS_A_JUDGES_SAME_IS_FLAGGED_FOR_REVIEW_AND_A_BARE_VERB_IS_NO_TERM(tmp_path) -> None:
    async def judge(wording, candidates):
        return {t.id: ("same", 0.95) if (wording.label, t.label) == ("Parcel", "Lot") else ("unrelated", 0.0)
                for t in candidates}

    ws = _Ws(SPANS)
    out = await question_coverage(
        ws, "Which parcel includes the site, and what applies to it?", seed=_seed(tmp_path), embed=_embed, judge=judge, decide=_decide,
        model="m", structured=_proposing(("class", "Parcel", "parcel"), ("class", "Site", "the site"),
                                         ("object_property", "includes", "includes"),
                                         ("object_property", "applies to", "applies to")))
    assert [c.seed_term for c in out.covered] == [SITE] and out.uncovered == ["Parcel"] and out.coverage == 0.5
    (entry,) = term_flags(ws)
    assert entry.uncertain and entry.parent_candidates == ["http://seed.test/o#Lot"]
    assert "A part of a procurement" not in PROMPTS[-1], "a question is proposed without the pack's term sheet"
