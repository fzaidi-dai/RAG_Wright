# Quickstart

Open a workspace, ingest two documents and ask a question, getting back an answer with citations. Everything goes
through `rag_wright.api`. The runnable source is [`examples/quickstart.py`](../examples/quickstart.py), with its pack
and sample documents in [`examples/quickstart_data/`](../examples/quickstart_data/). This page walks through it.

The example is a small product of its own: quality reports from a textile mill, where each report says which
production batches passed a tensile test and what happens to the ones that failed. Any domain works the same way.

## Prerequisites

- **ArcadeDB running**, with `ARCADEDB_*` in a `.env` at the repo root ([`installation.md`](installation.md)).
- **A model provider**: `OPENROUTER_API_KEY` in `.env` (the default), or `RAG_SERVING=vllm` with `VLLM_BASE_URL` and
  `VLLM_API_KEY`.

Run it:

```sh
uv run python examples/quickstart.py
```

## What a product brings

The engine runs parsing, chunking, segmenting, embedding, the graph and the search. A product brings three things:

1. **A pack**: the record types of its domain, declared in Turtle in the engine's pack vocabulary.
2. **An extractor**: one function from a unit of a document to the records it holds, each citing a span.
3. **Its documents**: Markdown here, and PDF, Word, spreadsheets and the rest go the same way.

### 1. The pack

```turtle
@prefix eng: <https://ragwright.local/ontology/engine#> .
@prefix qa:  <https://example.org/quality-reports#> .

qa:ReportSectionNode a eng:KgVertexType ; eng:vertexName "ReportSection" ;
    eng:kgProperty "section_id:STRING", "title:STRING", "span_id:STRING", "confidence:STRING" ;
    eng:uniqueIndexOn "section_id" .
```

### 2. The extractor

The engine groups each document into units: a section here, a table row or a provision elsewhere. It calls your
extractor once per unit. Each record carries the `span_id` of the text it came from, so every fact in the graph
can be traced back to its source.

```python
from rag_wright.api import KgNode, UnitExtraction

async def extract(unit, *, source_doc_id):
    title = unit.text.strip().splitlines()[0].lstrip("#").strip()[:200]
    return UnitExtraction(nodes=[KgNode("ReportSection", "section_id", {
        "section_id": f"{source_doc_id}:{unit.index}", "title": title,
        "span_id": unit.anchor.span_id, "confidence": "EXTRACTED"})])
```

A real extractor reads the unit's text, with a rule, a classifier or a model, and returns the records it finds
([building an ingestion capability](../src/rag_wright/.agents/skills/building-an-ingestion-capability/SKILL.md)).

## The run

### 3. Open a workspace with the pack

`corpus` names the database; `reset=True` starts it fresh. The workspace creates the pack's record types next to
the engine's own (`Document`, `Chunk`, `Span` and their edges).

```python
from rag_wright.api import EngineConfig, StoreConfig, open_workspace

config = EngineConfig(
    store=StoreConfig(host="localhost", port="2480", user="root", password="<DEV_PASSWORD>"),
    pack="examples/quickstart_data/pack.ttl")
ws = open_workspace(config, corpus="quickstart_demo", reset=True)
```

### 4. Ingest

```python
from rag_wright.api import IngestSource, build_ingestion

REPORTS = ["examples/quickstart_data/spring_quality_report.md", "examples/quickstart_data/summer_quality_report.md"]

pipeline = build_ingestion(extract)
report = await pipeline.aingest(ws, [IngestSource(path=p) for p in REPORTS], cache_dir="data/cache/quickstart")
print(report.succeeded, "ingested,", report.failed, "failed")
```

`report.documents` holds one `DocumentReport` per document: its chunks, spans, units and records, and anything that
failed. `kg_read` then reads the records back:

```python
from rag_wright.api import kg_read
records = kg_read(ws, "ReportSection", fields=["section_id", "title", "span_id"])
```

### 5. Ask a question, get an answer with citations

`aspan_search` runs a hybrid search (dense and sparse, fused) over every ingested span. `agenerate_answer` answers
from that evidence and cites the spans it used. When the evidence does not support an answer, it abstains rather
than guess; a citation that is not in the evidence is dropped.

```python
from rag_wright.api import EvidenceItem, agenerate_answer, aspan_search

question = "Which batch failed its tensile test, and what happens to it now?"
hits = await aspan_search(ws, question, k=6)
answer = await agenerate_answer(question, [EvidenceItem(chunk_id=h.span_id, text=h.text) for h in hits], ws=ws)
print(answer.answer, answer.citations)
```

The answer names batch B-2002, says that it is held and retested within ten working days, and cites spans of the
summer report. Each `SpanHit` carries its `document_id`, its character offsets, and its page and bounding box for a
PDF, so a product can highlight the source.

## Measuring usage

Wrap any call path in `measure_usage()` to get the model calls and their cost, with no tracing backend needed:

```python
from rag_wright.api import measure_usage
with measure_usage() as usage:
    ...  # ingest and ask
print(usage.calls, usage.cost_usd)
```

`usage.by_model` breaks them down per model. Calls without a reported cost (a scanned page's OCR, for example) are
counted in `calls_without_cost`.

## Next

- [Concepts](concepts.md) and [Architecture](architecture.md): the model and the structure.
- [Configuration](configuration.md): every `EngineConfig` field and the model-profile seam.
- [Building a new domain](domain-adaptation/): authoring a pack, building the graph, entity resolution and your own
  capabilities.
- [The agent harness](harness.md): an agent over your domain, with
  [`examples/harness_quickstart.py`](../examples/harness_quickstart.py).
