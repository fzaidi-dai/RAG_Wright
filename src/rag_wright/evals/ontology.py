"""OD-2 (FR-C.8, ADR-0163): the ontology derivation eval -- a gold ontology split into a seed and a hold-out, and one
scorer for an `OntologyProposal` against it.

**The gold.** `build_ontology_gold(graph, corpus)` reads the terms of an RDF graph (OWL classes and properties, SKOS
concepts) with their labels and relations (superclass or broader concept, domain, range, scheme). Only terms the
corpus SUPPORTS are fair to ask for: a term is supported when its label (a property's without its leading verb, "has
estimated value" -> "estimated value") occurs in the corpus text, or when the caller names it (`also_supported`, e.g.
the codes a document is classified under). A fixed share of the supported terms of each kind is held out, chosen by a
salted hash so the split is the same on every run; `seed_graph` is the graph without them, which is what a derivation
run is given.

**The scorer.** `score_ontology_proposal` takes each new term's matching gold term (`matches`): from the three-step
`TermMatcher` (`await match_proposal(gold, proposal, matcher)`, `rag_wright.ontology.matching`), or from its first,
deterministic step alone (`key_matches`). It gates:

  recall          held-out terms the proposal rediscovered as new terms, or found FACTORED: a concept whose words
                  two proposed terms (new or covered) cover between them, the parts of a compound such as
                  "Construction work for school buildings" (decided 2026-12-10, OD-6); `recall_exact` reports
                  rediscovery alone beside it;
  non_duplicate   new terms that are not a term the seed already has (a duplicate should have been `covered`);
  attachment      of the rediscovered terms' gold relations, those proposed correctly (a reference to another new
                  term counts through the gold term that term rediscovered);
  seed_untouched  1.0 when no new term is minted in a seed namespace (the seed is read-only);
  schema_valid    schema proposals that name a new term, with unique vertex names and a unique index on a property.

Precision needs a person: the new terms that match no gold term are listed for review, never counted wrong.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Optional

from rdflib import RDF, RDFS, Graph, URIRef
from rdflib.collection import Collection
from rdflib.namespace import OWL, SKOS

from rag_wright.contracts.evals import ScorerResult
from rag_wright.contracts.ontology_derivation import OntologyProposal
from rag_wright.ontology.matching import Term, TermMatcher, Wording, family, term_key, unique_keys

_KINDS = ((OWL.Class, "class"), (OWL.ObjectProperty, "object_property"), (OWL.DatatypeProperty, "datatype_property"),
          (SKOS.Concept, "value"))
_LEADING = {"has", "is", "refers", "to", "uses", "defines", "specifies", "provides", "applies", "of", "with", "for",
            "the", "a", "an"}


def normalise(label: str) -> str:
    """Lower case, punctuation to spaces, and a property label's leading verb and articles dropped."""
    words = re.sub(r"[^a-z0-9]+", " ", label.lower()).split()
    while len(words) > 1 and words[0] in _LEADING:
        words = words[1:]
    return " ".join(words)


@dataclass(frozen=True)
class GoldTerm:
    iri: str
    kind: str
    labels: tuple[str, ...]
    parents: frozenset[str] = frozenset()
    domain: frozenset[str] = frozenset()
    range: frozenset[str] = frozenset()
    scheme: Optional[str] = None
    definition: str = ""


@dataclass(frozen=True)
class OntologyGold:
    terms: dict[str, GoldTerm]
    supported: frozenset[str]
    held_out: frozenset[str]
    seed_namespaces: frozenset[str] = field(default_factory=frozenset)

    @property
    def seed_terms(self) -> frozenset[str]:
        return frozenset(self.terms) - self.held_out


def _named(graph: Graph, node) -> set[str]:
    """A class expression's named classes: the IRI itself, or the members of an `owl:unionOf`."""
    if isinstance(node, URIRef):
        return {str(node)}
    union = graph.value(node, OWL.unionOf)
    return {str(m) for m in Collection(graph, union) if isinstance(m, URIRef)} if union is not None else set()


