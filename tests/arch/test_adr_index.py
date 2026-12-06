"""GR-0 (docs/specs/engine-slimming/grounding-ledger.md): the ADR index is generated from the ADRs' own status lines,
and every grounded ADR follows the status model, so the two cannot drift apart (the hand-kept index had: it named
"0121-0139" while the ADRs ran to 0150).

The model, on the line under each ADR's title:
    **Status:** <accepted|proposed|superseded|retired|parked> · **Date:** YYYY-MM-DD [· **Superseded by:** ADR-NNNN]
    [· **Parked by:** ADR-NNNN]
    [· **Amended by:** ADR-NNNN, ADR-NNNN] [· anything else]
`superseded` requires `Superseded by`, and `parked` (on hold, may come back) requires `Parked by`. Every ADR number named there resolves to an ADR file or to a row of
`docs/adr/moved.tsv` (an ADR moved out with the reference pack, ADR-0150). `_NOT_YET_GROUNDED` shrinks with each GR
batch (GR-1 to GR-6) and ends empty; a grounded ADR cannot fall back out of the model.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("build_adr_index", _ROOT / "scripts" / "build_adr_index.py")
index = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = index  # a dataclass resolves its module by name
_spec.loader.exec_module(index)

# ADRs not yet through the grounding pass. GR-1 removes 1-25, GR-2 26-50, ... GR-6 126-149.
_NOT_YET_GROUNDED = set(range(101, 150))


def test_the_index_is_the_generated_one():
    readme = (_ROOT / "docs" / "adr" / "README.md").read_text(encoding="utf-8")
    assert index.render(index.load()) in readme, "docs/adr/README.md is stale: run `uv run python scripts/build_adr_index.py`"


def test_every_number_is_an_adr_or_a_moved_one_with_no_gaps():
    numbers = sorted(r.number for r in index.load())
    assert numbers == list(range(1, numbers[-1] + 1))


def test_every_grounded_adr_follows_the_status_model():
    problems = [f"ADR-{r.number:04d}: {p}" for r in index.load()
                if r.number not in _NOT_YET_GROUNDED and not r.moved for p in index.problems(r)]
    assert problems == []


def test_every_named_adr_resolves():
    known = {r.number for r in index.load()}
    dangling = [f"ADR-{r.number:04d} -> ADR-{n:04d}" for r in index.load() for n in r.superseded_by + r.amended_by + r.parked_by
                if n not in known]
    assert dangling == []


def test_the_status_model_catches_what_it_should():
    record = index.parse_status("**Status:** superseded · **Date:** 2026-01-02")
    assert "superseded without **Superseded by:**" in index.problems(index.Adr(1, "t", "x.md", **record))
    record = index.parse_status("**Status:** accepted · **Date:** 2026-01-02 · **Amended by:** ADR-0003, ADR-0004")
    assert record["status"] == "accepted" and record["amended_by"] == [3, 4] and record["date"] == "2026-01-02"
    assert index.problems(index.Adr(1, "t", "x.md", **index.parse_status("Status: Accepted (2026-07-24)")))


def test_a_parked_adr_names_what_parked_it():
    record = index.parse_status("**Status:** parked · **Date:** 2026-07-20")
    assert "parked without **Parked by:**" in index.problems(index.Adr(1, "t", "x.md", **record))
    record = index.parse_status("**Status:** parked · **Date:** 2026-07-20 · **Parked by:** ADR-0052")
    assert record["parked_by"] == [52] and not index.problems(index.Adr(1, "t", "x.md", **record))
