"""CU-A1: contracts for the CUAD clause-highlighting pipeline (ADR-0029)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from rag_wright.contracts.chunk import BGE_M3_DENSE_DIM
from rag_wright.contracts.span import SpanRecord


def _dense() -> list[float]:
    return [0.0] * BGE_M3_DENSE_DIM


def _span(**kw) -> SpanRecord:
    base = dict(span_id="c:0:h#0", parent_chunk_id="c:0:h", span_index=0, text="x",
                dense_vector=_dense(), sparse_vector={1: 0.5})
    base.update(kw)
    return SpanRecord(**base)


# --- SpanRecord CUAD extension (backward-compatible) ---

def test_span_record_defaults_are_backward_compatible():
    s = _span()  # no CUAD fields set -> ACORD leg unaffected
    assert s.document_id == ""
    assert s.doc_start is None and s.doc_end is None and s.page is None and s.bbox is None


def test_span_record_with_offsets_and_bbox():
    s = _span(document_id="C1", doc_start=100, doc_end=140, page=2, bbox=(1.0, 2.0, 3.0, 4.0))
    assert s.document_id == "C1"
    assert (s.doc_start, s.doc_end) == (100, 140)
    assert s.page == 2 and s.bbox == (1.0, 2.0, 3.0, 4.0)


def test_span_record_rejects_reversed_offsets():
    with pytest.raises(ValidationError):
        _span(doc_start=140, doc_end=100)


def test_span_record_rejects_negative_start_and_zero_page():
    with pytest.raises(ValidationError):
        _span(doc_start=-1)
    with pytest.raises(ValidationError):
        _span(page=0)
