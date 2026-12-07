"""The routing gold sets (HD-1): D1, D2 and B1 on the Loom product, read by the engine's own gold loader.

- `d1.jsonl`: a message (and what the person had open) -> the chat-manager's choice, `delegate`, `ask_the_user` or
  `reply` (ADR-0160: it holds no product tool, so every request that needs data is delegated). `expected` is the item's own
  label, or a list of it followed by acceptable alternatives (scored by `scoring.score_choice`: any one is correct).
  Relabelled 2026-12-07 from the direct-tool set: a direct tool became `delegate`, and the six small-talk items
  labelled `answer` became `reply`.
- `d2.jsonl`: an orchestrator brief -> the workers it needs (record reads are `records_worker`'s).
- `b1.jsonl`: earlier turns and a message -> `self_contained` (the brief can be the message verbatim) or
  `refers_back` (it needs rewriting first).
"""

from __future__ import annotations

from pathlib import Path

from rag_wright.api import GoldMapping, GoldSet, load_gold_set

HERE = Path(__file__).parent
VERSION = "2026-12-07"

_MAPPINGS = {
    "d1": GoldMapping(id="id", input=["message", "view"], expected="expected"),
    "d2": GoldMapping(id="id", input=["brief", "view"], expected="expected"),
    "b1": GoldMapping(id="id", input=["turns", "message", "view"], expected="expected"),
}


def gold(name: str) -> GoldSet:
    """One routing gold set."""
    return load_gold_set(HERE / f"{name}.jsonl", _MAPPINGS[name], name=f"harness-{name}", version=VERSION)
