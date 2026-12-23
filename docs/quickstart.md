# Quickstart

Open a workspace, ingest two documents and get an answer with citations, all through `rag_wright.api`. The runnable
source is [`examples/quickstart.py`](../examples/quickstart.py); its pack and documents are in
[`examples/quickstart_data/`](../examples/quickstart_data/). The example domain is a textile mill's quality reports,
which say which production batches passed a tensile test.

You need ArcadeDB running and a model provider, set in a `.env` at the repo root ([Installation](installation.md)).
Then:

```sh
uv run python examples/quickstart.py
```

## What a product brings

The engine does parsing, chunking, embedding, the graph and search. A product brings a pack, an extractor and its
documents.

### 1. The pack

The record types of the domain, in Turtle:

```turtle
@prefix eng: <https://ragwright.local/ontology/engine#> .
@prefix qa:  <https://example.org/quality-reports#> .

qa:ReportSectionNode a eng:KgVertexType ; eng:vertexName "ReportSection" ;
    eng:kgProperty "section_id:STRING", "title:STRING", "span_id:STRING", "confidence:STRING" ;
    eng:uniqueIndexOn "section_id" .
```

### 2. The extractor

The engine groups each document into units (a section here) and calls the extractor once per unit. Each record
carries the `span_id` of its source text, so every fact in the graph is cited.

```python
from rag_wright.api import KgNode, UnitExtraction

async def extract(unit, *, source_doc_id):
    title = unit.text.strip().splitlines()[0].lstrip("#").strip()[:200]
    return UnitExtraction(nodes=[KgNode("ReportSection", "section_id", {
        "section_id": f"{source_doc_id}:{unit.index}", "title": title,
        "span_id": unit.anchor.span_id, "confidence": "EXTRACTED"})])
```

A real extractor uses a rule, a classifier or a model
([building an ingestion capability](../src/rag_wright/.agents/skills/building-an-ingestion-capability/SKILL.md)).

## The run

### 3. Open a workspace

`corpus` names the database; `reset=True` starts it fresh. The pack's types are created next to the engine's own.

```python
from rag_wright.api import EngineConfig, StoreConfig, open_workspace

config = EngineConfig(
    store=StoreConfig(host="localhost", port="2480", user="root", password="<DEV_PASSWORD>"),
    pack="examples/quickstart_data/pack.ttl")
ws = open_workspace(config, corpus="quickstart_demo", reset=True)
```

### 4. Ingest and read the records

```python
from rag_wright.api import IngestSource, build_ingestion, kg_read

REPORTS = ["examples/quickstart_data/spring_quality_report.md", "examples/quickstart_data/summer_quality_report.md"]

report = await build_ingestion(extract).aingest(ws, [IngestSource(path=p) for p in REPORTS],
                                                cache_dir="data/cache/quickstart")
print(report.succeeded, "ingested,", report.failed, "failed")
records = kg_read(ws, "ReportSection", fields=["section_id", "title", "span_id"])
```

`report.documents` holds one `DocumentReport` per document.

### 5. Ask

`aspan_search` runs hybrid search over the ingested spans. `agenerate_answer` answers from that evidence and cites
the spans it used, or abstains when the evidence does not support an answer.

```python
from rag_wright.api import EvidenceItem, agenerate_answer, aspan_search

question = "Which batch failed its tensile test, and what happens to it now?"
hits = await aspan_search(ws, question, k=6)
answer = await agenerate_answer(question, [EvidenceItem(chunk_id=h.span_id, text=h.text) for h in hits], ws=ws)
print(answer.answer, answer.citations)
```

The answer names batch B-2002, says it is held and retested, and cites the summer report. Each `SpanHit` carries its
`document_id` and offsets (and page and bounding box for a PDF), so a product can highlight the source.

## Measuring usage

`measure_usage()` counts model calls and their cost, with no tracing backend:

```python
from rag_wright.api import measure_usage
with measure_usage() as usage:
    ...  # ingest and ask
print(usage.calls, usage.cost_usd)
```

## Next

[Concepts](concepts.md), [Configuration](configuration.md), the [domain-adaptation guide](domain-adaptation/), and
[the agent harness](harness.md) with [`examples/harness_quickstart.py`](../examples/harness_quickstart.py), workers that
move up to a stronger model with [`examples/worker_patterns.py`](../examples/worker_patterns.py), and a
product's agent as a capability with [`examples/agent_quickstart.py`](../examples/agent_quickstart.py).
