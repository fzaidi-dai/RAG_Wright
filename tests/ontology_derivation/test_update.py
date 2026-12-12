"""OD-14 (ADR-0163 decision 6): a reviewer's decision on one queue entry, applied by a one-term update. Accept mints
the term (placed, with the reviewer's direction shown, when no parent is given), synonym adds the wordings to a pack
term, reject adds nothing; each is a numbered delta that loads with the pack, the spans citing the term are tagged
with it, and the entry keeps its decision. Hermetic: an in-memory store, a fake embedder and decision model."""

from __future__ import annotations

import json

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDFS, SKOS

from rag_wright.contracts.ontology_derivation import Evidence, ReviewDecision, TermFlag
from rag_wright.ontology.flags import flag_terms, term_flags
from rag_wright.ontology.update import _relies_on, term_additions, term_deltas, update_term
from rag_wright.store.seam import Contains

NS = "https://example.test/derived#"
SITE = "http://seed.test/o#Site"
SEED_TTL = """@prefix owl: <http://www.w3.org/2002/07/owl#> . @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
<http://seed.test/o#Site> a owl:Class ; rdfs:label "Site" ; rdfs:comment "A place where work is done." .
<http://seed.test/o#Lot> a owl:Class ; rdfs:label "Lot" ; rdfs:comment "A part of a procurement." ."""
KEYS = {"OntologyFlag": "flag_key", "OntologyDelta": "flag_key", "Span": "span_id"}


def _matches(row, where):
    for k, v in (where or {}).items():
        got = row.get(k)
        if isinstance(v, Contains):
            if got is None or v.text.lower() not in got.lower():
                return False
        elif isinstance(v, list):
            if got not in v:
                return False
        elif got != v:
            return False
    return True


class _Store:
    def __init__(self, spans):
        self.rows: dict[str, dict] = {t: {} for t in KEYS}
        for sid, text in spans.items():
            self.rows["Span"][sid] = {"span_id": sid, "text": text}

    def kg_write(self, nodes, edges=(), *, ensure_edges=False):
        for n in nodes:
            assert n.key_field == KEYS[n.type]
            self.rows[n.type][n.props[n.key_field]] = dict(n.props)

    def kg_read(self, node_type, *, where=None, fields=None, order_by=None, **_):
        rows = [dict(r) for r in self.rows[node_type].values() if _matches(r, where)]
        return sorted(rows, key=lambda r: r[order_by]) if order_by else rows

    def kg_update(self, type_name, *, set, where=None, **_):
        hit = [r for r in self.rows[type_name].values() if _matches(r, where)]
        for r in hit:
            r.update(set)
        return len(hit)


class _Ws:
    def __init__(self, spans):
        self._store = _Store(spans)


SPANS = {"d1#c0#0": "Drill the borehole at the site.", "d2#c3#1": "Each Borehole is logged.",
         "d3#c1#0": "The boreholes are capped.", "d4#c0#0": "A subborehole is not one."}


async def _ws():
    ws = _Ws(SPANS)
    await flag_terms(ws, [TermFlag(kind="class", label="Borehole", alt_labels=["boreholes"], documents=["d1"],
                                   definition="A hole drilled to sample the ground.",
                                   evidence=[Evidence(unit_id="0", span_id="d1#c0#0", quote="the borehole",
                                                      chunk_id="d1#c0")])])
    return ws


def _seed(tmp_path):
    path = tmp_path / "seed.ttl"
    path.write_text(SEED_TTL, encoding="utf-8")
    return [str(path)]


def _embed(texts):
    return [[1.0, 0.0] if "Site" in t or "Borehole" in t else [0.0, 1.0] for t in texts]


async def _no_decide(state, questions):
    raise AssertionError("no decision-model call when the reviewer gives the parent")


async def test_AN_ACCEPTED_TERM_IS_A_NUMBERED_DELTA_AND_TAGS_EVERY_SPAN_NAMING_IT(tmp_path) -> None:
    ws = await _ws()
    delta = await update_term(ws, ReviewDecision(id="concept:borehole", action="accept", parent=SITE, reviewer="r1"),
                              seed=_seed(tmp_path), namespace=NS, embed=_embed, decide=_no_decide)
    assert (delta.version, delta.term) == (1, NS + "Borehole")
    g = Graph().parse(data=delta.additions, format="turtle")
    assert (URIRef(NS + "Borehole"), RDFS.subClassOf, URIRef(SITE)) in g
    assert sorted(delta.spans) == ["d1#c0#0", "d2#c3#1", "d3#c1#0"], "quoted, and each whole-word wording"
    assert json.loads(ws._store.rows["Span"]["d2#c3#1"]["terms"]) == [NS + "Borehole"]
    assert "terms" not in ws._store.rows["Span"]["d4#c0#0"]
    (entry,) = term_flags(ws, status="accepted")
    assert entry.decision.reviewer == "r1" and term_flags(ws) == []
    assert [d.version for d in term_deltas(ws)] == [1]


