"""OD-4 (FR-C.8, ADR-0163): the first two stages of ontology derivation, Propose and Ground.

**Propose.** One structured call per unit (client-side tag parsing, ADR-0045), all units concurrently: the classes,
properties and values the unit's text names, each with a short definition, the verbatim quote it rests on, and its
parent, domain and range BY LABEL (resolved to terms later, in Consolidate and Link). A unit whose call fails yields
nothing; the others still count. Given a seed (OD-7b), each unit's prompt also carries a term sheet: the seed classes,
values and properties nearest to it, with parents, domain and range and some siblings, so the proposer reuses the
seed's labels and names new terms the way the seed does (OntoCast, OntoExtend and EDC show the generator the existing
ontology; OD-6's misses were mostly the seed's naming conventions).

**Ground.** The quote must occur in the unit (case and runs of whitespace ignored); the span it starts in becomes the
candidate's evidence, and a candidate whose quote is not there is dropped as `quote_not_in_unit`, never silently. No
model: a second model asked whether each verbatim quote supports its candidate (OD-4, DeepSeek V4 Pro and V4.1 Flash,
reasoning on and off) rejected 0 to 11 of about 150 candidates, inconsistently between runs, so whether a candidate is
a real domain term is decided where it is labelled and measured, by Judge (OD-7).

**Consolidate.** The grounded candidates of the whole corpus become one `ConsolidatedTerm` per concept, through the
three-step matcher (`rag_wright.ontology.matching`), so no fuzzy score merges alone: candidates of one family whose
lemma keys are equal are one term; then each term is matched against the OTHER terms (BGE-M3 finds candidates, the
judge says `same`, one `same` at `merge_at` or above merges), and merges chain (A with B and B with C is one term).

**Judge.** A decision model, once per consolidated term (before Link, since a term's kind decides what it is matched
against): is it a term of the corpus's domain (no: `rejected`, kept for review, never dropped), and which kind is it
(class, value, object property, datatype property; the term is retyped when the model is sure, at `sure` or above:
OD-6 found "Certification" proposed as a class where the seed has the property `has Certification`). A failed
decision keeps the term as proposed.

**Link.** Each consolidated term against a read-only seed, through the same matcher: one the matcher merges with a
seed term is `covered` (a proposed synonym); one the judge called `same` below the cut, or `same` twice, is
`uncertain` (review); every other one is NEW, minted under the run's own namespace (the seed is never written),
its parent from a seed term first (its label vote, by key, then the candidate the judge called `broader`) and only then
from another new term, its domain and range from its votes (seed and new classes both, OD-9), and its value set (`in_scheme`) from the
seed value set its parent belongs to, through new parents too (OD-6: a vote naming a generic new wrapper, "associated
works", had hidden the seed parent the judge found). The matcher sees each seed term with its parent named in its
definition. With a decision model (`place`, OD-7d), a new class or value's seed parent is instead CHOSEN: among its
nearest seed concepts, the ones the judge called broader and the ones its votes name (and each one's parent), each
shown with its parent chain and children, the model picks the most specific one the term is a kind of, or `none`
(then a new-term parent from the votes). OD-7c had found parents 2 of 7 exact, mostly one level off.

Propose's model comes from the engine's `STRUCTURED_REASONING` role unless named; `structured` (default
`build_tag_structured`) is injectable for tests; Consolidate's `embed` and `judge` are injected (BGE-M3 and
`jev_judge()` in the engine).

**Emit** (OD-8). `schema_proposals`: each new class is a store vertex (its name from its label, a `<name>_id` key with
a unique index, a STRING property per new datatype property whose domain it is, an edge per new object property whose
domain it is); a value is stored as a property value, not a vertex, and a property on a seed class waits for the
product's own decision on that class's vertex. Types are STRING until a reviewer says otherwise. `emit_additions`: the
additions `.ttl` under the run's namespace (OWL classes and properties, SKOS values, labels, definitions and each
term's evidence), the covered wordings as `skos:altLabel` on their seed terms, and the schema proposals as `eng:`
declarations, so the file loads as a pack (`load_kg_schema`). Uncertain, rejected and conflicting terms are review
items, not additions. No SHACL shapes: no step derives a constraint yet.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from dataclasses import replace
from collections import Counter
from typing import Any, Awaitable, Callable, Mapping, Optional, Sequence

import numpy as np
from pydantic import BaseModel
from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SKOS, XSD

from rag_wright.contracts.ingestion import Unit
from rag_wright.contracts.ontology_derivation import (CandidateTerm, ConsolidatedTerm, CoveredTerm,
                                                      DroppedCandidate, Evidence, OntologyProposal, ProposedTerm,
                                                      SchemaProperty, SchemaProposal, TermKind)
from rag_wright.ontology.matching import (Embed, Judge, Match, Term, TermMatcher, Wording, family, term_key,
                                          unique_keys)

logger = logging.getLogger(__name__)
_ENG = "https://ragwright.local/ontology/engine#"  # the engine's pack vocabulary (`pack_schema`)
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
- a value: a category from a classification or closed list the domain uses (a type, a status, a kind of product,
  work or service a thing is filed under);
- an object_property: a relation the text states between two kinds of thing (who issues what, what belongs to what);
- a datatype_property: an attribute the text gives a thing (a date, a duration, an amount, a count, a code, a name).
Properties are as important as classes: for every fact the text states about a thing ("an order's delivery date is",
"the item is supplied by", "the period lasts four years"), list the property it is a value of, with its domain (the
kind of thing that has it) and, for a relation, its range.
For each term give its label (singular, as the domain would name it), a one-sentence definition, the verbatim quote
from the text that names it (copied exactly, at most 20 words), and, when the text shows them, its parent (the label
of the broader class or value it is a kind of), and for a property its domain and range (labels). Leave out names of
particular people, organisations, places and documents: they are facts, not terms.
{sheet}
Text:
{text}"""

