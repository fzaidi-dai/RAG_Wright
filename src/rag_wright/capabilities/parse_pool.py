"""PDF parses in worker processes (`IngestionTuning.parse_processes`, ADR-0158).

In one process, PDF parses run one at a time behind the pdfium lock (ADR-0138), and a native crash in pdfium ends
the whole ingest. A worker process has its own pdfium and docling models, so PDFs parse side by side, and a crash
ends only that worker. A crash breaks the whole process pool, though, and every parse in flight with it: each
document it took down is retried once in a worker of its own, so the one that crashes again fails alone
(`ParseWorkerCrashed`, which dead-letters it) and its neighbours land.

Workers are spawned, never forked (a fork of a process that has loaded torch or Metal is not safe). A worker cannot
see the parent's context, so a job carries the workspace's resolved models and the vision model's registered
profile. The parse writes the same cache an in-process parse writes.
"""
from __future__ import annotations

import asyncio
import importlib
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from typing import Any, Optional

from rag_wright.capabilities.document_parse import INGEST_PARSE_DEADLINE_S, SourceDocument

_DEFAULT_TARGET = "rag_wright.capabilities.parse_pool:parse_job"


class ParseWorkerCrashed(RuntimeError):
    """A document's parse ended its worker process twice: once in the shared pool, once in a worker of its own."""


def apply_job_models(job: dict) -> None:
    """Inside a worker: register the vision model's profile and resolve roles through the job's models, as the
    parent did (its context and its registered profiles do not cross the process boundary)."""
    from rag_wright.models.profiles import _SCOPED_MODELS, register_model_profile

    if job.get("vision_profile") is not None:
        register_model_profile(job["vision_profile"])
    _SCOPED_MODELS.set(job.get("models") or None)


def parse_job(job: dict) -> SourceDocument:
    """The worker's parse: the in-process parse, run with the parent's models."""
    from rag_wright.capabilities.document_parse import parsed_source_document

    apply_job_models(job)
    return parsed_source_document(job["source_doc_id"], job["name"], job["data"], cache_dir=job["cache_dir"],
                                  include_hidden_sheets=job["include_hidden_sheets"], tuning=job["tuning"])


def _run(target: str, job: dict) -> SourceDocument:
    module, attr = target.split(":")
    return getattr(importlib.import_module(module), attr)(job)


def _job(source_doc_id: str, name: str, data: bytes, *, cache_dir: Any, include_hidden_sheets: bool,
         tuning: Any) -> dict:
    from rag_wright.models.profiles import _SCOPED_MODELS, PROFILES, ModelRole, model_for

    vision = model_for(ModelRole.VISION_OCR)
    return {"source_doc_id": source_doc_id, "name": name, "data": data, "cache_dir": str(cache_dir),
            "include_hidden_sheets": include_hidden_sheets, "tuning": tuning,
            "models": dict(_SCOPED_MODELS.get() or {}), "vision_profile": PROFILES.get(vision)}


class ParsePool:
    """`processes` spawned workers for PDF parses, for one ingest run; `close()` when the run ends."""

    def __init__(self, processes: int, *, target: str = _DEFAULT_TARGET,
                 deadline_s: float = INGEST_PARSE_DEADLINE_S) -> None:
        self._processes, self._target, self._deadline_s = processes, target, deadline_s
        self._pool: Optional[ProcessPoolExecutor] = None

    def _shared(self) -> ProcessPoolExecutor:
        if self._pool is None:
            self._pool = _executor(self._processes)
        return self._pool

    async def _submit(self, pool: ProcessPoolExecutor, job: dict) -> SourceDocument:
        async with asyncio.timeout(self._deadline_s):
            return await asyncio.wrap_future(pool.submit(_run, self._target, job))

    async def parse(self, source_doc_id: str, name: str, data: bytes, *, cache_dir: Any, include_hidden_sheets: bool,
                    tuning: Any) -> SourceDocument:
        """Parse one document in a worker. A broken pool is replaced for the documents after this one, and this
        document is retried once in a worker of its own; a second crash raises `ParseWorkerCrashed`."""
        job = _job(source_doc_id, name, data, cache_dir=cache_dir, include_hidden_sheets=include_hidden_sheets,
                   tuning=tuning)
        pool = self._shared()
        try:
            return await self._submit(pool, job)
        except BrokenProcessPool:
            if self._pool is pool:  # the first document to see the break replaces the shared pool
                self._pool = None
                pool.shutdown(wait=False, cancel_futures=True)
        alone = _executor(1)
        try:
            return await self._submit(alone, job)
        except BrokenProcessPool as exc:
            raise ParseWorkerCrashed(f"the parse of {name!r} ended its worker process twice") from exc
        finally:
            alone.shutdown(wait=False, cancel_futures=True)

    def close(self) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None


def _executor(processes: int) -> ProcessPoolExecutor:
    return ProcessPoolExecutor(max_workers=processes, mp_context=multiprocessing.get_context("spawn"))
