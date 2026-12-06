"""PS-30: stand-in parse functions a worker process imports by name (a worker cannot see a test's monkeypatch)."""
from __future__ import annotations

import os

from rag_wright.capabilities.document_parse import SourceDocument
from rag_wright.models.profiles import ModelRole, model_for


def crash_on_crash_pdf(job: dict) -> SourceDocument:
    """Dies like a native pdfium crash on `crash.pdf`; parses anything else to its name."""
    if job["name"] == "crash.pdf":
        os._exit(1)
    return SourceDocument(source_doc_id=job["source_doc_id"], text=job["name"])


def echo_vision_model(job: dict) -> SourceDocument:
    """Returns the vision model the worker resolves, so a test can see the workspace's models crossed over."""
    from rag_wright.capabilities.parse_pool import apply_job_models

    apply_job_models(job)
    return SourceDocument(source_doc_id=job["source_doc_id"], text=model_for(ModelRole.VISION_OCR))
