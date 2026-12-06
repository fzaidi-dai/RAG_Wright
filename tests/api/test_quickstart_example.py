"""RX-1 (ADR-0150): the quickstart is a neutral product of its own. It ingests two quality reports through
`build_ingestion` with its own pack and extractor, then answers a question with citations, using only
`rag_wright.api`. The hermetic tests pin its shape; the live test runs it end to end against ArcadeDB, the BGE
embedder and a real model."""
from __future__ import annotations

import ast
import asyncio
import importlib.util
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_EXAMPLE = _ROOT / "examples" / "quickstart.py"


def _module():
    spec = importlib.util.spec_from_file_location("quickstart_example", _EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # the run is behind `if __name__ == "__main__"`, so nothing runs here
    return module


def test_the_quickstart_reaches_the_engine_only_through_the_api():
    tree = ast.parse(_EXAMPLE.read_text(encoding="utf-8"))
    engine = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("rag_wright")}
    engine |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names if a.name.startswith("rag_wright")}
    assert engine == {"rag_wright.api"}


def test_the_quickstart_names_no_reference_pack_and_no_contract_domain():
    words = {w.lower() for n in ast.walk(ast.parse(_EXAMPLE.read_text(encoding="utf-8")))
             for w in ([n.id] if isinstance(n, ast.Name) else [n.attr] if isinstance(n, ast.Attribute)
                       else [a.name for a in n.names] if isinstance(n, ast.ImportFrom) else [])}
    assert not {w for w in words if "reference" in w or "contract" in w or "clause" in w}


def test_its_pack_declares_the_record_type_its_extractor_writes():
    from rag_wright.pack_sdk import load_kg_schema

    module = _module()
    vertices, _edges = load_kg_schema(str(module.PACK_TTL))
    assert module.RECORD_TYPE in {v.name for v in vertices}


def test_its_extractor_writes_one_record_per_unit_citing_the_units_anchor():
    from rag_wright.api import Span, Unit

    anchor = Span(span_id="S-7", parent_chunk_id="C-1", span_index=0, start=0, end=20, text="## Results")
    unit = Unit(index=3, anchor=anchor, spans=[anchor], text="## Results\n\nB-1002 failed at 398.")

    out = asyncio.run(_module().extract(unit, source_doc_id="spring_report"))
    [node] = out.nodes
    assert node.props["span_id"] == "S-7" and node.props["section_id"] == "spring_report:3"
    assert node.props["title"] == "Results"


def test_its_sample_reports_exist_and_carry_the_fact_the_question_asks_about():
    module = _module()
    assert len(module.REPORTS) >= 2 and all(Path(p).exists() for p in module.REPORTS)
    assert any("B-2002" in Path(p).read_text(encoding="utf-8") for p in module.REPORTS)


@pytest.mark.store
@pytest.mark.embed
@pytest.mark.parse
@pytest.mark.model
def test_the_quickstart_runs_and_answers_with_a_citation():
    from dotenv import load_dotenv

    load_dotenv(_ROOT / ".env")
    module = _module()
    ws = None
    try:
        report, records, hits, answer, ws = asyncio.run(module.main(corpus="ragwright_test_quickstart"))
        assert report.failed == 0 and report.succeeded == len(module.REPORTS)
        assert records and all(r["span_id"] for r in records)
        assert not answer.abstained and answer.citations
        assert set(answer.citations) <= {h.span_id for h in hits}  # every citation is a retrieved span
        assert "B-2002" in answer.answer
    finally:
        if ws is not None:
            ws._store.drop()