async def test_WITHOUT_A_PARENT_THE_TERM_IS_PLACED_WITH_THE_REVIEWERS_DIRECTION_SHOWN(tmp_path) -> None:
    seen = {}

    async def decide(state, questions):
        seen.update(state["term"])
        options = questions["parent"]["criteria"]
        site = next(o for o, text in options.items() if text.startswith("Site"))
        return {"parent": {"choice": site, "probabilities": {site: 0.9}}}

    ws = await _ws()
    delta = await update_term(ws, ReviewDecision(id="concept:borehole", action="accept",
                                                 direction="it is a kind of site, not of lot"),
                              seed=_seed(tmp_path), namespace=NS, embed=_embed, decide=decide)
    assert seen["reviewer_direction"] == "it is a kind of site, not of lot"
    assert (URIRef(delta.term), RDFS.subClassOf, URIRef(SITE)) in Graph().parse(data=delta.additions,
                                                                                format="turtle")


async def test_A_SYNONYM_ADDS_THE_WORDINGS_TO_THE_PACK_TERM_AND_TAGS_SPANS_WITH_IT(tmp_path) -> None:
    ws = await _ws()
    delta = await update_term(ws, ReviewDecision(id="concept:borehole", action="synonym", seed_term=SITE),
                              seed=_seed(tmp_path), namespace=NS, embed=_embed, decide=_no_decide)
    g = Graph().parse(data=term_additions(ws), format="turtle")
    assert {(URIRef(SITE), SKOS.altLabel, Literal(w, lang="en")) for w in ("Borehole", "boreholes")} <= set(g)
    assert delta.term == SITE and json.loads(ws._store.rows["Span"]["d1#c0#0"]["terms"]) == [SITE]


async def test_A_REJECTION_ADDS_NOTHING_AND_IS_KEPT(tmp_path) -> None:
    ws = await _ws()
    delta = await update_term(ws, ReviewDecision(id="concept:borehole", action="reject", direction="too specific"),
                              seed=_seed(tmp_path), namespace=NS, embed=_embed, decide=_no_decide)
    assert (delta.additions, delta.term, delta.spans) == ("", None, [])
    assert all("terms" not in r for r in ws._store.rows["Span"].values())
    assert term_flags(ws, status="rejected")[0].decision.direction == "too specific"
    with pytest.raises(ValueError, match="already rejected"):
        await update_term(ws, ReviewDecision(id="concept:borehole", action="accept", parent=SITE),
                          seed=_seed(tmp_path), namespace=NS, embed=_embed, decide=_no_decide)


async def test_ACCEPTING_A_TERM_THE_PACK_OR_AN_EARLIER_DELTA_HAS_IS_REFUSED(tmp_path) -> None:
    ws = await _ws()
    await update_term(ws, ReviewDecision(id="concept:borehole", action="accept", parent=SITE),
                      seed=_seed(tmp_path), namespace=NS, embed=_embed, decide=_no_decide)
    await flag_terms(ws, [TermFlag(kind="class", label="Site", source="agent", documents=["d8"]),
                          TermFlag(kind="datatype_property", label="Borehole", documents=["d9"])])
    with pytest.raises(ValueError, match="not a term of the pack"):
        await update_term(ws, ReviewDecision(id="property:borehole", action="accept", parent=SITE + "x"),
                          seed=_seed(tmp_path), namespace=NS, embed=_embed, decide=_no_decide)
    for key in ("concept:site", "property:borehole"):  # a pack term; a kind changed onto an earlier delta's term
        with pytest.raises(ValueError, match="synonym"):
            await update_term(ws, ReviewDecision(id=key, action="accept", kind="class", parent=SITE),
                              seed=_seed(tmp_path), namespace=NS, embed=_embed, decide=_no_decide)
    delta = await update_term(ws, ReviewDecision(id="property:borehole", action="synonym", seed_term=NS + "Borehole"),
                              seed=_seed(tmp_path), namespace=NS, embed=_embed, decide=_no_decide)
    assert delta.version == 2 and [f.key for f in term_flags(ws)] == ["concept:site"], "a refusal writes nothing"


