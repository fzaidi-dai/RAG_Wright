"""OD-14 (FR-C.8, ADR-0163 decision 6): a reviewer's decision on one queue entry, applied by a one-term update.

`update_term(ws, decision, seed=..., namespace=...)` decides one pending `OntologyFlag` (the decision's `id` is the
entry's key):

- **accept**: the term is minted under `namespace` (its kind and parent as the decision gives them; otherwise a
  class or value is placed among the pack's terms by the decision model, shown the reviewer's `direction`);
- **synonym**: the entry's wordings become `skos:altLabel`s of `seed_term`;
- **reject**: nothing is added.

The pack is the seed `.ttl` files plus every earlier delta. The additions are checked to load with it as a pack
before anything is written; then the delta is stored as the next numbered `OntologyDelta`, every span citing the term
is tagged with it (`Span.terms`: the entry's quoted spans and every span naming one of its wordings), and the entry
takes its decision (kept as labelled data; a decided term is never flagged again). `term_additions` gives the deltas
as one `.ttl` to merge into the pack. The pack files are read, never written.

**Drift (OD-17).** A delta relies on pack terms: its parent, value set, domain and range, or the term a synonym's
wordings join (`relies_on`, read from its additions, so a delta stored before OD-17 has them too). Given the pack,
`term_deltas` marks a delta `incompatible` when the pack no longer has one of them, taking the deltas in order so a
delta built on an incompatible one's term is incompatible too. `term_additions` leaves those out with a warning, and
`update_term` never builds on them: a reviewer decides them again.
"""

from __future__ import annotations

import json
import logging
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Sequence

from rdflib import RDF, RDFS, Graph, URIRef
from rdflib.namespace import SKOS, XSD

from rag_wright.contracts.ontology_derivation import (CandidateTerm, ConsolidatedTerm, CoveredTerm, OntologyProposal,
                                                      ProposedTerm, ReviewDecision, TermDelta, TermFlag)
from rag_wright.evals.ontology import ontology_terms
from rag_wright.ontology.derivation import Decide, _local_name, emit_additions, place_terms
from rag_wright.ontology.flags import _write
from rag_wright.ontology.matching import Embed, TermMatcher, Wording, family, term_key, unique_keys
from rag_wright.ontology.pack_schema import load_kg_schema
from rag_wright.store.arcadedb import DELTA_TYPE, FLAG_TYPE, SPAN_TYPE
from rag_wright.store.seam import Contains, KgNode


logger = logging.getLogger(__name__)
_LINKS = (RDFS.subClassOf, RDFS.subPropertyOf, SKOS.broader, SKOS.inScheme, RDFS.domain, RDFS.range)


def _defined(g: Graph) -> set[str]:
    return {str(s) for s in g.subjects(RDF.type, None) if isinstance(s, URIRef)}


def _relies_on(additions: str) -> list[str]:
    """The terms a delta's additions point to and do not define: link targets, and the term a synonym's wordings
    join."""
    if not additions:
        return []
    g = Graph().parse(data=additions, format="turtle")
    own = _defined(g)
    out = [str(o) for p in _LINKS for o in g.objects(None, p) if isinstance(o, URIRef)]
    out += [str(s) for s in g.subjects(SKOS.altLabel, None) if isinstance(s, URIRef)]
    return sorted({r for r in out if r not in own and not r.startswith(str(XSD))})