_SHEET = """
The domain's ontology already has these terms (the ones nearest to this text, with some of their siblings):
{lines}
List every term the text names, whether or not it is above. When the text names one of them, in any words, give
that term with its label exactly as above, but only when it means exactly what the text says, never a broader one.
Name a new term the way its siblings above are named. Propose as a property what the ontology above records as a
property.
"""


def _structured(structured: Optional[Structured]) -> Structured:
    if structured is not None:
        return structured
    from rag_wright.models.tag_structured import build_tag_structured
    return build_tag_structured


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


def _line(term: Term, by_id: Mapping[str, Term]) -> str:
    """One term of the sheet: label (kind), its parent chain (two levels) or its domain and range, and its
    definition unless it adds no word to the labels already shown."""
    def labels(ids: Sequence[str]) -> str:
        return ", ".join(by_id[i].label for i in ids if i in by_id)

    if family(term.kind) == "property":
        value = "a value" if term.kind == "datatype_property" else "anything"
        shape = f": {labels(term.domain) or 'anything'} -> {labels(term.range) or value}"
    else:
        chain, at = [], term
        while at.parents and at.parents[0] in by_id and len(chain) < 2:
            at = by_id[at.parents[0]]
            chain.append(at.label)
        shape = f", a kind of {' < '.join(chain)}" if chain else ""
    line = f"- {term.label} ({term.kind}){shape}"
    return line + (f". {term.definition[:160]}" if _words(term.definition) - _words(line) else "")


def seed_sheets(units: Sequence[Unit], seed: Sequence[Term], embed: Embed, *, k: int, siblings: int) -> list[str]:
    """Per unit, the term sheet Propose reads: the `k` seed classes, the `k` values and the `k` properties nearest to
    it, chosen apart so one kind never crowds out another (a term's score is its best cosine over the unit's spans,
    so a document's subject does not crowd out the rest), and for each class or value up to `siblings` other
    children of its first parent, nearest first, so the seed's naming shows by example."""
    def rows(texts: list[str]) -> np.ndarray:
        m = np.array(embed(texts), dtype=float)
        return m / np.linalg.norm(m, axis=1, keepdims=True)

    by_id = {t.id: t for t in seed}
    children: dict[str, list[int]] = {}
    for i, t in enumerate(seed):
        if t.parents:
            children.setdefault(t.parents[0], []).append(i)
    group = [t.kind if family(t.kind) == "concept" else "property" for t in seed]
    groups = [np.array([i for i, g in enumerate(group) if g == name], dtype=int) for name in ("class", "value",
                                                                                              "property")]
    terms = rows([f"{t.label}: {t.definition}" for t in seed])
    spans = [[s.text for s in u.spans if s.text.strip()] or [u.text] for u in units]
    vectors = rows([text for texts in spans for text in texts])
    sheets, at = [], 0
    for texts in spans:
        score = (vectors[at:at + len(texts)] @ terms.T).max(axis=0)
        at += len(texts)
        shown: dict[int, None] = {}
        for members in groups:
            for i in members[np.argsort(-score[members])][:k]:
                shown[int(i)] = None
                kin = [j for j in children.get(seed[i].parents[0], []) if j != i] if seed[i].parents else []
                for j in sorted(kin, key=lambda j: -score[j])[:siblings]:
                    shown[j] = None
        sheets.append(_SHEET.format(lines="\n".join(_line(seed[i], by_id) for i in shown)))
    return sheets


