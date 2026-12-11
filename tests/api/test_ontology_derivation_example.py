"""OD-11: the ontology derivation example is a neutral product of its own: it reaches the engine only through
`rag_wright.api`, builds valid units from the quickstart reports, and its review step yields decisions the review
accepts. The live test runs it end to end (ArcadeDB, BGE-M3, a Propose model and Jev)."""
from __future__ import annotations

import ast
import importlib.util
from pathlib import Path

import pytest

_EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "ontology_derivation.py"


def _module():
    spec = importlib.util.spec_from_file_location("ontology_derivation_example", _EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # the run is behind `if __name__ == "__main__"`
    return module


def test_the_example_reaches_the_engine_only_through_the_api():
    tree = ast.parse(_EXAMPLE.read_text(encoding="utf-8"))
    engine = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("rag_wright")}
    engine |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names if a.name.startswith("rag_wright")}
    assert engine == {"rag_wright.api"}


def test_it_builds_a_unit_per_section_with_spans_that_tile_it():
    found, documents = _module().units(_module().REPORTS)
    assert len(found) == len(documents) >= 6 and set(documents) == {"spring_quality_report", "summer_quality_report"}
    for u in found:
        assert u.text == "".join(s.text for s in u.spans) and u.text[u.spans[-1].start:u.spans[-1].end] == u.spans[-1].text


def test_its_review_step_is_one_the_engine_applies():
    from rag_wright.api import OntologyProposal, ProposedTerm, apply_decisions

    ns = _module().NAMESPACE
    proposal = OntologyProposal(namespace=ns, new_terms=[
        ProposedTerm(id=ns + "Batch", kind="class", label="Batch"),
        ProposedTerm(id=ns + "HasVerdict", kind="object_property", label="has verdict")])
    reviewed = apply_decisions(proposal, _module().review(proposal))
    assert [t.label for t in reviewed.new_terms] == ["Batch"] and len(reviewed.decisions) == 2


@pytest.mark.model
@pytest.mark.embed
@pytest.mark.store
async def test_the_example_runs_end_to_end(tmp_path, monkeypatch):
    from rag_wright.pack_sdk import load_kg_schema

    monkeypatch.chdir(tmp_path)  # the example writes its additions to the working directory
    proposal, reviewed, additions = await _module().main(corpus="ragwright_od11_example")
    print(f"[example] {len(proposal.new_terms)} new, {len(reviewed.new_terms)} accepted", flush=True)
    vertices, _ = load_kg_schema(str(additions))
    assert proposal.new_terms and {v.name for v in vertices} >= {"Batch"}, "the DDL's table is a class"
