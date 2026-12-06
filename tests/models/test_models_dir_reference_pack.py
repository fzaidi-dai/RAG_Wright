"""PS-5 (G20): one models root for every trained classifier -- `RAG_MODELS_DIR`, else the engine checkout's
`data/models` when it exists, else `./data/models` (a product's own copy) -- honoured by every reference-pack loader."""
from __future__ import annotations


import pytest



def test_the_property_fleet_loads_from_the_models_root(monkeypatch, tmp_path):
    from rag_wright.packs.contracts.spans.dim_classifier import load_dim_registry

    monkeypatch.setenv("RAG_MODELS_DIR", str(tmp_path))
    with pytest.raises(FileNotFoundError, match=str(tmp_path)):
        load_dim_registry()


def test_the_clause_classifier_loads_from_the_models_root(monkeypatch, tmp_path):
    from rag_wright.packs.contracts.spans.clause_function_classifier import production_setfit_clause_classifier

    monkeypatch.delenv("RAG_SETFIT_CLAUSE_DIR", raising=False)
    monkeypatch.setenv("RAG_MODELS_DIR", str(tmp_path))
    with pytest.raises(FileNotFoundError, match=str(tmp_path / "setfit_clause")):
        production_setfit_clause_classifier()


def test_the_clause_specific_override_still_wins(monkeypatch, tmp_path):
    from rag_wright.packs.contracts.spans.clause_function_classifier import production_setfit_clause_classifier

    monkeypatch.setenv("RAG_MODELS_DIR", str(tmp_path / "root"))
    monkeypatch.setenv("RAG_SETFIT_CLAUSE_DIR", str(tmp_path / "clause"))
    with pytest.raises(FileNotFoundError, match=str(tmp_path / "clause")):
        production_setfit_clause_classifier()


def test_the_query_classifier_loads_from_the_models_root(monkeypatch, tmp_path):
    from rag_wright.packs.contracts.spans import legalbert_classifier

    seen = {}
    monkeypatch.delenv("STACK_URL", raising=False)
    monkeypatch.setenv("RAG_MODELS_DIR", str(tmp_path))
    monkeypatch.setattr(legalbert_classifier.LegalBertFunctionClassifier, "load",
                        classmethod(lambda cls, path, **kw: seen.setdefault("path", path)))
    legalbert_classifier.query_classifier()
    assert seen["path"] == tmp_path / "legalbert_function"