async def propose_terms(units: Sequence[Unit], *, model: Optional[str] = None, concurrency: int = 8,
                        structured: Optional[Structured] = None, seed: Sequence[Term] = (),
                        embed: Optional[Embed] = None, k: int = 10, siblings: int = 3,
                        prompt: Optional[str] = None) -> list[CandidateTerm]:
    """Propose: every candidate term in every unit, in unit order. With a `seed` (and its `embed`), each unit's
    prompt carries its term sheet (`seed_sheets`, OD-7b), so the proposer reuses seed labels and follows the seed's
    naming; the sheet is built from `seed` alone, so a term held out of it never reaches a prompt. `prompt` replaces
    the instruction (a template with `{text}` and `{sheet}`)."""
    from rag_wright.models.profiles import ModelRole, model_for

    build, sem = _structured(structured), asyncio.Semaphore(concurrency)
    model_id = model or model_for(ModelRole.STRUCTURED_REASONING)
    sheets = seed_sheets(units, seed, embed, k=k, siblings=siblings) if seed and embed else [""] * len(units)

    async def one(unit: Unit, sheet: str) -> list[CandidateTerm]:
        async with sem:
            try:
                reply = await build(model_id, Proposals, label="od4-propose").ainvoke(
                    (prompt or _PROPOSE).format(text=unit.text, sheet=sheet))
            except Exception:  # a failed unit yields nothing; the run goes on (it is logged, never an answer)
                logger.warning("propose failed for unit %s", unit.index, exc_info=True)
                return []
        return [CandidateTerm(unit_index=unit.index, **c.model_dump()) for c in reply.candidates]

    return [c for found in await asyncio.gather(*(one(u, s) for u, s in zip(units, sheets))) for c in found]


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


def _term(members: Sequence[CandidateTerm], document_of: Mapping[int, str],
          declared: Sequence[CandidateTerm] = ()) -> ConsolidatedTerm:
    """The members as one term: its label, kind and definition the most frequent among the declared members where any
    is declared (OD-19d: a schema's form is not outvoted by the text's wordings), else among all."""
    labels = [m.label for m in members]
    form = [m for m in members if m in declared] or members
    label = _most_common([m.label for m in form])
    keys = sorted({f"{family(m.kind)}:{term_key(m.label)}" for m in members})
    return ConsolidatedTerm(
        id="t" + hashlib.sha256("|".join(keys).encode()).hexdigest()[:12],
        kind=_most_common([m.kind for m in form]), label=label,
        alt_labels=[v for v in dict.fromkeys(sorted(labels, key=lambda v: -labels.count(v))) if v != label],
        definition=_most_common([m.definition for m in form if m.definition]
                                or [m.definition for m in members if m.definition]), members=list(members),
        support_documents=len({document_of[m.unit_index] for m in members}),
        support_units=len({m.unit_index for m in members}),
        parent=_votes([m.parent for m in members]), domain=_votes([m.domain for m in members]),
        range=_votes([m.range for m in members]))


async def consolidate_terms(candidates: Sequence[CandidateTerm], *, document_of: Mapping[int, str], embed: Embed,
                            judge: Judge, k: int = 5, merge_at: float = 0.8, lang: str = "en",
                            concurrency: int = 8, declared: Sequence[CandidateTerm] = ()) -> list[ConsolidatedTerm]:
    """Consolidate: one term per concept, most supported first (documents, then units, then label). A term with a
    member in `declared` (a schema's or a bundle's) takes that member's label, kind and definition."""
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
        heads = {gid: _term(members, document_of, declared) for gid, members in keyed.items()}
        matcher = TermMatcher([Term(gid, t.kind, t.label, t.definition) for gid, t in heads.items()], embed=embed,
                              judge=judge, k=k, merge_at=merge_at, lang=lang, concurrency=concurrency)
        wordings = [Wording(gid, t.kind, t.label, t.definition) for gid, t in heads.items()]
        for match in await matcher.match(wordings, exclude_self=True):
            if match.term is not None:
                parent[root(match.wording)] = root(match.term)
    clusters: dict[str, list[CandidateTerm]] = {}
    for gid, members in keyed.items():
        clusters.setdefault(root(gid), []).extend(members)
    terms = [_term(members, document_of, declared) for members in clusters.values()]
    return sorted(terms, key=lambda t: (-t.support_documents, -t.support_units, t.label))


