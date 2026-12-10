"""OD-4 (FR-C.8, ADR-0163): the first two stages of ontology derivation, Propose and Ground.

**Propose.** One structured call per unit (client-side tag parsing, ADR-0045), all units concurrently: the classes,
properties and values the unit's text names, each with a short definition, the verbatim quote it rests on, and its
parent, domain and range BY LABEL (resolved to terms later, in Consolidate and Link). A unit whose call fails yields
nothing; the others still count.

**Ground.** The quote must occur in the unit (case and runs of whitespace ignored); the span it starts in becomes the
candidate's evidence, and a candidate whose quote is not there is dropped as `quote_not_in_unit`, never silently. No
model: a second model asked whether each verbatim quote supports its candidate (OD-4, DeepSeek V4 Pro and V4.1 Flash,
reasoning on and off) rejected 0 to 11 of about 150 candidates, inconsistently between runs, so whether a candidate is
a real domain term is decided where it is labelled and measured, by Judge (OD-7).

**Consolidate.** The grounded candidates of the whole corpus become one `ConsolidatedTerm` per concept, through the
three-step matcher (`rag_wright.ontology.matching`), so no fuzzy score merges alone: candidates of one family whose
lemma keys are equal are one term; then each term is matched against the OTHER terms (BGE-M3 finds candidates, the
judge says `same`, one `same` at `merge_at` or above merges), and merges chain (A with B and B with C is one term).

Propose's model comes from the engine's `STRUCTURED_REASONING` role unless named; `structured` (default
`build_tag_structured`) is injectable for tests; Consolidate's `embed` and `judge` are injected (BGE-M3 and
`jev_judge()` in the engine).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from collections import Counter
from typing import Any, Callable, Mapping, Optional, Sequence

from pydantic import BaseModel

from rag_wright.contracts.ingestion import Unit
from rag_wright.contracts.ontology_derivation import (CandidateTerm, ConsolidatedTerm, DroppedCandidate, Evidence,
                                                      TermKind)
from rag_wright.ontology.matching import Embed, Judge, Term, TermMatcher, Wording, family, term_key

logger = logging.getLogger(__name__)
Structured = Callable[..., Any]


class _Candidate(BaseModel):
    kind: TermKind
    label: str
    definition: str = ""
    quote: str
    parent: Optional[str] = None
    domain: Optional[str] = None
    range: Optional[str] = None


class Proposals(BaseModel):
    """Propose's tag schema: every candidate one unit names."""

    candidates: list[_Candidate]  # required: a missing block is re-asked, never read as "no terms" (OD-4: an
    #                               intermittent empty answer otherwise dropped a whole unit, about 1 run in 4)


_PROPOSE = """Read the text below and list every term of its domain it names, for an ontology of that domain:
- a class: a kind of thing (for example a kind of document, party, item or procedure);
- an object_property: a relation between two kinds of thing;
- a datatype_property: an attribute a thing has (a date, an amount, a code, a name);
- a value: one member of a closed set of values (a category, a type or a status the text picks from a known list).
For each term give its label (singular, as the domain would name it), a one-sentence definition, the verbatim quote
from the text that names it (copied exactly, at most 20 words), and, when the text shows them, its parent (the label
of the broader class or value it is a kind of), and for a property its domain and range (labels). Leave out names of
particular people, organisations, places and documents: they are facts, not terms.

Text:
{text}"""


def _structured(structured: Optional[Structured]) -> Structured:
    if structured is not None:
        return structured
    from rag_wright.models.tag_structured import build_tag_structured
    return build_tag_structured


async def propose_terms(units: Sequence[Unit], *, model: Optional[str] = None, concurrency: int = 8,
                        structured: Optional[Structured] = None) -> list[CandidateTerm]:
    """Propose: every candidate term in every unit, in unit order."""
    from rag_wright.models.profiles import ModelRole, model_for

    build, sem = _structured(structured), asyncio.Semaphore(concurrency)
    model_id = model or model_for(ModelRole.STRUCTURED_REASONING)

    async def one(unit: Unit) -> list[CandidateTerm]:
        async with sem:
            try:
                reply = await build(model_id, Proposals, label="od4-propose").ainvoke(_PROPOSE.format(text=unit.text))
            except Exception:  # a failed unit yields nothing; the run goes on (it is logged, never an answer)
                logger.warning("propose failed for unit %s", unit.index, exc_info=True)
                return []
        return [CandidateTerm(unit_index=unit.index, **c.model_dump()) for c in reply.candidates]

    return [c for found in await asyncio.gather(*(one(u) for u in units)) for c in found]


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _evidence(candidate: CandidateTerm, unit: Unit) -> Optional[Evidence]:
    """The span the quote starts in, when the quote occurs in the unit (case and whitespace ignored)."""
    quote = _squash(candidate.quote)
    if not quote:
        return None
    # Map each character of the squashed unit text back to its offset in the raw text.
    raw, squashed, offsets = unit.text, [], []
    for i, ch in enumerate(raw):
        if ch.isspace():
            if squashed and squashed[-1] != " ":
                squashed.append(" ")
                offsets.append(i)
            continue
        squashed.append(ch.lower())
        offsets.append(i)
    hit = "".join(squashed).find(quote)
    if hit < 0:
        return None
    start, at = offsets[hit], 0
    for span in unit.spans:
        if at <= start < at + len(span.text):
            return Evidence(unit_id=str(unit.index), span_id=span.span_id, quote=candidate.quote)
        at += len(span.text)
    return Evidence(unit_id=str(unit.index), span_id=unit.anchor.span_id, quote=candidate.quote)


