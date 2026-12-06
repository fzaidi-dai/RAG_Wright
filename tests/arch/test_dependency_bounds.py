"""RX-3a: the engine declares the openai major it is tested on.

langchain-openai accepts `openai>=2.45` with no upper bound, so without the engine's own bound a fresh install
resolves openai 3, whose HTTP layer (httpx2) the engine's per-event-loop async client (PS-24,
`models.seam._LoopLocalAsyncClient`, an `httpx.AsyncClient`) does not fit: every model call fails. Found by RX-3,
when the cut reference project resolved fresh. Lift the bound only together with the port to openai 3.
"""
from __future__ import annotations

import tomllib
from pathlib import Path

from packaging.requirements import Requirement

_PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"


def test_the_engine_bounds_openai_below_the_major_it_is_not_tested_on():
    deps = [Requirement(d) for d in tomllib.loads(_PYPROJECT.read_text())["project"]["dependencies"]]
    [openai] = [r for r in deps if r.name == "openai"]
    assert "2.54.0" in openai.specifier  # the version the products have locked
    assert "3.0.0" not in openai.specifier and "3.65.0" not in openai.specifier