def _local_name(label: str, taken: set[str]) -> str:
    """A label as an IRI local name (its words joined, each capitalised), made unique among `taken`."""
    name = "".join(w[:1].upper() + w[1:] for w in re.findall(r"[A-Za-z0-9]+", label)) or "Term"
    unique, n = name, 1
    while unique in taken:
        n += 1
        unique = f"{name}_{n}"
    taken.add(unique)
    return unique


def _evidence_of(term: ConsolidatedTerm, limit: int = 5) -> list[Evidence]:
    return [m.evidence for m in term.members if m.evidence is not None][:limit]


Decide = Callable[[dict, dict], Awaitable[dict]]
"""A decision model's call: `(state, questions) -> answers`, in the Decisions API's shape."""

_KINDS = {"class": "A kind of thing: things of this kind can be counted and described (a document, a party, an item, "
                   "a procedure).",
          "value": "A category from a classification or closed list the domain uses (a type, a status, a kind of "
                   "work, product or service something is filed under).",
          "object_property": "A relation from one kind of thing to another (who issues what, what holds what, what a "
                             "thing has, such as a certification it holds).",
          "datatype_property": "An attribute whose value is a literal: a date, a duration, an amount, a count, a "
                               "code, a name or a text."}


def jev_decide(*, model: Optional[str] = None) -> Decide:
    """`Decide` through the `jev_decision` capability."""
    async def decide(state: dict, questions: dict) -> dict:
        from rag_wright.api import ainvoke_model

        inputs = {"state": state, "questions": questions, **({"model": model} if model else {})}
        return (await ainvoke_model("jev_decision", inputs, resources=None))["answers"]
    return decide


_TERMHOOD = {  # OD-7e: probed on the reviewed 50-term sample; questions that did not separate the actions were dropped
    "generic": ("Is the `term` a generic word that any field uses (such as work, response, use, measure, item), "
                "saying nothing specific about the domain the text is about?"),
    "fragment": ("Is the `term` a piece of a sentence (a verb, an adjective with its noun, a phrase) rather than the "
                 "name of a concept?"),
    "value_of": ("Is the `term` a value that describes something (a size, a stage, a style, a status, a count), better "
                 "recorded as the value of an attribute of a broader term than as a term of its own?")}
_BARS = {"generic": 0.6, "fragment": 0.5, "value_of": 0.75}


def termhood_flags(label: str, seed_labels: set[str]) -> list[str]:
    """What a term's label shows without a model (OD-7e, after OntoCast): a digit, four or more words, or an existing
    term's label with one word more. They are shown to the decision model, never a verdict."""
    words = label.lower().split()
    flags = ["its label has a digit"] if re.search(r"\d", label) else []
    if len(words) >= 4:
        flags.append("its label has four or more words")
    flags += [f"its label is the existing term '{s}' with a word more" for s in dict.fromkeys(
        " ".join(words[:k] + words[k + 1:]) for k in range(len(words)) if len(words) > 1) if s in seed_labels]
    return flags