def _terms(graph: Graph) -> dict[str, GoldTerm]:
    terms: dict[str, GoldTerm] = {}
    for rdf_type, kind in _KINDS:
        for node in graph.subjects(RDF.type, rdf_type):
            if not isinstance(node, URIRef):
                continue
            labels = tuple(str(x) for p in (SKOS.prefLabel, RDFS.label, SKOS.altLabel) for x in graph.objects(node, p))
            if not labels:
                continue
            parent_p = SKOS.broader if kind == "value" else RDFS.subClassOf
            parents = frozenset(str(p) for p in graph.objects(node, parent_p) if isinstance(p, URIRef))
            domain = frozenset().union(*(_named(graph, d) for d in graph.objects(node, RDFS.domain)))
            rng = frozenset().union(*(_named(graph, r) for r in graph.objects(node, RDFS.range)))
            scheme = graph.value(node, SKOS.inScheme)
            definition = graph.value(node, SKOS.definition) or graph.value(node, RDFS.comment) or ""
            terms[str(node)] = GoldTerm(str(node), kind, labels, parents, domain, rng,
                                        str(scheme) if scheme is not None else None, str(definition))
    return terms


def _namespace(iri: str) -> str:
    return re.split(r"(?<=[#/])[^#/]*$", iri)[0]


def build_ontology_gold(graph: Graph, corpus: Iterable[str], *, hold_out: float = 1 / 3, salt: str = "od-2",
                        also_supported: Iterable[str] = (), not_supported: Iterable[str] = ()) -> OntologyGold:
    """The gold: every labelled term of `graph`, the ones `corpus` supports, and a deterministic hold-out of
    `hold_out` of the supported terms of each kind. `not_supported` removes terms whose label occurs in the corpus
    only in another sense (a word in an organisation's name), as a reviewed text-support check decided."""
    terms = _terms(graph)
    text = f" {normalise(' '.join(corpus))} "
    supported = {iri for iri, t in terms.items() if any(f" {normalise(x)} " in text for x in t.labels if normalise(x))}
    supported |= set(also_supported) & set(terms)
    supported -= set(not_supported)
    held: set[str] = set()
    for _, kind in _KINDS:
        pool = sorted((i for i in supported if terms[i].kind == kind),
                      key=lambda i: hashlib.sha256(f"{salt}:{i}".encode()).hexdigest())
        held |= set(pool[:round(len(pool) * hold_out)])
    return OntologyGold(terms, frozenset(supported), frozenset(held),
                        frozenset(_namespace(i) for i in terms if i not in held))


def seed_graph(graph: Graph, gold: OntologyGold) -> Graph:
    """`graph` without the held-out terms: no triple has one as subject or object, and a union that named one keeps
    its other members (the list is re-linked, never left broken)."""
    held = {URIRef(i) for i in gold.held_out}
    seed = Graph()
    for prefix, ns in graph.namespaces():
        seed.bind(prefix, ns)
    for s, p, o in graph:
        if s not in held and o not in held:
            seed.add((s, p, o))
    for cell in [s for s, o in graph.subject_objects(RDF.first) if o in held]:
        rest = graph.value(cell, RDF.rest)
        for owner, link in list(seed.subject_predicates(cell)):
            seed.remove((owner, link, cell))
            seed.add((owner, link, rest))
        seed.remove((cell, RDF.rest, None))
    return seed


def gold_terms(gold: OntologyGold) -> list[Term]:
    """The gold's terms as the matcher reads them: label and definition; a term with no definition (a CPV code has
    only a label) is described by its broader terms, "A kind of <broader>.", so the embedder has more than a label
    to place it by (OD-6: undefined value-set terms ranked below generic classes as parent candidates)."""
    def described(t: GoldTerm) -> str:
        broader = [gold.terms[p].labels[0] for p in sorted(t.parents) if p in gold.terms]
        return t.definition or (f"A kind of {', '.join(broader)}." if broader else "")

    return [Term(iri, t.kind, t.labels[0], described(t), t.scheme or "", tuple(sorted(t.parents)),
                 tuple(sorted(t.domain)), tuple(sorted(t.range))) for iri, t in gold.terms.items()]


