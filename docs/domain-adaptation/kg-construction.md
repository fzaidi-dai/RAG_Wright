# KG construction (ingestion)

Ingestion turns documents into the record graph, the optional entity graph and the hybrid retrieval index, all in one
ArcadeDB database. The engine owns the pipeline, `build_ingestion` (ADR-0124); your domain supplies an `extractor`
and any hook it wants to replace. The step-by-step playbook is the `building-an-ingestion-capability` skill.

```python
from rag_wright.api import IngestSource, build_ingestion

pipeline = build_ingestion(
    extractor,                 # required: Unit -> UnitExtraction (your typed records)
    segmenter=None,            # default: layout spans (headings, paragraphs, list items, table rows, sentences)
    span_tagger=None,          # default: no soft tags
    unit_grouper=None,         # default: a heading owns its content; a table is one unit, or one per row
    boundary_decider=None,     # default: an uncertain boundary does not split
    unit_representative=None,  # default: a unit is labelled and cited by its first member
    writer=None,               # default: kg_write(..., ensure_edges=True)
    document_hook=None,        # async (ws, source_document, chunks), once per document after its records
    tuning=None,               # IngestionTuning; else EngineConfig.options.ingest.tuning; else defaults
    embedder=None,             # default: the workspace's embedder
    chunk_discoverer=None,     # default: structural chunking; default_chunk_discoverer(guidance=...) adds wording
)
report = await pipeline.aingest(ws, ["a.pdf", IngestSource(path="b.xlsx", table_mode="record")], cache_dir="cache/")
```

A hook replaces the default for every document. To change the default in a few places, call it and adjust: the
default segmenter is `rag_wright.pack_sdk.segment_layout(chunk_id, text, layout)`.

## The stages

Per document: **parse** (PDF with tiered OCR, DOCX, HTML, Markdown, text, XLSX, XLSM, CSV; content-hash cached) →
**chunk** (cached) → **segment** into spans, the citable unit, one per table row, plus optional tags → **index**
(embed each span, dense and sparse) → **group** spans into units → **extract** records per unit → **write** →
`document_hook` → a `Document` node. Files embedded in an Office document or attached to a PDF run the same pipeline
as child documents (`EmbeddedIn`, `AttachedTo`). Hidden spreadsheet sheets are included unless
`IngestSource(include_hidden_sheets=False)`. Documents and units run concurrently
(`IngestionTuning.document_concurrency`, `extract_concurrency`), with `[ingest] i/N` progress lines.

A unit holding exactly one data row of a table carries it as `Unit.table_row`; `table_rows(source_document)` returns
every table's rows as exact cells (`TableRow`), whole even when a table spans chunks.

## What the engine checks

Every hook's output is checked, and the checks are exported so you can test your hooks:

- `check_tiling`: spans tile the chunk text in order, byte for byte, `span_id = <chunk_id>#<index>`.
- `check_units`: units use known spans, each at most once, in document order. Dropping a span is allowed.
- `check_extraction`: a node or edge with a `span_id` cites a span of its unit; `confidence` is `EXTRACTED`,
  `INFERRED` or `AMBIGUOUS`; a non-empty extraction cites at least once. Nodes without a `span_id` are shared
  vocabulary.

A unit that raises or fails a check is recorded and skipped; a document that fails is dead-lettered; the run goes on.

## Tuning and sources

- **`IngestionTuning`**: the unit cap (`max_unit_chars`, 6,000), the fragment floor, the database-table rule
  (`RecordTableRule`), the rule linking embedded files to rows (`IdentifierRule`), the two concurrency limits, and
  `page_judge`: an optional `(page, ocr_text, vlm_text) -> bool` that replaces the engine's verdict on each scanned
  page the vision model re-read (ADR-0155). Without it a page is readable when the two reads agree, else by a
  common-word rate.
- **`IngestSource`**: `path` or in-memory `data` plus `name`; `doc_id` (default from the file name,
  `Report v3.xlsm` → `Report_v3_xlsm`); `table_mode` (`auto`, `record`, `block`); `include_hidden_sheets`; and
  `metadata`, your own fields written onto the `Document` node (keys may not shadow `doc_id`, `parent_doc_id`,
  `filename`, `media_type`, `sha256`). Filter with `kg_read(ws, "Document", where={...})` and pass the matching ids
  to a query's document scope; change them with `kg_update`.

## Checking on your own samples

`evaluate_ingestion(sources, cache_dir=..., tuning=..., ...)` runs parse, deterministic chunking, segmenting and
grouping (no model, no store) and reports `passed`, `failures` and `warnings` (what a person should check, such as a
plain table that may continue past a blank row). Use it to set `IngestionTuning`. With your `span_tagger`,
optional `unit_representative` and `unit_labels` (per file, snippets each found in one unit, with the expected label,
`""` for none) it measures labelling: `labels.accuracy`, per-label results and confusions.

```python
from rag_wright.api import evaluate_ingestion

gold = {"spec_sheet.pdf": [{"text": "knitted on a 30-inch machine", "label": "construction"},
                           {"text": "Customer: Northwind Apparel", "label": ""}]}
result = evaluate_ingestion(samples, cache_dir="cache/", span_tagger=my_tagger, unit_labels=gold)
print(result.passed, result.labels.accuracy)
```

Inside a running event loop (a web backend) use `aevaluate_ingestion`, which takes the same arguments plus
`progress`; `to_dict()` gives a JSON-ready result. Running it as a background job is the product's choice.

## The report

`aingest` returns an `IngestionReport` (`succeeded`, `failed`, `documents`). Each `DocumentReport` has the counts
(`chunks`, `spans`, `units`, `records`), `extraction_failures`, `span_failures`, `dead_letter`,
`skipped_hidden_sheets`, `embedded_skipped`, `children`, `links`, `unmapped_links`, `unreached_table_rows` (record
table rows that produced no record) and `ocr_unreadable_pages` (pages whose text the scan gate still distrusts;
their vision text is kept unless your `page_judge` rejects it). Nothing is skipped silently.

## Identifiers and provenance

- `chunk_id` = `<source_doc_id>:<chunk_index>:<sha256 of content>`; `span_id` = `<chunk_id>#<span_index>`;
  `entity_id` = the canonical registry id ([Entity resolution](entity-resolution.md)); an embedded child's id is
  `<parent_id>.emb.<sha12>`. These ids join the index and the graph; changing a scheme is an ask-first change.
- Every fact cites its document and span and carries a `ConfidenceTag`; no claim is emitted without a citation.

## Re-ingesting

Parse and chunk are cached; spans, records and `Document` nodes are upserted by key; the default writer keeps one
edge per type and endpoints (a custom `writer` gets the same with `kg_write(ws, nodes, edges, ensure_edges=True)`).
Extraction and the boundary decider run again ([G6](_engine-gaps.md)); cache inside your extractor if it is
expensive. A re-ingest does not remove records a document no longer yields. A `writer` returns the number of records
written, or `None` to let the engine count them.

To let other capabilities invoke your ingestion by name, wrap it as a `subgraph` capability
([Authoring capabilities](authoring-capabilities.md)).
