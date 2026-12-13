"""OD-2 (FR-C.8, ADR-0163): the three-step term matcher -- does a wording name a term an ontology already has?

Used by the derivation eval as its ruler, and by the Consolidate and Link stages. Each step only narrows or decides
what the one before could not, and a fuzzy score never decides alone (ADR-0013: a false merge is silent, a missed
one is visible to the reviewer):

1. **Key.** The wording's lemma key (`term_key`: lower case, punctuation out, every word lemmatised by simplemma, a
   property's leading verb dropped, spaces closed) equals exactly ONE term's key of the same family -> `same`, no
   model. A key two terms share goes to the one whose words before lemmatising are uniquely closest to the
   wording's (simplemma takes "Tenderer" to "tender": "tenders" is Tender's); equally close ("defines X" /
   "specifies X") it decides nothing.
2. **Candidates.** BGE-M3 (any embedder) ranks the terms of the same family by their label and definition against
   the wording's label and description; the top `k` go on. It finds; it never decides.
3. **Judge.** A decision model says how each candidate relates to the wording: same, broader, narrower, related or
   unrelated. The wording merges with the one candidate judged `same` at `merge_at` or above; two such candidates
   are ambiguous and merge with neither. Every other outcome is kept for review (and a `broader` one is a parent).

Measured on the procurement matcher gold (190 labelled business-term / ePO pairs, OD-2): the key decides 13 of 62
`same` pairs; BGE-M3's top 5 holds the right term for 62 of 66; Jev at `merge_at=0.8` merges 48 of 78 `same` pairs
with 2 wrong (both a term's description or scheme taken for the term itself), at 0.7 58 with 3 wrong.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Literal, Optional, Sequence

import numpy as np

Relation = Literal["same", "broader", "narrower", "related", "unrelated"]
RELATIONS: dict[str, str] = {
    "same": "The candidate records the same concept as the wording: one could replace the other. A wording that "
            "names an attribute is the same concept as the property that records that attribute.",
    "broader": "The candidate is a more general concept that includes what the wording names (the wording is a "
               "kind or part of it); not the same concept.",
    "narrower": "The candidate is a more specific concept than the wording (it is a kind or part of what the wording "
                "names); not the same concept.",
    "related": "The candidate is linked to the wording's concept (it describes, identifies, contains or points to "
               "it) but is neither the same, broader nor narrower.",
    "unrelated": "The candidate has nothing to do with the wording's concept."}
_LEADING = {"has", "is", "refers", "to", "uses", "defines", "specifies", "provides", "applies", "of", "with", "for",
            "the", "a", "an"}


def family(kind: str) -> str:
    """What compares with what: properties (object and datatype) with each other, and CONCEPTS (classes and values)
    with each other. Classes and values are one family because a proposer's choice between them is unreliable
    (OD-6: work types the seed holds as values were proposed as classes, so a class/value split hid every match);
    which kind a concept is, is decided apart (Judge)."""
    return "property" if kind.endswith("property") else "concept"


def _words_of(label: str) -> list[str]:
    words = re.sub(r"[\W_]+", " ", label.lower()).split()  # `privacy_info` is "privacy info" (OD-19d live)
    while len(words) > 1 and words[0] in _LEADING:
        words = words[1:]
    return words


def term_key(label: str, *, lang: str = "en") -> str:
    """The step-1 key: lower case, punctuation to spaces, a leading verb or article dropped, each word lemmatised
    (simplemma, `lang`), then the spaces closed ("Award criteria" and "award criterion" meet; a compound such as
    "earthmoving" stays whole, so "Earth moving" is left to step 2)."""
    import simplemma

    return "".join(simplemma.lemmatize(w, lang=lang) for w in _words_of(label))


def _closest(label: str, terms: Sequence["Term"]) -> Optional[str]:
    """Of terms sharing `label`'s key, the one whose words before lemmatising are uniquely closest to its own (the
    lemmatiser can join different words: simplemma takes "Tenderer" to "tender", so the key alone would leave
    "tenders" between Tender and Tenderer); None on a tie."""
    from difflib import SequenceMatcher

    own = "".join(_words_of(label))
    scores = sorted(((SequenceMatcher(None, own, "".join(_words_of(t.label))).ratio(), t.id) for t in terms),
                    reverse=True)
    return scores[0][1] if scores[0][0] > scores[1][0] else None


def unique_keys(terms: Sequence["Term"], *, lang: str = "en") -> dict[tuple[str, str], str]:
    """`{(family, key): term id}` for the keys exactly one term has: the only keys step 1 may decide on."""
    keys: dict[tuple[str, str], list[str]] = {}
    for t in terms:
        keys.setdefault((family(t.kind), term_key(t.label, lang=lang)), []).append(t.id)
    return {key: ids[0] for key, ids in keys.items() if len(ids) == 1}


@dataclass(frozen=True)
class Term:
    """A term to match against: its id (an IRI), kind, label and definition, for a value the value set (SKOS
    scheme) it belongs to, and the ids of its parents and, for a property, of its domain and range (shown to
    Propose, OD-7b; the matcher reads label and definition only)."""

    id: str
    kind: str
    label: str
    definition: str = ""
    scheme: str = ""
    parents: tuple[str, ...] = ()
    domain: tuple[str, ...] = ()
    range: tuple[str, ...] = ()


@dataclass(frozen=True)
class Wording:
    """What a corpus (or a proposal) calls something: its id, kind, label and the text that describes it."""

    id: str
    kind: str
    label: str
    description: str = ""


@dataclass(frozen=True)
class Match:
    """The matcher's verdict for one wording: `term` when it merges (`step` 1 or 3), and every candidate's judged
    relation with the probability of `same` (empty when step 1 decided)."""

    wording: str
    term: Optional[str]
    step: int
    relations: dict[str, tuple[str, float]] = field(default_factory=dict)


Judge = Callable[[Wording, Sequence[Term]], Awaitable[dict[str, tuple[str, float]]]]
"""How each candidate relates to the wording: `{term id: (relation, probability of same)}`."""
Embed = Callable[[list[str]], list[list[float]]]


class TermMatcher:
    """The three steps over a fixed set of `terms`; `embed` and `judge` are injected (BGE-M3 and Jev in the engine)."""

    def __init__(self, terms: Sequence[Term], *, embed: Embed, judge: Judge, k: int = 5, merge_at: float = 0.8,
                 lang: str = "en", concurrency: int = 8) -> None:
        self.terms, self.k, self.merge_at, self.lang = list(terms), k, merge_at, lang
        self._embed, self._judge, self._sem = embed, judge, asyncio.Semaphore(concurrency)
        self._unique = unique_keys(self.terms, lang=lang)
        self._shared: dict[tuple[str, str], list[Term]] = {}
        for t in self.terms:
            key = (family(t.kind), term_key(t.label, lang=lang))
            if key not in self._unique:
                self._shared.setdefault(key, []).append(t)
        self._vectors: Optional[np.ndarray] = None

    def _unit(self, texts: list[str]) -> np.ndarray:
        vectors = np.asarray(self._embed(texts), dtype=float)
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

    def candidates(self, wordings: Sequence[Wording], *, exclude_self: bool = False) -> list[list[Term]]:
        """Step 2: each wording's top `k` terms of its family, by label + definition (without the term whose id is the
        wording's own, with `exclude_self`: matching a set of terms against itself, as Consolidate does)."""
        if self._vectors is None:
            self._vectors = self._unit([f"{t.label}: {t.definition}" for t in self.terms])
        sims = self._unit([f"{w.label}: {w.description}" for w in wordings]) @ self._vectors.T
        out = []
        for w, row in zip(wordings, sims):
            ranked = [self.terms[j] for j in np.argsort(-row) if family(self.terms[j].kind) == family(w.kind)
                      and not (exclude_self and self.terms[j].id == w.id)]
            out.append(ranked[:self.k])
        return out

    async def match(self, wordings: Sequence[Wording], *, exclude_self: bool = False) -> list[Match]:
        """All three steps for every wording; the judge calls run concurrently. With `exclude_self`, a wording never
        matches the term that has its own id."""
        def step1(w: Wording) -> Optional[str]:
            key = (family(w.kind), term_key(w.label, lang=self.lang))
            return self._unique.get(key) or (_closest(w.label, self._shared[key]) if key in self._shared else None)

        keyed = {w.id: step1(w) for w in wordings}
        if exclude_self:
            keyed = {wid: (None if hit == wid else hit) for wid, hit in keyed.items()}
        rest = [w for w in wordings if keyed[w.id] is None]
        tops = dict(zip((w.id for w in rest), self.candidates(rest, exclude_self=exclude_self))) if rest else {}

        async def judged(w: Wording) -> Match:
            if keyed[w.id] is not None:
                return Match(w.id, keyed[w.id], 1)
            if not tops[w.id]:  # no term of its family to be the same as: new, and nothing to ask
                return Match(w.id, None, 2)
            async with self._sem:
                relations = await self._judge(w, tops[w.id])
            same = [tid for tid, (rel, p) in relations.items() if rel == "same" and p >= self.merge_at]
            return Match(w.id, same[0] if len(same) == 1 else None, 3, relations)

        return list(await asyncio.gather(*(judged(w) for w in wordings)))