def term_deltas(ws: Any, *, seed: Sequence[str] = ()) -> list[TermDelta]:
    """The workspace's applied decisions, oldest first, each with the pack terms it relies on; given the pack
    (`seed` `.ttl` paths), each marked with those the pack no longer has (see the module docstring)."""
    rows = ws._store.kg_read(DELTA_TYPE, order_by="version")
    deltas = [TermDelta(version=r["version"], flag_key=r["flag_key"], term=r.get("term"),
                        additions=r.get("additions") or "", decision=ReviewDecision.model_validate_json(r["decision"]),
                        spans=json.loads(r.get("spans") or "[]"), applied_at=r.get("applied_at") or "",
                        relies_on=_relies_on(r.get("additions") or "")) for r in rows]
    if not seed:
        return deltas
    pack = _graph(seed, [])  # a term the pack mentions at all is in it (CPV's value set is never declared, only used)
    known = {str(n) for triple in pack for n in triple if isinstance(n, URIRef)}
    out = []
    for d in deltas:
        missing = [r for r in d.relies_on if r not in known]
        if not missing and d.additions:
            known |= _defined(Graph().parse(data=d.additions, format="turtle"))
        out.append(d.model_copy(update={"incompatible": missing}))
    return out


def _compatible(deltas: Sequence[TermDelta]) -> list[TermDelta]:
    for d in deltas:
        if d.incompatible:
            logger.warning("delta v%d (%s) is incompatible with the pack: it relies on %s, which the pack no longer "
                           "has; left out until it is decided again", d.version, d.flag_key, ", ".join(d.incompatible))
    return [d for d in deltas if not d.incompatible]


def _graph(seed: Sequence[str], deltas: Sequence[TermDelta]) -> Graph:
    g = Graph()
    for path in seed:
        g.parse(path)
    for d in deltas:
        if d.additions:
            g.parse(data=d.additions, format="turtle")
    return g


def term_additions(ws: Any, *, seed: Sequence[str] = ()) -> str:
    """Every delta's additions as one `.ttl` (merge it into the pack, as `emit_additions`' output is); given the pack
    (`seed`), without the deltas incompatible with it, each logged as a warning."""
    return _graph([], _compatible(term_deltas(ws, seed=seed))).serialize(format="turtle")


def _check_loads(g: Graph) -> None:
    """The pack with the additions loads as a pack, or this raises (nothing is written)."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "pack.ttl"
        path.write_text(g.serialize(format="turtle"), encoding="utf-8")
        load_kg_schema(str(path))


def _names(text: str, wording: str) -> bool:
    """`text` names `wording` as whole words (case and whitespace ignored)."""
    words = wording.split()
    return bool(words) and re.search(r"(?<!\w)" + r"\s+".join(map(re.escape, words)) + r"(?!\w)", text, re.I) is not None


def _citing_spans(ws: Any, flag: TermFlag, wordings: Sequence[str]) -> list[str]:
    """The entry's quoted spans and every span naming one of `wordings` (a store-side substring prefilter, then a
    whole-word check)."""
    found = dict.fromkeys(e.span_id for e in flag.evidence if e.span_id)
    for w in dict.fromkeys(w.strip() for w in wordings if w.strip()):
        for r in ws._store.kg_read(SPAN_TYPE, where={"text": Contains(w)}, fields=["span_id", "text"]):
            if _names(r.get("text") or "", w):
                found.setdefault(r["span_id"])
    return list(found)


def _tag(ws: Any, spans: Sequence[str], term: str) -> list[str]:
    """Add `term` to each span's `terms`; the spans that exist."""
    rows = ws._store.kg_read(SPAN_TYPE, where={"span_id": list(spans)}, fields=["span_id", "terms"]) if spans else []
    for r in rows:
        terms = json.loads(r.get("terms") or "[]")
        if term not in terms:
            ws._store.kg_update(SPAN_TYPE, set={"terms": json.dumps([*terms, term])}, where={"span_id": r["span_id"]})
    return [r["span_id"] for r in rows]


