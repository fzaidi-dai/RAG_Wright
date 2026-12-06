"""CAP-REG-3 (FR-Q, ADR-0033): a graded ranking of retrieval candidates by their typed (dimension, value) properties.

`typed_constraint_match_rank` grades each candidate by how many of the query's (dimension, value) constraints its
grounded typed properties satisfy. What counts as a match (a domain's canonicalization and subsumption) is the
injected `match_count_fn`, so the mechanism stays domain-free. Recall-safe: a zero-match candidate keeps its place
(stable sort) and is never dropped. `cosine` is the similarity a caller uses to break ties. Both are pure and
deterministic: no model call, no store. RX-2b removed `candidate_routing` and `dense_rank_tiebreak`, which nothing
called.
"""

from __future__ import annotations

from typing import Callable, Sequence

from pydantic import BaseModel

# EP-CORE-1b: the DOMAIN (dimension, value) match-counter, INJECTED so this retrieval mechanism imports no domain
# vocab (a domain's subsumption and canonicalization are its own, provided by the caller).
# `(query_constraints, candidate_props) -> int`.
MatchCountFn = Callable[[set, set], int]


class RankedCandidate(BaseModel):
    """One graded candidate: its id and how many query constraints its props satisfy (KG-5a)."""

    candidate_id: str
    match_score: float

    @property
    def clause_id(self) -> str:
        """The candidate id under its earlier, clause-shaped name, which RuleWright and TexWright read (RX-2b)."""
        return self.candidate_id


class MatchRanking(BaseModel):
    """typed_constraint_match_rank output: candidates in descending graded (constraint-match) order."""

    ranked: list[RankedCandidate]


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity; 0.0 when either vector has zero norm."""
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


def typed_constraint_match_rank(
    query_constraints: set, candidate_props: Sequence[tuple[str, set]], *, match_count_fn: MatchCountFn
) -> MatchRanking:
    """Grade each candidate by how many of the query's (dimension, value) constraints its grounded typed props
    satisfy -- the match semantics are the INJECTED `match_count_fn` (a domain supplies its own canonicalization and
    subsumption; this mechanism stays domain-free). Returns descending graded order. Recall-safe: the sort is stable, so a zero-match candidate keeps its input position."""
    scored = [
        RankedCandidate(candidate_id=candidate_id, match_score=float(match_count_fn(query_constraints, props)))
        for candidate_id, props in candidate_props
    ]
    ranked = sorted(scored, key=lambda r: -r.match_score)  # stable -> ties keep input order
    return MatchRanking(ranked=ranked)
