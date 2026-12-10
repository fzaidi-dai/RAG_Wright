"""OD-6 live: the augment pipeline end to end on all 60 TED notices against the seed (the gold without its held-out
terms) -- Propose (Qwen), Ground, Consolidate and Link (BGE-M3 + Jev) -- scored by the OD-2 eval with its ruler.

OD-6 verifies the duplicate rate and attachment on the hold-out split. Judge (OD-7) is not built yet, so recall and
the terms left for review are early signals, printed beside the agreed bars, not gated here.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest

from rag_wright.evals.ontology import EVAL_MERGE_AT, gold_terms, match_proposal, score_ontology_proposal
from rag_wright.ontology.derivation import consolidate_terms, ground_terms, link_terms, propose_terms
from rag_wright.ontology.matching import TermMatcher, jev_judge
from tests.ontology_derivation.procurement import _units, procurement_gold

pytestmark = [pytest.mark.model, pytest.mark.embed]

GOLD = Path(__file__).parent / "gold"
CPV = "http://data.europa.eu/cpv/cpv/"
NS = "http://derived.example/procurement#"
OUT = Path(__file__).resolve().parents[2] / "eval_outputs" / "od6"


def log(message: str) -> None:
    print(f"[live] {message}", flush=True)


async def test_THE_AUGMENT_PIPELINE_ON_SIXTY_NOTICES() -> None:
    from dotenv import load_dotenv

    from rag_wright.api import engine_capabilities, measure_usage, register_capability

    load_dotenv()
    register_capability(next(c for c in engine_capabilities() if c.slug == "jev_decision"))
    started = time.perf_counter()
    with measure_usage() as spent:
        beat = asyncio.create_task(_heartbeat(spent, started))
        try:
            await _run(started)
        finally:
            beat.cancel()
        log("calls by model: " + ", ".join(f"{m} {u.calls} (${u.cost_usd:.3f})" for m, u in spent.by_model.items()))


async def _heartbeat(spent, started: float) -> None:
    """Every 30 s: model calls so far, per model (the stages are single awaits, so this is the X/N)."""
    while True:
        await asyncio.sleep(30)
        log(f"[alive] {time.perf_counter() - started:.0f}s: " +
            (", ".join(f"{m} {u.calls}" for m, u in spent.by_model.items()) or "no model calls yet"))


async def _run(started: float) -> None:
    from rag_wright.capabilities.embedding import BGEM3Embedder

    gold = procurement_gold()
    seed = [t for t in gold_terms(gold) if t.id not in gold.held_out]
    units = _units(60)
    log(f"start: {len(units)} notices, seed {len(seed)} terms, {len(gold.held_out)} held out")

    proposed = await propose_terms(units, model="qwen3.8-27b-modal-or")
    kept, dropped = ground_terms(proposed, units)
    log(f"propose+ground 60/60: {len(proposed)} proposed, {len(kept)} kept, {len(dropped)} unquoted "
        f"({time.perf_counter() - started:.0f}s)")
    embedder = BGEM3Embedder()
    embed = lambda texts: embedder.encode_batch(texts)[0]  # noqa: E731
    terms = await consolidate_terms(kept, document_of={u.index: str(u.index) for u in units}, embed=embed,
                                    judge=jev_judge())
    log(f"consolidate: {len(terms)} terms ({time.perf_counter() - started:.0f}s)")
    proposal = await link_terms(terms, seed, namespace=NS, embed=embed, judge=jev_judge())
    log(f"link: {len(proposal.new_terms)} new, {len(proposal.covered)} covered, {len(proposal.conflicts)} "
        f"conflicts, {len(proposal.uncertain)} uncertain ({time.perf_counter() - started:.0f}s)")
    ruler = TermMatcher(gold_terms(gold), embed=embed, judge=jev_judge(), merge_at=EVAL_MERGE_AT)
    matches = await match_proposal(gold, proposal, ruler)
    result = score_ontology_proposal(gold, proposal, matches=matches, recall=0.75, non_duplicate=0.90,
                                     attachment=0.70)
    OUT.mkdir(parents=True, exist_ok=True)  # every stage's output, for tracing a miss to the stage that lost it
    dump = {"candidates.json": [c.model_dump() for c in kept], "terms.json": [t.model_dump() for t in terms],
            "proposal.json": proposal.model_dump(), "matches.json": matches, "held_out.json": sorted(gold.held_out),
            "score.json": result.model_dump()}
    for name, data in dump.items():
        (OUT / name).write_text(json.dumps(data, indent=1, default=str))
    log(f"stages written to {OUT}")
    d = result.diagnostics
    log(f"score: {json.dumps({k: round(v, 3) if v is not None else None for k, v in result.gate.items()})}")
    log(f"bars: recall >= 0.75, non_duplicate >= 0.90, attachment >= 0.70 (ruler ceiling ~0.88); "
        f"recall by kind {d['recall_by_kind']}")
    log(f"duplicates {len(d['duplicates'])}: {d['duplicates'][:8]}")
    log(f"missed {len(d['missed'])}: {d['missed'][:12]}")
    log(f"for review {len(d['for_review'])}; attachment errors {d['attachment_errors'][:5]}")
    log(f"done ({time.perf_counter() - started:.0f}s)")
    assert result.gate["seed_untouched"] == 1.0, "nothing is minted in a seed namespace"
    assert result.gate["non_duplicate"] is not None and result.gate["attachment"] is not None