async def _accepted(flag: TermFlag, decision: ReviewDecision, g: Graph, *, namespace: str, embed: Embed,
                    decide: Decide, lang: str) -> ProposedTerm:
    terms = ontology_terms(g)
    kind = decision.kind or flag.kind
    same = unique_keys(terms, lang=lang).get((family(kind), term_key(flag.label, lang=lang)))
    if same:
        raise ValueError(f"{flag.label!r} is already the term {same}: decide it as a synonym of it")
    if decision.parent and decision.parent not in {t.id for t in terms}:
        raise ValueError(f"the parent {decision.parent!r} is not a term of the pack")
    parent, ranked = decision.parent, list(flag.parent_candidates)
    if parent is None and family(kind) == "concept":
        matcher = TermMatcher(terms, embed=embed, judge=None, lang=lang)
        (near,) = matcher.candidates([Wording("t", kind, flag.label, flag.definition or "")])
        term = ConsolidatedTerm(id="t", kind=kind, label=flag.label, definition=flag.definition or "", members=[
            CandidateTerm(unit_index=0, kind=kind, label=flag.label, quote=e.quote) for e in flag.evidence])
        pool = list(dict.fromkeys([*flag.parent_candidates, *(t.id for t in near)]))
        placed = (await place_terms([term], terms, {"t": pool}, decide,
                                    directions={"t": decision.direction}))["t"]
        ranked = placed if placed is not None else ranked
        parent = ranked[0] if ranked else None
    taken = {t.id[len(namespace):] for t in terms if t.id.startswith(namespace)}
    scheme = next((t.scheme for t in terms if t.id == parent and t.scheme), None)
    return ProposedTerm(id=namespace + _local_name(flag.label, taken), kind=kind, label=flag.label,
                        alt_labels=flag.alt_labels, definition=flag.definition, parent=parent,
                        parent_candidates=ranked, in_scheme=scheme, evidence=flag.evidence)


async def update_term(ws: Any, decision: ReviewDecision, *, seed: Sequence[str], namespace: str,
                      embed: Optional[Embed] = None, decide: Optional[Decide] = None, lang: str = "en") -> TermDelta:
    """Apply `decision` to the pending queue entry whose key is `decision.id` (see the module docstring). Placement
    costs one decision-model call, and only for an accepted class or value given no parent."""
    from rag_wright.ontology.derivation import jev_decide

    rows = ws._store.kg_read(FLAG_TYPE, where={"flag_key": decision.id})
    if not rows:
        raise ValueError(f"no queue entry {decision.id!r}")
    flag = TermFlag.model_validate_json(rows[0]["flag"])
    if flag.status != "pending":
        raise ValueError(f"queue entry {decision.id!r} is already {flag.status}")
    deltas = term_deltas(ws, seed=seed)
    g = _graph(seed, _compatible(deltas))
    proposal, term = OntologyProposal(namespace=namespace), None
    if decision.action == "accept":
        new = await _accepted(flag, decision, g, namespace=namespace, decide=decide or jev_decide(), lang=lang,
                              embed=embed or (lambda texts: ws.embedder.encode_batch(texts)[0]))
        proposal.new_terms.append(new)
        term = new.id
    elif decision.action == "synonym":
        if not decision.seed_term or decision.seed_term not in {t.id for t in ontology_terms(g)}:
            raise ValueError(f"a synonym names a term of the pack: {decision.seed_term!r}")
        proposal.covered = [CoveredTerm(seed_term=decision.seed_term, label=w, evidence=flag.evidence)
                            for w in dict.fromkeys([flag.label, *flag.alt_labels])]
        term = decision.seed_term
    additions = emit_additions(proposal) if term else ""
    if additions:
        g.parse(data=additions, format="turtle")
        _check_loads(g)
    spans = _tag(ws, _citing_spans(ws, flag, [flag.label, *flag.alt_labels]), term) if term else []
    delta = TermDelta(version=max((d.version for d in deltas), default=0) + 1, flag_key=flag.key, decision=decision,
                      term=term, additions=additions, spans=spans,
                      applied_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    ws._store.kg_write([KgNode(DELTA_TYPE, "flag_key", {
        "version": delta.version, "flag_key": delta.flag_key, "term": term, "decision": decision.model_dump_json(),
        "additions": additions, "spans": json.dumps(spans), "applied_at": delta.applied_at})])
    _write(ws, [flag.model_copy(update={"status": "rejected" if decision.action == "reject" else "accepted",
                                        "decision": decision})])
    return delta


__all__ = ["term_additions", "term_deltas", "update_term"]