async def termhood(terms: Sequence[ConsolidatedTerm], *, decide: Optional[Decide] = None, seed: Sequence[Term] = (),
                   sure: float = 0.5, concurrency: int = 8) -> list[tuple[str, ConsolidatedTerm]]:
    """One termhood test per term (OD-7e): literal questions to a decision model, shown the label's flags, combined in
    code into one action -- `reject` (a generic word or a fragment), `demote` (a value describing something: kept as
    a value), or `keep` -- with the term as it then stands (retyped when the model is sure of another kind).
    Generalising to a broader term is left to review: no question separated it on the sample."""
    decide, sem = decide or jev_decide(), asyncio.Semaphore(concurrency)
    seed_labels = {t.label.lower() for t in seed}
    questions = {**{q: {"type": "noul", "instructions": text} for q, text in _TERMHOOD.items()},
                 "kind": {"type": "choice", "instructions": "Which kind of ontology term is the `term`?",
                          "criteria": _KINDS}}

    async def one(t: ConsolidatedTerm) -> tuple[str, ConsolidatedTerm]:
        quotes = list(dict.fromkeys(m.quote for m in t.members))[:3]
        state = {"term": {"label": t.label, "definition": t.definition, "quotes": quotes,
                          "proposed_kind": t.kind.replace("_", " "), "flags": termhood_flags(t.label, seed_labels)}}
        async with sem:
            try:
                a = await decide(state, questions)
            except Exception:  # a failed decision keeps the term as proposed (it is logged, never a verdict)
                logger.warning("judge failed for term %s", t.label, exc_info=True)
                return "keep", t
        yes = {q: float(a[q]["noul"]) >= bar for q, bar in _BARS.items()}
        kind = a["kind"].get("choice")
        if kind in _KINDS and float((a["kind"].get("probabilities") or {}).get(kind, 0.0)) >= sure:
            t = t.model_copy(update={"kind": kind})
        if yes["value_of"]:  # first: a value reads as a fragment too (OD-7e: "125mm OD", "Modular")
            return "demote", t.model_copy(update={"kind": "value"})
        if yes["generic"] or yes["fragment"]:
            return "reject", t
        return "keep", t

    return list(await asyncio.gather(*(one(t) for t in terms)))


async def judge_terms(terms: Sequence[ConsolidatedTerm], *, decide: Optional[Decide] = None, seed: Sequence[Term] = (),
                      sure: float = 0.5, concurrency: int = 8) -> tuple[list[ConsolidatedTerm], list[ConsolidatedTerm]]:
    """Judge: the terms kept (as `termhood` leaves them: retyped or demoted) and the ones rejected."""
    judged = await termhood(terms, decide=decide, seed=seed, sure=sure, concurrency=concurrency)
    return [t for a, t in judged if a != "reject"], [t for a, t in judged if a == "reject"]


_PLACE = ("Which candidate is the MOST SPECIFIC kind of thing that the `term` is itself a kind of? Whenever the term "
          "is a kind of a narrower candidate, choose it over a broader one. Answer `none` when the term is a kind of "
          "none of them. A candidate that is a peer of the term (another kind of the same broader thing, so the "
          "term is not a kind of it) is not its parent: choose the broader candidate it is a kind of instead.")
_NONE = "The term is not a kind of any candidate."


_FUNCTION_WORDS = {"for", "of", "and", "or", "the", "a", "an", "in", "on", "to", "with"}


def _label_words(label: str) -> frozenset[str]:
    """A label's content words, each lemmatised (`term_key`): what two labels are compared by."""
    return frozenset(term_key(w) for w in re.findall(r"\w+", label.lower()) if w not in _FUNCTION_WORDS)


def _narrower(label: str, than: str) -> bool:
    """`label` names a narrower kind of `than`: it has every content word of `than` and more ("Clinic construction
    work" of "Construction work"), so it is never `than`'s parent (OD-15: one was chosen at 0.47 against none at
    0.41). A label joining kinds ("Roof repair and maintenance work", a list with commas) names their union, a
    broader kind, so it is never narrower (the placement benchmark: five such parents were right)."""
    if re.search(r",|\b(and|or)\b", label.lower()):
        return False
    words, base = _label_words(label), _label_words(than)
    return bool(base) and base < words


def _with_parent(term: Term, by_id: Mapping[str, Term]) -> Term:
    """The seed term as the matcher shows it: its parent named in its definition (OD-7d: matching sees structure)."""
    parent = by_id.get(term.parents[0]) if term.parents else None
    if parent is None or parent.label.lower() in term.definition.lower():
        return term
    return replace(term, definition=f"A kind of {parent.label}. {term.definition}".strip())