def _wordings(proposal: OntologyProposal) -> list[Wording]:
    """Each new term as a wording: its label, described by its definition and evidence quotes."""
    return [Wording(t.id, t.kind, t.label, " ".join([t.definition or "", *(e.quote for e in t.evidence)]).strip())
            for t in proposal.new_terms]


def key_matches(gold: OntologyGold, proposal: OntologyProposal, *, lang: str = "en") -> dict[str, Optional[str]]:
    """The matcher's first step alone (no model): a new term matches the one gold term whose lemma key its label or
    an alternative label shares; a key two gold terms share matches neither."""
    unique = unique_keys(gold_terms(gold), lang=lang)
    out: dict[str, Optional[str]] = {}
    for t in proposal.new_terms:
        keys = {term_key(x, lang=lang) for x in (t.label, *t.alt_labels)}
        hits = {unique.get((family(t.kind), key)) for key in keys} - {None}
        out[t.id] = hits.pop() if len(hits) == 1 else None
    return out


EVAL_MERGE_AT = 0.0
"""The eval's ruler counts a match on ANY `same` answer of the judge, not the production merge cut (0.8): the eval
asks whether the deriver FOUND a concept, and the production cut would cap measured recall near 0.6. Measured on the
matcher gold: 69 of 78 true pairs found, 8 wrong (ceiling about 0.88); report both beside every recall figure."""


async def match_proposal(gold: OntologyGold, proposal: OntologyProposal,
                         matcher: TermMatcher) -> dict[str, Optional[str]]:
    """All three steps (the matcher must be built over `gold_terms(gold)`, with `merge_at=EVAL_MERGE_AT` when it is
    the eval's ruler): each new term's matched gold term."""
    return {m.wording: m.term for m in await matcher.match(_wordings(proposal))}


_FILLER = {"for", "of", "and", "or", "the", "a", "an", "in", "on", "to", "with"}


def _words(label: str) -> frozenset[str]:
    from rag_wright.ontology.matching import term_key

    return frozenset(term_key(w) for w in re.findall(r"\w+", label.lower()) if w not in _FILLER)


def _factored(gold: OntologyGold, proposal: OntologyProposal, missed: Iterable[str]) -> set[str]:
    """Missed concepts whose content words (lemma keys, filler words out) are covered by at most TWO proposed terms
    (new or covered): "Construction work for school buildings" by "Construction works" and "special school building".
    It credits a deriver that found a compound's parts but not the seed's compound name for them (OD-6)."""
    parts = {_words(label) for t in proposal.new_terms for label in (t.label, *t.alt_labels)}
    parts |= {_words(c.label) for c in proposal.covered}
    out = set()
    for iri in missed:
        term = gold.terms[iri]
        if family(term.kind) != "concept":
            continue
        need = _words(term.labels[0])
        useful = [w for w in parts if w & need]
        if any(need <= w for w in useful) or any(need <= a | b for i, a in enumerate(useful) for b in useful[i + 1:]):
            out.add(iri)
    return out


