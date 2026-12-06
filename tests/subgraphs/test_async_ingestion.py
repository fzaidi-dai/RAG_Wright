"""`aparsed_source_document`, the async, wall-clock-bounded twin of `parsed_source_document` (for a hand-built ingest).
Hermetic: the sync parse is monkeypatched. The pack's job model and runner tests are in
`test_async_ingestion_reference_pack.py`."""

from __future__ import annotations

import pytest

from rag_wright.pack_sdk import SourceDocument


# --- aparsed_source_document: the async-bounded twin of parsed_source_document (for a hand-built ingest) --------

async def test_aparsed_source_document_is_the_async_bounded_twin(monkeypatch):
    import rag_wright.capabilities.document_parse as cip

    seen = {}

    def _stub(sid, name, data, *, cache_dir, metadata=None, include_hidden_sheets, tuning):
        seen.update(sid=sid, name=name, data=data, cache_dir=cache_dir, metadata=metadata,
                    hidden=include_hidden_sheets)
        return SourceDocument(source_doc_id=sid, text="parsed", metadata=metadata or {})

    monkeypatch.setattr(cip, "parsed_source_document", _stub)
    sd = await cip.aparsed_source_document("D1", "d.pdf", b"%PDF", cache_dir="/tmp/x", metadata={"a": 1})
    assert isinstance(sd, SourceDocument) and sd.source_doc_id == "D1" and sd.text == "parsed"   # returns SourceDocument
    assert seen == {"sid": "D1", "name": "d.pdf", "data": b"%PDF", "cache_dir": "/tmp/x", "metadata": {"a": 1},
                    "hidden": True}


async def test_aparsed_source_document_is_wall_clock_bounded(monkeypatch):
    import time

    import rag_wright.capabilities.document_parse as cip

    def _slow(sid, name, data, *, cache_dir, metadata=None, include_hidden_sheets=True, tuning=None):
        time.sleep(0.5)  # a hung OCR/VLM escalation
        return SourceDocument(source_doc_id=sid, text="x")

    monkeypatch.setattr(cip, "parsed_source_document", _slow)
    with pytest.raises(TimeoutError):  # the deadline unblocks the caller off-loop
        await cip.aparsed_source_document("D1", "d.pdf", b"x", cache_dir="/tmp/x", deadline_s=0.02)
