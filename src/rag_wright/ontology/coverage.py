"""OD-16 (FR-C.8, ADR-0163 decision 6): what users ask about that the pack does not name.

`question_coverage(ws, question, seed=...)` reads a user's question as a one-unit document and matches its terms
against the pack (the seed `.ttl` files plus the workspace's accepted deltas). Three choices differ from a document's,
each from a live run on procurement questions:

- **Propose has its own instruction** (one structured call): each term as the whole phrase the question uses, never a
  bare verb. A document's instruction split "hire of cranes with operator" into "crane" and "operator".
- **No term sheet.** Shown the pack's nearest terms, Propose renamed "substation construction work" to the pack's
  "Transformer substation", claiming a coverage the question never stated.
- **Only a match by key covers a term.** A question gives the judge a bare wording and no definition, and it called
  held-out work types the same as a sibling or parent ("Road-repair works" as "Road-maintenance works"). A term the
  judge alone matched is flagged as uncertain with that pack term as its first candidate, for the reviewer to make a
  synonym or a new term.

An object property named by one word or ending in a preposition ("includes", "applies to") names nothing it links
and is no term. Each term the pack lacks
(new, or uncertain) is flagged into the review queue (`source="unresolved"`, the question its quote,
`question:<hash>` its document, so the same question asked again adds no support); `coverage` is the share of the
named terms the pack has. The pack is read, never written.
"""

from __future__ import annotations

import hashlib
from typing import Any, Optional, Sequence

from rag_wright.contracts.ingestion import Span, Unit
from rag_wright.contracts.ontology_derivation import ProposedTerm, QuestionCoverage
from rag_wright.evals.ontology import ontology_terms
from rag_wright.ontology.flags import _flag, _link, flag_terms
from rag_wright.ontology.matching import Embed, Judge
from rag_wright.ontology.update import _compatible, _graph, term_deltas


_QUESTION = """Read the user's question below, asked of a knowledge base of its domain, and list each term of that domain
it names, to check that the domain's ontology has it:
- a class: a kind of thing (a kind of document, party, item or procedure);
- a value: a category from a classification or closed list (a kind of work, product or service, a type, a status);
- a datatype_property: an attribute the question asks about (a date, an amount, a count, a name);
- an object_property: only a relation named together with what it links ("provides documentation"), never a verb or
  preposition on its own ("applies to", "includes", "bids for").
Give each term as the whole phrase the question uses for it, never split into its words: "hire of cranes with
operator" is one term, not "crane" and "operator"; "construction of a special school" is one term, not
"construction", "special" and "school". Keep the question's own words: never reword a term into a broader or narrower
one. For each term give its label (singular), a one-sentence definition, and the verbatim quote from the question that
names it (copied exactly). Leave out names of particular people, organisations, places and documents.{sheet}
Question:
{text}"""


_PREPOSITIONS = {"to", "for", "with", "on", "of", "in", "by", "from", "at", "about", "into", "under"}


def _unlinked(term: ProposedTerm) -> bool:
    """An object property that names nothing it links: one word, or ending in a preposition."""
    words = term.label.lower().split()
    return term.kind == "object_property" and (len(words) == 1 or words[-1] in _PREPOSITIONS)


async def question_coverage(ws: Any, question: str, *, seed: Sequence[str], embed: Optional[Embed] = None,
                            judge: Optional[Judge] = None, decide: Any = None, structured: Any = None,
                            model: Optional[str] = None) -> QuestionCoverage:
    """How much of `question` the pack covers; its uncovered terms flagged (see the module docstring). Defaults as
    the ingestion flagger's: the workspace's embedder and structured-reasoning model, `jev_judge()`,
    `jev_decide()`. One Propose call and a few decision-model calls per term."""
    from rag_wright.models.profiles import ModelRole
    from rag_wright.ontology.derivation import jev_decide
    from rag_wright.ontology.matching import jev_judge

    text = question.strip()
    document = "question:" + hashlib.sha256(text.lower().encode()).hexdigest()[:16]
    span = Span(span_id=f"{document}#0", parent_chunk_id=document, span_index=0, start=0, end=len(text), text=text)
    emb, jud = embed or (lambda texts: ws.embedder.encode_batch(texts)[0]), judge or jev_judge()
    terms = ontology_terms(_graph(seed, _compatible(term_deltas(ws, seed=seed))))
    proposal = await _link([Unit(index=0, anchor=span, spans=[span], text=text)], terms, document,
                           model=model or ws.model_id(ModelRole.STRUCTURED_REASONING), structured=structured,
                           embed=emb, judge=jud, decide=decide or jev_decide(), sheets=False,
                           prompt=_QUESTION)
    covered = [c for c in proposal.covered if c.step == 1]
    judged = [ProposedTerm(id=c.label, kind=next(t.kind for t in terms if t.id == c.seed_term), label=c.label,
                           parent_candidates=[c.seed_term], evidence=c.evidence)
              for c in proposal.covered if c.step != 1]
    missing = [(t, u) for t, u in [*((t, False) for t in proposal.new_terms),
                                   *((t, True) for t in [*proposal.uncertain, *judged])]
               if not _unlinked(t)]
    flags = [_flag(t, document, {}, uncertain=u, source="unresolved") for t, u in missing]
    for f in flags:  # the question is no stored span: its quote is the evidence
        f.evidence = [e.model_copy(update={"span_id": None}) for e in f.evidence]
    named = len(covered) + len(missing)
    return QuestionCoverage(
        question=text, coverage=len(covered) / named if named else None, covered=covered,
        uncovered=[t.label for t, _ in missing],
        flags=await flag_terms(ws, flags, embed=emb, judge=jud) if flags else [])


__all__ = ["question_coverage"]
