"""PS-30: PDF parses in worker processes (`IngestionTuning.parse_processes`). A native crash in one parse breaks the
whole process pool; the documents it took down are retried once, each in a worker of its own, so the crashing one
is dead-lettered and its neighbours land. Hermetic: stand-in parse functions, real worker processes."""
from __future__ import annotations

import asyncio

import pytest

from rag_wright.capabilities.parse_pool import ParsePool, ParseWorkerCrashed
from rag_wright.contracts.ingestion import IngestionTuning
from rag_wright.models.profiles import scoped_models


def _parse_all(pool, names):
    async def one(name):
        try:
            return (await pool.parse(name.split(".")[0], name, b"%PDF", cache_dir="/tmp/unused",
                                     include_hidden_sheets=True, tuning=None)).text
        except ParseWorkerCrashed as exc:
            return f"crashed: {exc}"
    async def run_all():
        return await asyncio.wait_for(asyncio.gather(*(one(n) for n in names)), 120)

    try:
        return asyncio.run(run_all())
    finally:
        pool.close()


def test_a_crashing_parse_is_dead_lettered_and_its_neighbours_land():
    pool = ParsePool(2, target="tests.ingestion._parse_pool_targets:crash_on_crash_pdf")
    a, crashed, b = _parse_all(pool, ["a.pdf", "crash.pdf", "b.pdf"])
    assert (a, b) == ("a.pdf", "b.pdf")
    assert crashed.startswith("crashed:") and "crash.pdf" in crashed and "twice" in crashed


def test_the_workspace_models_reach_the_worker():
    pool = ParsePool(1, target="tests.ingestion._parse_pool_targets:echo_vision_model")
    with scoped_models({"vision_ocr": "a-workspace-vision-model"}):
        (seen,) = _parse_all(pool, ["scan.pdf"])
    assert seen == "a-workspace-vision-model"


def test_parse_processes_is_never_negative_and_defaults_to_in_process():
    assert IngestionTuning().parse_processes == 0
    with pytest.raises(ValueError):
        IngestionTuning(parse_processes=-1)


def test_a_judge_a_worker_cannot_receive_is_refused_up_front():
    from rag_wright.api import build_ingestion

    async def extractor(unit, *, source_doc_id):
        return None

    with pytest.raises(ValueError, match="page_judge"):
        build_ingestion(extractor, tuning=IngestionTuning(parse_processes=2, page_judge=lambda p, o, v: True))


@pytest.mark.parse
def test_a_run_with_parse_workers_lands_what_an_in_process_run_lands(tmp_path):
    """Live (docling in the workers): the same PDFs (one with an attached DOCX, one blank) ingested in-process and
    with two parse workers give the same report and the same stored spans."""
    from pathlib import Path

    from rag_wright.api import build_ingestion
    from tests.ingestion.test_builder import _FakeEmbedder, _record_extractor, _ws

    fixtures = Path(__file__).resolve().parents[1] / "fixtures"
    sources = [str(fixtures / "table-bearing-contract.pdf"), str(fixtures / "ingestion" / "parity_blank.pdf"),
               str(fixtures / "ingestion" / "parity_cover_with_attachment.pdf")]

    def run(processes, cache):
        ws = _ws()
        pipe = build_ingestion(_record_extractor, embedder=_FakeEmbedder(), progress=lambda _l: None,
                               tuning=IngestionTuning(parse_processes=processes, document_concurrency=3))
        report = asyncio.run(pipe.aingest(ws, sources, cache_dir=tmp_path / cache))
        spans = sorted((s.span_id, s.text) for s in ws._store.spans.values())
        return [vars(d) for d in report.documents], spans

    assert run(2, "workers") == run(0, "in_process")
