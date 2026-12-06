"""GR-10a (engine-slimming): a name a product already uses is on its public tier, and the generated reference carries
no task ids. `build_capability_mcp` is how a product serves a capability over MCP and the harness's preflight
`report` is what an eval runner calls; each was reachable only through a private module. `ModelCallTimeout`, raised
to a product's code, was already on `rag_wright.pack_sdk` (a name is on one tier only). Task ids (PS-46, HD-10, ING-8d...) are the engine team's bookkeeping: a product reading the
API reference cannot follow them, and the ADRs carry the history."""
from __future__ import annotations

import re
from pathlib import Path

import rag_wright.api as api
import rag_wright.harness as harness
import rag_wright.pack_sdk as pack_sdk

_ROOT = Path(__file__).resolve().parents[2]
_TASK_ID = re.compile(r"\b(?:PS|HD|ING|EP|EV|LGI|DD|CU|CLS|DEON|PREP|MD|GR|RX)-\d+[a-z]?\b")
_GENERATED = [_ROOT / "docs" / "api" / "README.md", _ROOT / "docs" / "api" / "pack_sdk.md",
              _ROOT / "docs" / "api" / "harness.md", _ROOT / "docs" / "harness.md"]


def test_names_a_product_already_uses_are_public():
    from rag_wright.api.mcp import build_capability_mcp
    from rag_wright.harness.preflight import report
    from rag_wright.models.seam import ModelCallTimeout

    assert "ModelCallTimeout" in pack_sdk.__all__ and pack_sdk.ModelCallTimeout is ModelCallTimeout
    assert "build_capability_mcp" in api.__all__ and api.build_capability_mcp is build_capability_mcp
    assert "report" in harness.__all__ and harness.report is report


def test_the_generated_reference_carries_no_task_ids():
    found = {p.relative_to(_ROOT).as_posix(): sorted(set(_TASK_ID.findall(p.read_text(encoding="utf-8"))))
             for p in _GENERATED if p.exists()}
    assert {k: v for k, v in found.items() if v} == {}