def jev_judge(*, model: Optional[str] = None) -> Judge:
    """Step 3 through the `jev_decision` capability: one call per wording, one `choice` per candidate (the state
    holds the wording and each candidate's label, kind and definition, by name)."""
    async def judge(wording: Wording, candidates: Sequence[Term]) -> dict[str, tuple[str, float]]:
        from rag_wright.api import ainvoke_model

        state = {"wording": {"name": wording.label, "description": wording.description},
                 "candidates": {f"c{i}": {"label": t.label, "kind": t.kind.replace("_", " "),
                                          "definition": t.definition[:400]} for i, t in enumerate(candidates)}}
        questions = {f"c{i}": {"type": "choice", "instructions": f"How does candidate `c{i}` relate to the `wording`?",
                               "criteria": RELATIONS} for i in range(len(candidates))}
        inputs = {"state": state, "questions": questions, **({"model": model} if model else {})}
        answers = (await ainvoke_model("jev_decision", inputs, resources=None))["answers"]
        return {t.id: (answers[f"c{i}"]["choice"], float((answers[f"c{i}"].get("probabilities") or {}).get("same", 0.0)))
                for i, t in enumerate(candidates)}
    return judge


__all__ = ["Embed", "Judge", "Match", "RELATIONS", "Relation", "Term", "TermMatcher", "Wording", "family",
           "jev_judge", "term_key", "unique_keys"]