def ground_terms(candidates: Sequence[CandidateTerm], units: Sequence[Unit]
                 ) -> tuple[list[CandidateTerm], list[DroppedCandidate]]:
    """Ground: the candidates whose quote is in their unit, each with the span it starts in as evidence, and the
    ones dropped (`quote_not_in_unit`)."""
    by_unit = {u.index: u for u in units}
    kept: list[CandidateTerm] = []
    dropped: list[DroppedCandidate] = []
    for c in candidates:
        evidence = _evidence(c, by_unit[c.unit_index])
        if evidence is None:
            dropped.append(DroppedCandidate(candidate=c, reason="quote_not_in_unit"))
        else:
            kept.append(c.model_copy(update={"evidence": evidence}))
    return kept, dropped


def _most_common(values: Sequence[str]) -> str:
    """The most frequent value; on a tie, the one seen first."""
    counts = Counter(values)
    return max(dict.fromkeys(values), key=lambda v: counts[v]) if values else ""


def _votes(values: Sequence[Optional[str]]) -> dict[str, int]:
    return dict(Counter(v for v in values if v).most_common())


def _term(members: Sequence[CandidateTerm], document_of: Mapping[int, str]) -> ConsolidatedTerm:
    labels = [m.label for m in members]
    label = _most_common(labels)
    keys = sorted({f"{family(m.kind)}:{term_key(m.label)}" for m in members})
    return ConsolidatedTerm(
        id="t" + hashlib.sha256("|".join(keys).encode()).hexdigest()[:12],
        kind=_most_common([m.kind for m in members]), label=label,
        alt_labels=[v for v in dict.fromkeys(sorted(labels, key=lambda v: -labels.count(v))) if v != label],
        definition=_most_common([m.definition for m in members if m.definition]), members=list(members),
        support_documents=len({document_of[m.unit_index] for m in members}),
        support_units=len({m.unit_index for m in members}),
        parent=_votes([m.parent for m in members]), domain=_votes([m.domain for m in members]),
        range=_votes([m.range for m in members]))


async def consolidate_terms(candidates: Sequence[CandidateTerm], *, document_of: Mapping[int, str], embed: Embed,
                            judge: Judge, k: int = 5, merge_at: float = 0.8, lang: str = "en",
                            concurrency: int = 8) -> list[ConsolidatedTerm]:
    """Consolidate: one term per concept, most supported first (documents, then units, then label)."""
    groups: dict[tuple[str, str], list[CandidateTerm]] = {}
    for c in candidates:
        groups.setdefault((family(c.kind), term_key(c.label, lang=lang)), []).append(c)
    keyed = {f"g{i}": members for i, (_, members) in enumerate(sorted(groups.items()))}
    parent = {gid: gid for gid in keyed}

    def root(gid: str) -> str:
        while parent[gid] != gid:
            parent[gid] = parent[parent[gid]]
            gid = parent[gid]
        return gid

    if len(keyed) > 1:
        heads = {gid: _term(members, document_of) for gid, members in keyed.items()}
        matcher = TermMatcher([Term(gid, t.kind, t.label, t.definition) for gid, t in heads.items()], embed=embed,
                              judge=judge, k=k, merge_at=merge_at, lang=lang, concurrency=concurrency)
        wordings = [Wording(gid, t.kind, t.label, t.definition) for gid, t in heads.items()]
        for match in await matcher.match(wordings, exclude_self=True):
            if match.term is not None:
                parent[root(match.wording)] = root(match.term)
    clusters: dict[str, list[CandidateTerm]] = {}
    for gid, members in keyed.items():
        clusters.setdefault(root(gid), []).extend(members)
    terms = [_term(members, document_of) for members in clusters.values()]
    return sorted(terms, key=lambda t: (-t.support_documents, -t.support_units, t.label))


__all__ = ["Proposals", "consolidate_terms", "ground_terms", "propose_terms"]
