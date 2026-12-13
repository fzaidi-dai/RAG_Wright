"""OD-10b (FR-C.8, ADR-0163): `ontology_registry_derivation`, the derivation pipeline as one LangGraph subgraph.

        START -> propose -> consolidate -> judge -> link -> emit -> END

- **propose**: Propose and Ground over the request's units and the concepts of its OKF bundle (OD-19a: a concept a unit,
  a large one several; the seed's term sheets shown to the proposer); each concept's `type` a class (OD-19b) and its
  `# Schema` table a class with properties (OD-19c), both without a model; what the bundle leaves out (a record with
  no fields, an unknown type, a missing link, broken frontmatter) a source issue for review (OD-19d);
- **consolidate**: the grounded candidates and the declared ones (the bundle's types and the terms imported from the
  request's DDL, no model), one term per concept: a table the text also names is one term (OD-11: `batch` and
  `Batch` were two), a declared term keeping its declared label and kind (OD-19d);
- **judge**: termhood (keep, demote to a value, or reject for review); a term a schema or a bundle's types declare is
  kept unjudged;
- **link**: the kept terms against the seed: covered, uncertain or new, each new class or value placed under its seed
  parent by the decision model;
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
from rag_wright.ontology.okf_import import bundle_issues, bundle_units, read_bundle, schema_terms, type_terms
from rag_wright.ontology.review import review_items
from rag_wright.ontology.schema_import import import_ddl


SCHEMA_UNIT = -1  # the unit index of a candidate imported from the request's DDL


class DerivationState(TypedDict, total=False):
    request: DerivationRequest
    units: list
    documents: list
    seed: list
    candidates: list
    declared: list
    issues: list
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
        units, documents = list(request.units), request.documents or [str(u.index) for u in request.units]
        declared, issues = [], []
        if request.okf:
            concepts = read_bundle(request.okf)
            more, of = bundle_units(concepts, start=max((u.index for u in units), default=-1) + 1)
            units, documents = [*units, *more], [*documents, *of]
            declared = [*type_terms(concepts, more, of), *schema_terms(concepts, more, of)]
            issues = bundle_issues(concepts, more, of)
        candidates = await propose_terms(units, model=request.model or model, structured=structured,
                                         seed=seed, embed=embed) if units else []
        return {"seed": seed, "units": units, "documents": documents, "declared": declared, "issues": issues,
                "candidates": ground_terms(candidates, units)[0]}

    async def consolidate(state: DerivationState) -> DerivationState:
        request = state["request"]
        document_of = {u.index: d for u, d in zip(state["units"], state["documents"])} | {SCHEMA_UNIT: "schema"}
        imported = [m.model_copy(update={"unit_index": SCHEMA_UNIT})
                    for t in (import_ddl(request.ddl, dialect=request.dialect) if request.ddl else []) for m in t.members]
        declared = [*state["declared"], *imported]
        candidates = [*state["candidates"], *declared]
        terms = await consolidate_terms(candidates, document_of=document_of, embed=embed, judge=judge,
                                        declared=declared) \
            if candidates else []
        return {"terms": terms, "declared": declared}

    async def judge_stage(state: DerivationState) -> DerivationState:
        declared = [t for t in state["terms"] if any(m in state["declared"] for m in t.members)]
        read = [t for t in state["terms"] if t not in declared]
        kept, rejected = await judge_terms(read, decide=decide, seed=state["seed"]) if read else ([], [])
        return {"kept": [*declared, *kept], "rejected": rejected}

    async def link(state: DerivationState) -> DerivationState:
        request = state["request"]
        proposal = await link_terms(state["kept"], state["seed"], namespace=request.namespace,
                                    embed=embed, judge=judge, rejected=state["rejected"],
                                    place=decide if request.place else None)
        proposal.seed = " ".join(request.seed) or None
        proposal.source_issues = state["issues"]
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
