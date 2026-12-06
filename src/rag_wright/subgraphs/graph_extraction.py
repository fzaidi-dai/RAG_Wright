"""LG-2: `graph_extraction` as a granular, PARALLEL LangGraph subgraph.

The extractor stack (FR-C.6), behind the `Extractor` seam, expressed as a fan-out/fan-in graph rather than a
sequential `run_extractors` loop. The engine has no default extractor stack: a pack supplies its own (the contract
pack used a docling-graph party extractor, ADR-0035, and left the engine in ADR-0150). The graph is generic over
any list of extractors:

        START
       /  |  \\           (one node per extractor, run in parallel)
     ex0 ex1 ...
       \\  |  /
        merge            (ExtractionResult.merge over all results)
          |
         END

- **parallel fan-out**: the extractors are independent (each reads the same chunk text), so they run in one
  superstep; each appends its `ExtractionResult` to a reducer-accumulated `results` list (no write conflict).
- **graceful degradation**: an extractor that fails after retries contributes an EMPTY `ExtractionResult`
  (via runtime.execution_info.node_attempt) rather than dropping the whole chunk -- partial facts beat none.
- **observability**: an extractor that calls a raw SDK (the contract pack's docling-graph one did) bypasses
  LangChain, so it is INVISIBLE to tracing unless wrapped -- each extractor node is wrapped in `raw_llm_span` per the
  GraphWright observability contract.
- **merge**: `ExtractionResult.merge` combines mentions + clause/relationship facts, deterministically.

`extractors` is injected (required; a domain supplies its stack), so the graph is hermetically testable with
stub extractors -- no live docling-graph / no network.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from rag_wright.contracts.extraction import ExtractionResult, Extractor
from rag_wright.contracts.identifiers import ChunkId
from rag_wright.subgraphs.scaffold import DEFAULT_RETRY, raw_llm_span
from rag_wright.subgraphs.scaffold import TransientExtraction  # retryable-blip signal


class GraphExtractionState(TypedDict, total=False):
    chunk_id: ChunkId
    text: str
    results: Annotated[list, operator.add]  # each extractor node appends its ExtractionResult (reducer)
    result: ExtractionResult  # the merged output


def _extractor_node(extractor: Extractor, max_attempts: int):
    name = getattr(extractor, "name", extractor.__class__.__name__)

    def node(state: GraphExtractionState, runtime: Runtime) -> GraphExtractionState:
        attempt = runtime.execution_info.node_attempt
        # an extractor may call a raw SDK (ADR-0035); the model id, if any, is carried by the extractor.
        with raw_llm_span(f"graph_extraction.{name}", model=getattr(extractor, "model_id", "docling-graph")):
            try:
                result = extractor.extract(state["chunk_id"], state["text"])
            except Exception as exc:  # noqa: BLE001 - retry (as a transient), or degrade to empty on exhaustion
                if attempt >= max_attempts:
                    return {"results": [ExtractionResult(chunk_id=state["chunk_id"])]}  # graceful: no facts
                raise TransientExtraction(str(exc)) from exc  # normalize so the RetryPolicy retries it
        return {"results": [result]}

    return node


def build_graph_extraction(
    extractors: list[Extractor],
    *,
    retry_policy: Any = DEFAULT_RETRY,
):
    """Compile the `graph_extraction` subgraph (per chunk) over the given `extractors` (a domain supplies its stack;
    ING-8b: the engine has no default). `retry_policy` is each extractor node's policy (overridable for fast tests)."""
    max_attempts = int(getattr(retry_policy, "max_attempts", 3))

    def merge(state: GraphExtractionState) -> GraphExtractionState:
        return {"result": ExtractionResult.merge(state["chunk_id"], state.get("results", []))}

    g = StateGraph(GraphExtractionState)
    g.add_node("merge", merge)
    for i, extractor in enumerate(extractors):
        name = f"extract_{i}_{getattr(extractor, 'name', 'x')}"
        g.add_node(name, _extractor_node(extractor, max_attempts), retry_policy=retry_policy)
        g.add_edge(START, name)   # fan-out: all extractors run in parallel
        g.add_edge(name, "merge")  # fan-in: merge runs after all complete
    g.add_edge("merge", END)
    return g.compile()


def register_graph_extraction_subgraph(registry) -> None:
    """LG-2: register `graph_extraction` (subgraph) in a capability registry, binding the LangGraph runnable's
    contract (ExtractionResult). The slug is canonical but has no ARD manifest: it is an internal step a pack's
    ingestion composes by direct import (ADR-0118)."""
    registry.register(
        "graph_extraction",
        contract=ExtractionResult,
        kind="subgraph",
        display_name="Graph extraction (a domain's extractor stack, fanned out per chunk)",
    )
