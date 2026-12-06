"""CAP-REG-3: the retrieval core packaged out of eval/kg_primary.py as registered `function` capabilities.

Three pure, deterministic functions (the LLM work is upstream in query_constraint_extraction /
query_function_classification): candidate_routing (the union combiner -> pool), typed_constraint_match_rank
(graded rank by KG-5a constraint match, recall-safe), dense_rank_tiebreak (cosine order for meaningful ties).
Hermetic: no store, no LLM, no embedding model -- the store pool lookup is an injected seam, vectors are given.
"""

from __future__ import annotations

from rag_wright.capabilities.retrieval_core import (
    MatchRanking,
    cosine,
    typed_constraint_match_rank,
)

# A domain's (dimension, value) matcher, injected (EP-CORE-1b). This toy one canonicalizes a value (aliases) and rolls a
# more specific value up to the broader one it satisfies (subsumption), the two things a real domain matcher does.
_CANON = {"england and wales": "england"}
_ROLLUP = {"primary_on_call": "on_call"}  # a more specific value satisfies the broader one


def _satisfied(dim: str, value: str) -> set[tuple[str, str]]:
    v = _CANON.get(value.lower(), value.lower())
    return {(dim, v)} | ({(dim, _ROLLUP[v])} if v in _ROLLUP else set())


def constraint_match_count(query_constraints: set, props: set) -> int:
    have = set().union(*(_satisfied(d, v) for d, v in props)) if props else set()
    return sum(1 for d, v in query_constraints if (d, v.lower()) in have)



# --- typed_constraint_match_rank: graded, recall-safe, subsumption-aware ---------------------------------

def test_match_rank_grades_by_constraint_count_with_canonicalization_and_keeps_zero_match():
    query = {("severity", "high"), ("region", "england")}
    candidates = [
        ("c1", {("severity", "high")}),                                       # 1 match
        ("c2", {("severity", "high"), ("region", "England and Wales")}),      # 2 (region canon.)
        ("c3", set()),                                                        # 0 -- kept, not dropped
    ]

    out = typed_constraint_match_rank(query, candidates, match_count_fn=constraint_match_count)

    assert isinstance(out, MatchRanking)
    assert [(r.clause_id, r.match_score) for r in out.ranked] == [("c2", 2.0), ("c1", 1.0), ("c3", 0.0)]


def test_match_rank_honors_subsumption_rollup():
    query = {("responder", "on_call")}
    candidates = [("c1", {("responder", "primary_on_call")})]  # more specific satisfies broader

    out = typed_constraint_match_rank(query, candidates, match_count_fn=constraint_match_count)

    assert out.ranked[0].match_score == 1.0


def test_match_rank_is_stable_within_a_tie():
    query = {("d", "v")}
    candidates = [("a", set()), ("b", set()), ("c", set())]  # all zero -> input order preserved
    out = typed_constraint_match_rank(query, candidates, match_count_fn=constraint_match_count)
    assert [r.clause_id for r in out.ranked] == ["a", "b", "c"]


# --- cosine: the tiebreak similarity -------------------------------------------------------------------

def test_cosine_orders_identical_diagonal_and_orthogonal_vectors():
    query = [1.0, 0.0]
    scores = {cid: cosine(query, v) for cid, v in (("c1", [1.0, 0.0]), ("c2", [0.0, 1.0]), ("c3", [1.0, 1.0]))}
    assert sorted(scores, key=lambda c: -scores[c]) == ["c1", "c3", "c2"]  # cos = 1.0, ~0.707, 0.0
    assert scores["c1"] == 1.0


def test_cosine_of_a_zero_norm_vector_is_zero_not_error():
    assert cosine([0.0, 0.0], [1.0, 2.0]) == 0.0

# (EP-CORE-1b/ADR-0118: the ranking is a generic primitive composed by direct import, not an ARD capability.)


def test_retrieval_core_is_domain_neutral_no_contract_imports():
    """EP-CORE-1b/ADR-0118: retrieval_core is a GENERIC primitive module -- it must import no domain vocab (the
    (dim,value) matcher is injected via `match_count_fn`): no domain pack, and no contract schema."""
    import ast
    import inspect

    from rag_wright.capabilities import retrieval_core as mod

    src = inspect.getsource(mod)
    assert "from rag_wright.contracts" not in src and "import rag_wright.contracts" not in src
    imported = [n.module or "" for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom)]
    imported += [a.name for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Import) for a in n.names]
    assert not [m for m in imported if m.split(".")[:2] == ["rag_wright", "packs"]], imported  # no domain pack


# --- RX-2b (ADR-0150): the ranking speaks of candidates, and a consumer's `.clause_id` read keeps working --------


def test_a_ranked_candidate_carries_a_candidate_id():
    out = typed_constraint_match_rank({("severity", "high")}, [("r1", {("severity", "high")})],
                                      match_count_fn=constraint_match_count)
    assert out.ranked[0].candidate_id == "r1"
    assert out.ranked[0].clause_id == "r1"  # RuleWright and TexWright read this name; it stays readable
    assert "clause_id" not in out.ranked[0].model_dump()  # the data itself carries the neutral name only