async def place_terms(terms: Sequence[ConsolidatedTerm], seed: Sequence[Term], candidates: Mapping[str, list[str]],
                      decide: Decide, *, concurrency: int = 8,
                      directions: Optional[Mapping[str, str]] = None) -> dict[str, Optional[list[str]]]:
    """Each term's seed parents ranked by a decision model (most likely first), from `candidates` (seed ids per
    term id) and each candidate's own parent, every one shown with its parent chain and children: `[]` when it
    answered `none`, None when the call failed (the caller falls back). A reviewer's direction for a term (OD-14,
    `directions` by term id) is shown with it."""
    by_id, sem = {t.id: t for t in seed}, asyncio.Semaphore(concurrency)
    children: dict[str, list[str]] = {}
    for t in seed:
        for p in t.parents[:1]:
            children.setdefault(p, []).append(t.label)

    def option(ref: str) -> str:
        kinds = children.get(ref, [])[:5]
        return _line(by_id[ref], by_id)[2:] + (f"; its kinds include {', '.join(kinds)}" if kinds else "")

    async def one(t: ConsolidatedTerm) -> Optional[list[str]]:
        refs = list(dict.fromkeys(r for c in candidates.get(t.id, []) if c in by_id
                                  for r in (c, *by_id[c].parents[:1])
                                  if r in by_id and not _narrower(by_id[r].label, t.label)))[:12]
        if not refs:
            return []
        quotes = list(dict.fromkeys(m.quote for m in t.members))[:3]
        slot = {r: f"c{i}" for i, r in enumerate(refs)}
        options = {f"c{i}": option(r) + "".join(f"; a narrower kind of candidate {slot[p]}"
                                                for p in by_id[r].parents[:1] if p in slot)
                   for i, r in enumerate(refs)}
        question = {"parent": {"type": "choice", "instructions": _PLACE, "criteria": {**options, "none": _NONE}}}
        async with sem:
            try:
                term = {"label": t.label, "definition": t.definition, "quotes": quotes}
                if (directions or {}).get(t.id):
                    term["reviewer_direction"] = directions[t.id]
                answer = (await decide({"term": term}, question))["parent"]
            except Exception:  # a failed placement falls back to the votes (it is logged, never a verdict)
                logger.warning("placement failed for term %s", t.label, exc_info=True)
                return None
        chosen = answer.get("choice")
        if chosen not in options:
            return []
        p = answer.get("probabilities") or {}
        rest = sorted((o for o in options if o != chosen), key=lambda o: -p.get(o, 0.0))
        return [refs[int(o[1:])] for o in (chosen, *rest)]

    return dict(zip((t.id for t in terms), await asyncio.gather(*(one(t) for t in terms))))


