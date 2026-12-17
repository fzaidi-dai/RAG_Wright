"""RX-3a, lifted by the openai 3 task: the engine declares the openai majors it is tested on.

langchain-openai accepts openai with no upper bound (1.8 and later), so without the engine's own bound a fresh install
resolves whatever major is newest. openai 3 moved its HTTP layer to httpx2; the engine's per-event-loop async client
(PS-24, `models.seam._LoopLocalAsyncClient`) subclasses openai's own default client, so it fits both 2 and 3
(`tests/models/test_seam_event_loops.py`, run on each). A major not yet tested stays out.
"""
from __future__ import annotations

import tomllib
from pathlib import Path

from packaging.requirements import Requirement

_PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"


def test_the_engine_allows_the_openai_majors_it_is_tested_on_and_no_other():
    deps = [Requirement(d) for d in tomllib.loads(_PYPROJECT.read_text())["project"]["dependencies"]]
    [openai] = [r for r in deps if r.name == "openai"]
    assert "2.54.0" in openai.specifier  # the version the products have locked
    assert "3.0.0" in openai.specifier and "3.71.0" in openai.specifier
    assert "4.0.0" not in openai.specifier


def test_THE_APPS_EXTRA_BOUNDS_PREFAB_TO_THE_RANGE_IT_IS_TESTED_ON() -> None:
    """MA-1 (ADR-0164): prefab-ui is 0.x and released often; FastMCP leaves it unbounded."""
    extras = tomllib.loads(_PYPROJECT.read_text())["project"]["optional-dependencies"]
    [prefab] = [r for r in map(Requirement, extras["apps"]) if r.name == "prefab-ui"]
    assert "0.22.0" in prefab.specifier and "0.23.0" not in prefab.specifier
