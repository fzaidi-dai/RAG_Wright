"""Issue 0032: the generic `to_span_record` carries a span's page provenance onto its `SpanRecord`.

Hermetic and deterministic (no model). The pack segmenter's own tests (tiling, tables, furniture, provision
boundaries) are in the reference project (RX-2, ADR-0150).
"""

from __future__ import annotations

from rag_wright.contracts.chunk import BGE_M3_DENSE_DIM
from rag_wright.contracts.ingestion import Span
from rag_wright.pack_sdk import to_span_record


# --- issue 0032: to_span_record carries page provenance from the Span ------------------------------

def test_to_span_record_carries_pages_and_bbox_from_op():
    op = Span(span_id="docA:0:h#0", parent_chunk_id="docA:0:h", span_index=0,
              start=0, end=12, text="A clause .", pages=[7, 8], bbox=(1.0, 2.0, 3.0, 4.0))
    rec = to_span_record(op, document_id="docA", chunk_doc_start=100,
                         dense_vector=[0.0] * BGE_M3_DENSE_DIM, sparse_vector={1: 1.0})
    assert rec.pages == [7, 8]
    assert rec.page == 7  # FIRST page mirrors into the singular highlight field
    assert rec.bbox == (1.0, 2.0, 3.0, 4.0)
    assert rec.doc_start == 100 and rec.doc_end == 112  # offsets unchanged


def test_to_span_record_no_pages_leaves_page_none():
    op = Span(span_id="docA:0:h#0", parent_chunk_id="docA:0:h", span_index=0,
              start=0, end=5, text="clause")
    rec = to_span_record(op, document_id="docA", chunk_doc_start=0,
                         dense_vector=[0.0] * BGE_M3_DENSE_DIM, sparse_vector={1: 1.0})
    assert rec.pages == [] and rec.page is None and rec.bbox is None  # text-only leg: no provenance