async def link_terms(terms: Sequence[ConsolidatedTerm], seed: Sequence[Term], *, namespace: str, embed: Embed,
                     judge: Judge, k: int = 5, merge_at: float = 0.8, lang: str = "en",
                     rejected: Sequence[ConsolidatedTerm] = (), place: Optional[Decide] = None) -> OntologyProposal:
    """Link: the proposal these terms make against `seed` (covered, uncertain and new terms). Conflicts (the corpus
    using a seed term against its definition) need a judgement of meaning and are left to Judge and review: a shared
    key is not one (OD-6: the class "Contractor" and the property "specifies Contractor" share a key, as a class and
    its property normally do). With `place` (a decision model), each new class or value's seed parent is chosen by
    `place_terms` (OD-7d), and its ranked candidates are kept."""
    proposal = OntologyProposal(namespace=namespace, rejected=[
        ProposedTerm(id=t.id, kind=t.kind, label=t.label, alt_labels=t.alt_labels, definition=t.definition or None,
                     evidence=_evidence_of(t)) for t in rejected])
    to_match = list(terms)
    matches: dict[str, Match] = {}
    seed_by_id = {t.id: t for t in seed}
    matcher = TermMatcher([_with_parent(t, seed_by_id) for t in seed], embed=embed, judge=judge, k=k,
                          merge_at=merge_at, lang=lang) if seed else None
    if to_match and matcher:
        found = await matcher.match([Wording(t.id, t.kind, t.label, t.definition) for t in to_match])
        matches = {m.wording: m for m in found}
    new: list[ConsolidatedTerm] = []
    for t in to_match:
        m = matches.get(t.id)
        if m is not None and m.term is not None:
            proposal.covered.append(CoveredTerm(seed_term=m.term, label=t.label, evidence=_evidence_of(t),
                                                  step=m.step))
        elif m is not None and any(rel == "same" for rel, _ in m.relations.values()):
            proposal.uncertain.append(ProposedTerm(id=t.id, kind=t.kind, label=t.label, alt_labels=t.alt_labels,
                                                   definition=t.definition or None, evidence=_evidence_of(t)))
        else:
            new.append(t)
    taken: set[str] = set()
    ids = {t.id: namespace + _local_name(t.label, taken) for t in new}
    seed_keys = unique_keys(seed, lang=lang)
    new_keys: dict[tuple[str, str], str] = {}
    for t in new:
        new_keys.setdefault((family(t.kind), term_key(t.label, lang=lang)), ids[t.id])

    def resolve(votes: dict[str, int], fam: str, keys: dict[tuple[str, str], str]) -> list[str]:
        out = []
        for label in votes:  # most voted first
            ref = keys.get((fam, term_key(label, lang=lang)))
            if ref and ref not in out:
                out.append(ref)
        return out

    def broader(t: ConsolidatedTerm) -> list[str]:
        return [tid for tid, (rel, _) in matches[t.id].relations.items() if rel == "broader"] if t.id in matches \
            else []

    placed: dict[str, Optional[list[str]]] = {}
    concepts = [t for t in new if family(t.kind) == "concept"]
    if place and matcher and concepts:
        near = matcher.candidates([Wording(t.id, t.kind, t.label, t.definition) for t in concepts])
        pool = {t.id: [c.id for c in cs] + broader(t) + resolve(t.parent, "concept", seed_keys)
                for t, cs in zip(concepts, near)}
        placed = await place_terms(concepts, seed, pool, place)

    def parent_of(t: ConsolidatedTerm) -> Optional[str]:
        """The placed seed parent; on `none`, another new term; unplaced, a seed parent first (a vote, then the
        candidate the judge called broader), then another new term."""
        ranked = placed.get(t.id)
        if ranked is None:
            ranked = resolve(t.parent, "concept", seed_keys) + broader(t)[:1]
        ranked = ranked[:1] + resolve(t.parent, "concept", new_keys)
        return ranked[0] if ranked else None

    parents = {t.id: parent_of(t) for t in new}
    by_new_id = {ids[t.id]: t.id for t in new}

    def scheme_of(ref: Optional[str], seen: frozenset = frozenset()) -> Optional[str]:
        """The value set a term joins through its parent: a seed parent's scheme, or its new parent's, transitively."""
        if ref is None or ref in seen:
            return None
        if ref in seed_by_id:
            return seed_by_id[ref].scheme or None
        own = by_new_id.get(ref)
        return scheme_of(parents.get(own), seen | {ref}) if own else None

    for t in new:
        proposal.new_terms.append(ProposedTerm(
            id=ids[t.id], kind=t.kind, label=t.label, alt_labels=t.alt_labels, definition=t.definition or None,
            parent=parents[t.id], parent_candidates=placed.get(t.id) or [], in_scheme=scheme_of(parents[t.id]),
            domain=resolve(t.domain, "concept", seed_keys) + resolve(t.domain, "concept", new_keys),
            range=_datatype(t.range) if t.kind == "datatype_property"
            else resolve(t.range, "concept", seed_keys) + resolve(t.range, "concept", new_keys),
            evidence=_evidence_of(t)))
    return proposal


_XSD = str(XSD)
# The store type an attribute's XSD datatype maps to (OD-9b); any other datatype is stored as STRING.
_STORE_TYPE = {_XSD + x: t for x, t in {
    "short": "SHORT", "int": "INTEGER", "integer": "LONG", "long": "LONG", "decimal": "DECIMAL", "float": "FLOAT",
    "double": "DOUBLE", "boolean": "BOOLEAN", "date": "DATE", "dateTime": "DATETIME", "base64Binary": "BINARY",
    "string": "STRING"}.items()}


def _datatype(votes: dict[str, int]) -> list[str]:
    """An attribute's range: its XSD datatype where every declaration agrees on one; open (STRING in the store) where
    they disagree, as `active` declared boolean in one table and integer in another."""
    declared = [r for r in votes if r.startswith(_XSD)]
    return declared if len(declared) == 1 else []


def _store_name(label: str, sep: str = "_") -> str:
    """A label as a store identifier: its words lower-cased and joined by `sep`, never starting with a digit."""
    name = sep.join(w.lower() for w in re.findall(r"[A-Za-z0-9]+", label)) or "term"
    return name if not name[0].isdigit() else "_" + name