def score_ontology_proposal(gold: OntologyGold, proposal: OntologyProposal, *,
                            matches: Mapping[str, Optional[str]], recall: float, non_duplicate: float,
                            attachment: float, name: str = "ontology_derivation") -> ScorerResult:
    """Score one derivation run against the gold (the module docstring defines each measure); `matches` maps each
    new term's id to the gold term it matches, or None."""
    rediscovered: dict[str, str] = {}   # new term id -> the held-out gold term it rediscovers
    duplicates: list[str] = []
    unmatched: list[str] = []
    for term in proposal.new_terms:
        hit = matches.get(term.id)
        if hit in gold.held_out:
            rediscovered[term.id] = hit
        elif hit is not None:
            duplicates.append(f"{term.label} = {hit}")
        else:
            unmatched.append(term.label)

    def resolve(ref: str) -> Optional[str]:
        """An IRI stands for itself (a term, a scheme, an unlabelled class); a new term, for what it rediscovered."""
        return ref if "//" in ref else rediscovered.get(ref)

    right = wrong = 0
    errors: list[str] = []
    by_id = {t.id: t for t in proposal.new_terms}
    for tid, iri in rediscovered.items():
        term, truth = by_id[tid], gold.terms[iri]
        relations = [("parent", {term.parent} if term.parent else set(), truth.parents),
                     ("domain", set(term.domain), truth.domain), ("range", set(term.range), truth.range)]
        if truth.scheme:
            relations.append(("scheme", {term.in_scheme} if term.in_scheme else set(), {truth.scheme}))
        for relation, proposed, expected in relations:
            if not expected:
                continue
            resolved = {resolve(r) for r in proposed}
            if resolved and None not in resolved and resolved <= expected:
                right += 1
            else:
                wrong += 1
                errors.append(f"{term.label}.{relation}: {sorted(map(str, resolved))} not within {sorted(expected)}")

    found = set(rediscovered.values())
    factored = _factored(gold, proposal, gold.held_out - found)
    by_kind = {k: sorted(i for i in gold.held_out if gold.terms[i].kind == k) for _, k in _KINDS}
    vertex_names = [s.vertex_name for s in proposal.schema_proposals]
    schema_ok = [s.term in by_id and vertex_names.count(s.vertex_name) == 1
                 and (s.unique_index is None or s.unique_index in {p.name for p in s.properties})
                 for s in proposal.schema_proposals]
    minted_in_seed = [t.id for t in proposal.new_terms
                      if any(t.id.startswith(ns) for ns in gold.seed_namespaces)]
    untouched = not minted_in_seed and proposal.namespace not in gold.seed_namespaces
    covered_wrong = [c.seed_term for c in proposal.covered if c.seed_term not in gold.seed_terms]

    gate = {
        "recall": (len(found) + len(factored)) / len(gold.held_out) if gold.held_out else None,
        "non_duplicate": 1 - len(duplicates) / len(proposal.new_terms) if proposal.new_terms else None,
        "attachment": right / (right + wrong) if right + wrong else None,
        "seed_untouched": 1.0 if untouched else 0.0,
        "schema_valid": sum(schema_ok) / len(schema_ok) if schema_ok else 1.0}
    thresholds = {"recall": recall, "non_duplicate": non_duplicate, "attachment": attachment,
                  "seed_untouched": 1.0, "schema_valid": 1.0}
    passed = all(v is not None and v >= thresholds[m] for m, v in gate.items())
    return ScorerResult(scorer=name, passed=passed, gate=gate, thresholds=thresholds, diagnostics={
        "held_out": len(gold.held_out), "supported": len(gold.supported), "new_terms": len(proposal.new_terms),
        "recall_by_kind": {k: (sum(i in found for i in v) / len(v) if v else None) for k, v in by_kind.items()},
        "recall_exact": len(found) / len(gold.held_out) if gold.held_out else None,
        "factored": sorted(gold.terms[i].labels[0] for i in factored),
        "missed": sorted(gold.terms[i].labels[0] for i in gold.held_out - found)[:50],
        "duplicates": duplicates[:50], "for_review": unmatched[:100], "attachment_errors": errors[:50],
        "covered": len(proposal.covered), "covered_not_in_seed": covered_wrong[:50],
        "conflicts": len(proposal.conflicts), "uncertain": len(proposal.uncertain), "rejected": len(proposal.rejected),
        "minted_in_seed": minted_in_seed[:50]})


__all__ = ["EVAL_MERGE_AT", "GoldTerm", "OntologyGold", "build_ontology_gold", "gold_terms", "key_matches", "match_proposal",
           "normalise", "score_ontology_proposal", "seed_graph"]