LOT = "http://seed.test/o#Lot"
SEED_WITHOUT_SITE = """@prefix owl: <http://www.w3.org/2002/07/owl#> . @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
<http://seed.test/o#Lot> a owl:Class ; rdfs:label "Lot" ; rdfs:comment "A part of a procurement." .
<http://seed.test/o#Gravel> a <http://www.w3.org/2004/02/skos/core#Concept> ;
    <http://www.w3.org/2004/02/skos/core#prefLabel> "Gravel" ;
    <http://www.w3.org/2004/02/skos/core#inScheme> <http://seed.test/o#Materials> ."""


def test_A_TERM_THE_PACK_ONLY_USES_IS_IN_IT() -> None:
    assert _relies_on("""@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
<urn:x#Pea> a skos:Concept ; skos:prefLabel "Pea gravel" ; skos:broader <http://seed.test/o#Gravel> ;
    skos:inScheme <http://seed.test/o#Materials> .""") == ["http://seed.test/o#Gravel", "http://seed.test/o#Materials"]


async def test_A_VALUE_SET_THE_PACK_USES_BUT_NEVER_DECLARES_KEEPS_ITS_DELTAS(tmp_path) -> None:
    ws = await _ws()
    pack = tmp_path / "pack.ttl"
    pack.write_text(SEED_WITHOUT_SITE, encoding="utf-8")
    await flag_terms(ws, [TermFlag(kind="value", label="Pea gravel", documents=["d1"])])
    await update_term(ws, ReviewDecision(id="concept:peagravel", action="accept", parent="http://seed.test/o#Gravel"),
                      seed=[str(pack)], namespace=NS, embed=_embed, decide=_no_decide)
    (delta,) = [d for d in term_deltas(ws, seed=[str(pack)]) if d.flag_key == "concept:peagravel"]
    assert "http://seed.test/o#Materials" in delta.relies_on and delta.incompatible == []


async def _drifted(tmp_path):
    """Borehole accepted under Site, then Core sample under Borehole, then Parcel made a synonym of Lot; then the
    pack drops Site."""
    ws = await _ws()
    seed = _seed(tmp_path)
    await update_term(ws, ReviewDecision(id="concept:borehole", action="accept", parent=SITE), seed=seed,
                      namespace=NS, embed=_embed, decide=_no_decide)
    await flag_terms(ws, [TermFlag(kind="class", label="Core sample", documents=["d1"]),
                          TermFlag(kind="class", label="Parcel", documents=["d1"])])
    await update_term(ws, ReviewDecision(id="concept:coresample", action="accept", parent=NS + "Borehole"),
                      seed=seed, namespace=NS, embed=_embed, decide=_no_decide)
    await update_term(ws, ReviewDecision(id="concept:parcel", action="synonym", seed_term=LOT), seed=seed,
                      namespace=NS, embed=_embed, decide=_no_decide)
    dropped = tmp_path / "seed_v2.ttl"
    dropped.write_text(SEED_WITHOUT_SITE, encoding="utf-8")
    return ws, seed, [str(dropped)]


async def test_A_DELTA_RECORDS_THE_PACK_TERMS_IT_RELIES_ON(tmp_path) -> None:
    ws, seed, _ = await _drifted(tmp_path)
    deltas = term_deltas(ws, seed=seed)
    assert [d.relies_on for d in deltas] == [[SITE], [NS + "Borehole"], [LOT]]
    assert all(d.incompatible == [] for d in deltas)


async def test_A_SEED_THAT_DROPS_A_TERM_MAKES_ITS_DELTAS_AND_THOSE_BUILT_ON_THEM_INCOMPATIBLE(tmp_path, caplog) -> None:
    ws, _, dropped = await _drifted(tmp_path)
    deltas = term_deltas(ws, seed=dropped)
    assert [d.incompatible for d in deltas] == [[SITE], [NS + "Borehole"], []]
    with caplog.at_level("WARNING"):
        g = Graph().parse(data=term_additions(ws, seed=dropped), format="turtle")
    assert (None, RDFS.subClassOf, URIRef(SITE)) not in g and (URIRef(NS + "Borehole"), None, None) not in g
    assert (URIRef(LOT), SKOS.altLabel, Literal("Parcel", lang="en")) in g
    assert "incompatible" in caplog.text and "v1" in caplog.text


async def test_A_DECISION_IS_NEVER_PLACED_ON_AN_INCOMPATIBLE_DELTAS_TERM(tmp_path) -> None:
    ws, _, dropped = await _drifted(tmp_path)
    await flag_terms(ws, [TermFlag(kind="class", label="Casing", documents=["d1"])])
    with pytest.raises(ValueError, match="not a term of the pack"):
        await update_term(ws, ReviewDecision(id="concept:casing", action="accept", parent=NS + "Borehole"),
                          seed=dropped, namespace=NS, embed=_embed, decide=_no_decide)