def schema_proposals(proposal: OntologyProposal) -> list[SchemaProposal]:
    """The store entries the proposal's new classes need (OD-8): a vertex each, its key, properties and edges."""
    taken: set[str] = set()
    out = []
    for c in (t for t in proposal.new_terms if t.kind == "class"):
        vertex = _local_name(c.label, taken)
        vertex = vertex if not vertex[0].isdigit() else "_" + vertex
        key = _store_name(c.label) + "_id"
        props = {key: "STRING"}
        for t in proposal.new_terms:
            if t.kind == "datatype_property" and c.id in t.domain:
                props.setdefault(_store_name(t.label), next(
                    (_STORE_TYPE[r] for r in t.range if r in _STORE_TYPE), "STRING"))
        edges = list(dict.fromkeys(_store_name(t.label).upper() for t in proposal.new_terms
                                   if t.kind == "object_property" and c.id in t.domain))
        out.append(SchemaProposal(
            term=c.id, vertex_name=vertex, properties=[SchemaProperty(name=n, type=v) for n, v in props.items()],
            unique_index=key, edges=edges,
            reason=f"the new class {c.label!r} is a kind of thing records are kept for; {key} identifies one; "
                   f"{len(props) - 1} attribute(s) and {len(edges)} relation(s) the corpus gives it; an attribute "
                   f"has its declared datatype's type, STRING where none is declared, until reviewed"))
    return out


_KIND_TYPE = {"class": OWL.Class, "object_property": OWL.ObjectProperty, "datatype_property": OWL.DatatypeProperty,
              "value": SKOS.Concept}
_PARENT = {"class": RDFS.subClassOf, "object_property": RDFS.subPropertyOf, "datatype_property": RDFS.subPropertyOf,
           "value": SKOS.broader}


def emit_additions(proposal: OntologyProposal) -> str:
    """The additions `.ttl` (OD-8): new terms, covered wordings and the schema proposals as `eng:` declarations."""
    g = Graph()
    eng = Namespace(_ENG)
    g.bind("eng", eng)
    g.bind("skos", SKOS)
    g.bind("owl", OWL)
    g.bind("new", Namespace(proposal.namespace))
    g.add((URIRef(proposal.namespace), RDF.type, OWL.Ontology))
    for t in proposal.new_terms:
        node = URIRef(t.id)
        g.add((node, RDF.type, _KIND_TYPE[t.kind]))
        g.add((node, SKOS.prefLabel if t.kind == "value" else RDFS.label, Literal(t.label, lang="en")))
        for alt in t.alt_labels:
            g.add((node, SKOS.altLabel, Literal(alt, lang="en")))
        if t.definition:
            g.add((node, SKOS.definition, Literal(t.definition, lang="en")))
        if t.parent:
            g.add((node, _PARENT[t.kind], URIRef(t.parent)))
        if t.in_scheme:
            g.add((node, SKOS.inScheme, URIRef(t.in_scheme)))
        for ref in t.domain:
            g.add((node, RDFS.domain, URIRef(ref)))
        for ref in t.range:
            g.add((node, RDFS.range, URIRef(ref)))
        g.add((node, eng.confidence, Literal(t.confidence)))
        for e in t.evidence:
            ev = BNode()
            g.add((node, eng.evidence, ev))
            g.add((ev, eng.unit, Literal(e.unit_id)))
            g.add((ev, eng.quote, Literal(e.quote)))
            if e.span_id:
                g.add((ev, eng.span, Literal(e.span_id)))
    for c in proposal.covered:
        g.add((URIRef(c.seed_term), SKOS.altLabel, Literal(c.label, lang="en")))
    for s in proposal.schema_proposals or schema_proposals(proposal):  # the reviewed schema, if any
        decl = URIRef(f"{proposal.namespace}{s.vertex_name}Vertex")
        g.add((decl, RDF.type, eng.KgVertexType))
        g.add((decl, eng.vertexName, Literal(s.vertex_name)))
        g.add((decl, eng.declares, URIRef(s.term)))
        g.add((decl, RDFS.comment, Literal(s.reason)))
        for p in s.properties:
            g.add((decl, eng.kgProperty, Literal(f"{p.name}:{p.type}")))
        if s.unique_index:
            g.add((decl, eng.uniqueIndexOn, Literal(s.unique_index)))
        for e in s.edges:
            edge = URIRef(f"{proposal.namespace}{e}Edge")
            g.add((edge, RDF.type, eng.KgStructuralEdge))
            g.add((edge, eng.edgeName, Literal(e)))
    return g.serialize(format="turtle")


__all__ = ["Decide", "Proposals", "consolidate_terms", "emit_additions", "schema_proposals", "ground_terms", "jev_decide", "judge_terms", "link_terms",
           "place_terms", "propose_terms", "seed_sheets", "termhood", "termhood_flags"]
