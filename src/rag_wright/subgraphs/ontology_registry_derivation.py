"""OD-10b (FR-C.8, ADR-0163): `ontology_registry_derivation`, the derivation pipeline as one LangGraph subgraph.

        START -> propose -> consolidate -> judge -> link -> emit -> END

- **propose**: Propose and Ground over the request's units (the seed's term sheets shown to the proposer);
- **consolidate**: the grounded candidates, one term per concept across the corpus;
- **judge**: termhood (keep, demote to a value, or reject for review);
- **link**: the kept terms, and any terms imported from the request's DDL (no model), against the seed: covered,
  uncertain or new, each new class or value placed under its seed parent by the decision model;
- **emit**: the proposal, its additions `.ttl` and its review items.

The seed is read from the request's pack `.ttl` files and never written. `production_ontology_registry_derivation`
takes the embedder, matcher judge and decision model (fakes in tests); `ainvoke`, the capability's `impl_ref`,
builds them from the workspace: its embedder, `jev_judge()` and `jev_decide()` through the `jev_decision`
capability, and Propose's model from the workspace's structured-reasoning role.
"""

from __future__ import annotations

from typing import Any, Optional, TypedDict

from langgraph.graph import END, START, StateGraph
from rdflib import Graph

from rag_wright.contracts.ontology_derivation import DerivationRequest, OntologyProposal
from rag_wright.evals.ontology import ontology_terms
from rag_wright.ontology.derivation import (Decide, consolidate_terms, emit_additions, ground_terms, judge_terms,
                                           link_terms, propose_terms)
from rag_wright.ontology.matching import Embed, Judge
from rag_wright.ontology.review import review_items
from rag_wright.ontology.schema_import import import_ddl


class DerivationState(TypedDict, total=False):
    request: DerivationRequest
    seed: list
    candidates: list
    terms: list
    kept: list
    rejected: list
    proposal: dict
    additions: str
    review: list


def production_ontology_registry_derivation(*, embed: Embed, judge: Judge, decide: Decide,
                                            structured: Optional[Any] = None, model: Optional[str] = None):
    """The compiled derivation graph over the given embedder, matcher judge and decision model."""

    async def propose(state: DerivationState) -> DerivationState:
        request = state["request"]
        seed_graph = Graph()
        for path in request.seed:
            seed_graph.parse(path)
        seed = ontology_terms(seed_graph)
        candidates = await propose_terms(request.units, model=request.model or model, structured=structured,
                                         seed=seed, embed=embed) if request.units else []
        return {"seed": seed, "candidates": ground_terms(candidates, request.units)[0]}

    async def consolidate(state: DerivationState) -> DerivationState:
        request = state["request"]
        documents = request.documents or [str(u.index) for u in request.units]
        document_of = {u.index: d for u, d in zip(request.units, documents)}
        terms = await consolidate_terms(state["candidates"], document_of=document_of, embed=embed, judge=judge) \
            if state["candidates"] else []
        return {"terms": terms}

    async def judge_stage(state: DerivationState) -> DerivationState:
        kept, rejected = await judge_terms(state["terms"], decide=decide, seed=state["seed"]) if state["terms"] \
            else ([], [])
        return {"kept": kept, "rejected": rejected}

    async def link(state: DerivationState) -> DerivationState:
        request = state["request"]
        imported = import_ddl(request.ddl, dialect=request.dialect) if request.ddl else []
        imported = [t.model_copy(update={"id": f"ddl{i}"}) for i, t in enumerate(imported)]
        proposal = await link_terms([*state["kept"], *imported], state["seed"], namespace=request.namespace,
                                    embed=embed, judge=judge, rejected=state["rejected"],
                                    place=decide if request.place else None)
        proposal.seed = " ".join(request.seed) or None
        return {"proposal": proposal.model_dump()}

    async def emit(state: DerivationState) -> DerivationState:
        proposal = OntologyProposal.model_validate(state["proposal"])
        return {"additions": emit_additions(proposal),
                "review": [i.model_dump() for i in review_items(proposal)]}

    g = StateGraph(DerivationState)
    for name, node in (("propose", propose), ("consolidate", consolidate), ("judge", judge_stage), ("link", link),
                       ("emit", emit)):
        g.add_node(name, node)
    g.add_edge(START, "propose")
    g.add_edge("propose", "consolidate")
    g.add_edge("consolidate", "judge")
    g.add_edge("judge", "link")
    g.add_edge("link", "emit")
    g.add_edge("emit", END)
    return g.compile()


async def ainvoke(resources: Any, inputs: dict) -> dict:
    """The capability's `impl_ref`: run the derivation for `inputs` (a `DerivationRequest`) over the workspace."""
    from rag_wright.models.profiles import ModelRole
    from rag_wright.ontology.derivation import jev_decide
    from rag_wright.ontology.matching import jev_judge

    embedder = resources.embedder
    graph = production_ontology_registry_derivation(
        embed=lambda texts: embedder.encode_batch(texts)[0], judge=jev_judge(), decide=jev_decide(),
        model=resources.model_id(ModelRole.STRUCTURED_REASONING))
    out = await graph.ainvoke({"request": DerivationRequest.model_validate(inputs)})
    return {"proposal": out["proposal"], "additions": out["additions"], "review": out["review"]}


__all__ = ["DerivationState", "ainvoke", "production_ontology_registry_derivation"]
