"""OD-13 (ADR-0163 decision 6): the review queue and the ingestion flagger. A flag lands in the workspace's queue
(`OntologyFlag` vertices) keyed by its family and lemma key; a later flag of the same term merges into the pending
entry and adds support; a rejected entry is never flagged again. The flagger runs Propose, Ground, Consolidate and
Link on one document's units against the pack and flags what the pack does not cover. Hermetic: an in-memory store,
a fake proposer, embedder, judge and decision model."""

from __future__ import annotations

from rag_wright.contracts.ingestion import Span, Unit
from rag_wright.contracts.ontology_derivation import Evidence, TermFlag
from rag_wright.ontology.flags import FLAG_TYPE, flag_terms, ontology_flagger, set_flag_status, term_flags

SEED_TTL = """@prefix owl: <http://www.w3.org/2002/07/owl#> . @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
<http://seed.test/o#Site> a owl:Class ; rdfs:label "Site" ; rdfs:comment "A place where work is done." ."""


class _Store:
    def __init__(self):
        self.rows: dict[str, dict] = {}

    def kg_write(self, nodes, edges=(), *, ensure_edges=False):
        for n in nodes:
            assert n.type == FLAG_TYPE and n.key_field == "flag_key"
            self.rows[n.props["flag_key"]] = dict(n.props)

    def kg_read(self, node_type, *, where=None, **_):
        return [r for r in self.rows.values() if all(r.get(k) == v for k, v in (where or {}).items())]


class _Ws:
    def __init__(self):
        self._store = _Store()


def _flag(label, document, *, kind="class"):
    return TermFlag(kind=kind, label=label, documents=[document],
                    evidence=[Evidence(unit_id="0", quote=f"the {label.lower()}", chunk_id=f"{document}#c0")])


async def test_A_TERM_FLAGGED_AGAIN_MERGES_INTO_ITS_PENDING_ENTRY_AND_ADDS_SUPPORT() -> None:
    ws = _Ws()
    await flag_terms(ws, [_flag("Borehole", "d1")])
    await flag_terms(ws, [_flag("boreholes", "d2"), _flag("Borehole", "d2")])
    (entry,) = term_flags(ws)
    assert entry.key == "concept:borehole" and entry.status == "pending" and entry.label == "Borehole"
    assert entry.documents == ["d1", "d2"] and entry.alt_labels == ["boreholes"]
    assert {e.chunk_id for e in entry.evidence} == {"d1#c0", "d2#c0"}
    assert ws._store.rows["concept:borehole"]["support"] == 2


async def test_A_REJECTED_TERM_IS_NEVER_FLAGGED_AGAIN() -> None:
    ws = _Ws()
    await flag_terms(ws, [_flag("Borehole", "d1")])
    set_flag_status(ws, "concept:borehole", "rejected")
    assert await flag_terms(ws, [_flag("Borehole", "d2")]) == []
    assert term_flags(ws) == [] and term_flags(ws, status="rejected")[0].documents == ["d1"]


async def test_A_FLAG_THE_MATCHER_CALLS_THE_SAME_AS_A_PENDING_ENTRY_MERGES_INTO_IT() -> None:
    async def judge(wording, candidates):
        return {t.id: ("same", 0.95) for t in candidates}

    ws = _Ws()
    await flag_terms(ws, [_flag("Borehole", "d1")])
    await flag_terms(ws, [_flag("Drill hole", "d2")], embed=lambda texts: [[1.0, 0.0] for _ in texts], judge=judge)
    (entry,) = term_flags(ws)
    assert entry.alt_labels == ["Drill hole"] and entry.documents == ["d1", "d2"]


def _unit(index, doc, text):
    span = Span(span_id=f"{doc}#c{index}#0", parent_chunk_id=f"{doc}#c{index}", span_index=0, start=0,
                end=len(text), text=text)
    return Unit(index=index, anchor=span, spans=[span], text=text)


class _Doc:
    def __init__(self, doc_id):
        self.source_doc_id = doc_id


def _structured(model, schema, **_):
    class Candidate:
        def __init__(self, **kw):
            self.__dict__.update(kw)

        def model_dump(self):
            return dict(self.__dict__)

    class Reply:
        def __init__(self, candidates):
            self.candidates = candidates

    class Runnable:
        async def ainvoke(self, prompt):
            out = []
            if "borehole" in str(prompt):
                out.append(Candidate(kind="class", label="Borehole", definition="A drilled hole.",
                                     quote="each borehole", parent="Site", domain=None, range=None))
            if "site" in str(prompt):
                out.append(Candidate(kind="class", label="Site", definition="A place.", quote="the site",
                                     parent=None, domain=None, range=None))
            return Reply(out)
    return Runnable()


async def _judge(wording, candidates):
    return {t.id: ("unrelated", 0.0) for t in candidates}


async def _decide(state, questions):
    return {"parent": {"choice": "c0", "probabilities": {}}} if "parent" in questions else {}


async def test_THE_FLAGGER_FLAGS_WHAT_THE_PACK_DOES_NOT_COVER_WITH_ITS_CHUNKS_AND_PARENTS(tmp_path) -> None:
    seed = tmp_path / "seed.ttl"
    seed.write_text(SEED_TTL)
    flagger = ontology_flagger([str(seed)], embed=lambda texts: [[1.0, float(len(t) % 5)] for t in texts],
                               judge=_judge, decide=_decide, structured=_structured, model="m")
    ws = _Ws()
    await flagger(ws, _Doc("d1"), [_unit(0, "d1", "At the site the crew logs each borehole.")])
    await flagger(ws, _Doc("d2"), [_unit(0, "d2", "They logged each borehole twice.")])
    (entry,) = term_flags(ws)
    assert entry.label == "Borehole" and entry.source == "derived" and entry.documents == ["d1", "d2"]
    assert entry.parent_candidates[0] == "http://seed.test/o#Site"
    assert [e.chunk_id for e in entry.evidence] == ["d1#c0", "d2#c0"]
    assert seed.read_text() == SEED_TTL


async def test_AN_ENTRY_IS_LABELLED_BY_ITS_MOST_OFTEN_FLAGGED_WORDING() -> None:
    ws = _Ws()
    await flag_terms(ws, [_flag("Boreholes", "d1")])
    await flag_terms(ws, [_flag("Borehole", "d2")])
    (entry,) = term_flags(ws)
    assert (entry.label, entry.alt_labels) == ("Boreholes", ["Borehole"]), "a tie keeps the entry's label"
    await flag_terms(ws, [_flag("Borehole", "d3")])
    (entry,) = term_flags(ws)
    assert (entry.label, entry.alt_labels) == ("Borehole", ["Boreholes"])
    assert entry.wording_counts == {"Boreholes": 1, "Borehole": 2}
