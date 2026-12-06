"""RAG_Wright quickstart: open a workspace, ingest two documents, ask a question, get an answer with citations.

A product brings three things, and the engine runs the rest:
  - a pack: the record types of its domain, in Turtle (`quickstart_data/pack.ttl`);
  - an extractor: one function from a unit of a document to the records it holds, each citing a span;
  - its documents (`quickstart_data/*.md`; PDF, Word, spreadsheets and the rest go the same way).
Everything is imported from `rag_wright.api`; nothing reaches the store, the embedder or a model id.

Prerequisites (docs/installation.md):
  - ArcadeDB running, with ARCADEDB_* in a .env at the repo root;
  - a model provider: OPENROUTER_API_KEY in .env (the default), or RAG_SERVING=vllm with VLLM_BASE_URL and
    VLLM_API_KEY.

Run from the repo root:
    uv run python examples/quickstart.py
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path

from dotenv import load_dotenv

from rag_wright.api import (
    EngineConfig,
    EvidenceItem,
    IngestSource,
    KgNode,
    StoreConfig,
    UnitExtraction,
    agenerate_answer,
    aspan_search,
    build_ingestion,
    kg_read,
    measure_usage,
    open_workspace,
)

DATA = Path(__file__).resolve().parent / "quickstart_data"
PACK_TTL = DATA / "pack.ttl"
REPORTS = [DATA / "spring_quality_report.md", DATA / "summer_quality_report.md"]
RECORD_TYPE = "ReportSection"
QUESTION = "Which batch failed its tensile test, and what happens to it now?"


async def extract(unit, *, source_doc_id):
    """One unit of a document (a section, here) -> its records, each citing the span it came from."""
    title = unit.text.strip().splitlines()[0].lstrip("#").strip()[:200]
    return UnitExtraction(nodes=[KgNode(RECORD_TYPE, "section_id", {
        "section_id": f"{source_doc_id}:{unit.index}",
        "title": title,
        "span_id": unit.anchor.span_id,
        "confidence": "EXTRACTED",
    })])


async def main(corpus: str = "quickstart_demo"):
    load_dotenv()  # ARCADEDB_* and the provider key
    config = EngineConfig(
        store=StoreConfig(
            host=os.environ.get("ARCADEDB_HOST", "localhost"),
            port=os.environ.get("ARCADEDB_PORT", "2480"),
            user=os.environ.get("ARCADEDB_USER", "root"),
            password=os.environ["ARCADEDB_PASSWORD"],
            protocol=os.environ.get("ARCADEDB_PROTOCOL", "http"),
        ),
        pack=str(PACK_TTL),  # the workspace creates the pack's record types next to the engine's own
    )
    ws = open_workspace(config, corpus=corpus, reset=True)  # a fresh database on every run

    with measure_usage() as usage:
        # 1) Ingest: parse -> chunk -> segment -> group into units -> extract records -> embed -> write.
        pipeline = build_ingestion(extract)
        with tempfile.TemporaryDirectory() as cache:
            report = await pipeline.aingest(ws, [IngestSource(path=str(p)) for p in REPORTS], cache_dir=cache)
        print(f"ingested {report.succeeded} document(s), {report.failed} failed")

        # 2) The graph holds your records, each citing its span.
        records = kg_read(ws, RECORD_TYPE, fields=["section_id", "title", "span_id"])
        print(f"{len(records)} {RECORD_TYPE} record(s):", sorted(r["title"] for r in records))

        # 3) Ask: hybrid search over every ingested span, then an answer that cites the spans it used.
        hits = await aspan_search(ws, QUESTION, k=6)
        evidence = [EvidenceItem(chunk_id=h.span_id, text=h.text) for h in hits]
        answer = await agenerate_answer(QUESTION, evidence, ws=ws)

    print("\n=== ANSWER ===")
    print(answer.answer)
    cited = {h.span_id: h for h in hits}
    for span_id in answer.citations:
        print(f"  cites {span_id} in {cited[span_id].document_id}: {cited[span_id].text[:80]!r}")
    print(f"\n=== USAGE === {usage.calls} model call(s), ${usage.cost_usd:.4f}")
    return report, records, hits, answer, ws


if __name__ == "__main__":
    asyncio.run(main())
