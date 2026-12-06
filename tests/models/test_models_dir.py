"""PS-5 (G20): one models root for every trained classifier -- `RAG_MODELS_DIR`, else the engine checkout's
`data/models` when it exists, else `./data/models` (a product's own copy). The pack loaders that honour it are tested
in the reference project (RX-2, ADR-0150)."""
from __future__ import annotations

from pathlib import Path

from rag_wright.models import weights
from rag_wright.models.weights import models_dir


def test_the_env_var_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("RAG_MODELS_DIR", str(tmp_path))
    assert models_dir() == tmp_path


def test_the_engine_checkout_is_the_default_when_it_has_models(monkeypatch, tmp_path):
    monkeypatch.delenv("RAG_MODELS_DIR", raising=False)
    (tmp_path / "data" / "models").mkdir(parents=True)
    monkeypatch.setattr(weights, "_CHECKOUT", tmp_path)
    assert models_dir() == tmp_path / "data" / "models"


def test_an_installed_engine_falls_back_to_the_working_directory(monkeypatch, tmp_path):
    monkeypatch.delenv("RAG_MODELS_DIR", raising=False)
    monkeypatch.setattr(weights, "_CHECKOUT", tmp_path / "site-packages")  # no data/models next to the package
    monkeypatch.chdir(tmp_path)
    assert models_dir() == Path("data") / "models"
