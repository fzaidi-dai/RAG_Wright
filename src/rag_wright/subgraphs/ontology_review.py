"""OD-15 (FR-C.8, ADR-0163 decision 6): the ontology review loop as three capabilities an agent calls by name (and
over MCP, each with its checked input contract), over the workspace's review queue:

- `ontology_flags` (`FlagsRequest`): list the queue, by status, most supported first;
- `ontology_flag` (`FlagRequest`): put terms in it, as the ingestion flagger does: a mention a resolver could not
  place, or a term an agent noticed; a flag joins its pending entry, and a decided term takes no more;
- `ontology_question_coverage` (`CoverageRequest`, OD-16): check a user's question against the pack; the terms it
  names that the pack lacks are flagged (`source="unresolved"`) and its coverage returned;
- `ontology_term_update` (`TermUpdateRequest`): decide one pending entry and apply it (`update_term`): a numbered
  additions delta, checked to load with the pack, and the spans citing the term tagged.

Each is one store operation (a flag merge or a one-term update), so each factory calls it directly; there is no
graph to build. The models come from the workspace: its embedder, and Jev (`jev_judge`, `jev_decide`) through the
`jev_decision` capability. The review screen and the agent's policy (what to accept) are the product's.
"""

from __future__ import annotations

from typing import Any

from rag_wright.contracts.ontology_derivation import CoverageRequest, FlagRequest, FlagsRequest, TermUpdateRequest


def _embed(resources: Any):
    embedder = resources.embedder
    return lambda texts: embedder.encode_batch(texts)[0]


async def ainvoke_flags(resources: Any, inputs: dict) -> dict:
    """`ontology_flags`: the queue's entries (`FlagsRequest`)."""
    from rag_wright.ontology.flags import term_flags

    request = FlagsRequest.model_validate(inputs)
    flags = term_flags(resources, status=request.status)[:request.limit]
    return {"flags": [f.model_dump() for f in flags]}


async def ainvoke_flag(resources: Any, inputs: dict) -> dict:
    """`ontology_flag`: add `FlagRequest.flags` to the queue; returns the entries they wrote (none for a term
    already decided)."""
    from rag_wright.ontology.flags import flag_terms
    from rag_wright.ontology.matching import jev_judge

    request = FlagRequest.model_validate(inputs)
    written = await flag_terms(resources, request.flags, embed=_embed(resources), judge=jev_judge())
    return {"flags": [f.model_dump() for f in written]}


async def ainvoke_coverage(resources: Any, inputs: dict) -> dict:
    """`ontology_question_coverage`: `CoverageRequest.question` against the pack; returns its `QuestionCoverage`."""
    from rag_wright.ontology.coverage import question_coverage

    request = CoverageRequest.model_validate(inputs)
    out = await question_coverage(resources, request.question, seed=request.seed, embed=_embed(resources))
    return {"coverage": out.model_dump()}


async def ainvoke_update(resources: Any, inputs: dict) -> dict:
    """`ontology_term_update`: apply `TermUpdateRequest.decision`; returns the delta."""
    from rag_wright.ontology.derivation import jev_decide
    from rag_wright.ontology.update import update_term

    request = TermUpdateRequest.model_validate(inputs)
    delta = await update_term(resources, request.decision, seed=request.seed, namespace=request.namespace,
                              embed=_embed(resources), decide=jev_decide())
    return {"delta": delta.model_dump()}


__all__ = ["ainvoke_coverage", "ainvoke_flag", "ainvoke_flags", "ainvoke_update"]
