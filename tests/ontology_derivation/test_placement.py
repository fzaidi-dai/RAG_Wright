"""OD-7c: placement measured beyond top-1 exact. Beside the attachment gate (a proposed parent, domain, range or value set
is right only when it is within the gold's), the eval reports how each wrong parent misses (too general: an ancestor
of the gold parent; too specific: a descendant; elsewhere), a graded score (Wu & Palmer over the gold hierarchy,
1.0 for the gold parent), and the gate's measure for leaf and inner held-out terms apart."""

from __future__ import annotations

from rag_wright.contracts.ontology_derivation import OntologyProposal, ProposedTerm
from rag_wright.evals.ontology import GoldTerm, OntologyGold, score_ontology_proposal

EX = "http://example.org/o#"
#            Works
#           /     \
#      Building    Civil
#       /    \         \
#  Hospital  School    Roads
#      |
#  Theatre
TREE = {"Works": [], "Building": ["Works"], "Civil": ["Works"], "Hospital": ["Building"], "School": ["Building"],
        "Roads": ["Civil"], "Theatre": ["Hospital"]}
GOLD = OntologyGold(
    terms={EX + n: GoldTerm(EX + n, "class", (n,), frozenset(EX + p for p in ps)) for n, ps in TREE.items()},
    supported=frozenset(EX + n for n in TREE), held_out=frozenset({EX + "Hospital", EX + "School", EX + "Theatre"}),
    seed_namespaces=frozenset())


def _score(parents: dict[str, str]):
    """New terms rediscovering held-out ones, each with the given parent."""
    terms = [ProposedTerm(id=f"new:{n}", kind="class", label=n, parent=EX + p) for n, p in parents.items()]
    proposal = OntologyProposal(namespace="new:", new_terms=terms)
    return score_ontology_proposal(GOLD, proposal, matches={f"new:{n}": EX + n for n in parents}, recall=0.0,
                                   non_duplicate=0.0, attachment=0.0)


def test_A_WRONG_PARENT_IS_TOLD_APART_AS_TOO_GENERAL_TOO_SPECIFIC_OR_ELSEWHERE() -> None:
    d = _score({"Hospital": "Works", "School": "Building", "Theatre": "Roads"}).diagnostics
    assert d["parent_misses"] == {"exact": 1, "too_general": 1, "too_specific": 0, "elsewhere": 1}


def test_THE_GRADED_SCORE_GIVES_PART_CREDIT_BY_HOW_CLOSE_THE_PARENT_IS() -> None:
    # Wu & Palmer, depth from the root (Works = 1): wup(a, b) = 2 * depth(lca) / (depth(a) + depth(b))
    d = _score({"Hospital": "Works", "School": "Building", "Theatre": "Roads"}).diagnostics
    hospital = 2 * 1 / (1 + 2)   # Works against Building
    theatre = 2 * 1 / (3 + 3)    # Roads against Hospital, meeting at Works
    assert abs(d["attachment_graded"] - (hospital + 1.0 + theatre) / 3) < 1e-9


def test_LEAF_AND_INNER_HELD_OUT_TERMS_ARE_SCORED_APART() -> None:
    d = _score({"Hospital": "Works", "School": "Building", "Theatre": "Hospital"}).diagnostics
    assert d["attachment_leaf"] == 1.0, "School and Theatre are leaves, both right"
    assert d["attachment_inner"] == 0.0, "Hospital has a child; its parent is too general"
