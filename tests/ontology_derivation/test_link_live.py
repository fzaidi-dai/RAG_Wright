"""OD-6 live: the augment pipeline end to end on all 60 TED notices against the seed (the gold without its held-out
terms) -- Propose (Qwen), Ground, Consolidate and Link (BGE-M3 + Jev) -- scored by the OD-2 eval with its ruler.

Since OD-7a it runs Judge between Consolidate and Link, and since OD-7b Propose reads each unit's seed term sheet
(the held-out terms never reach a prompt: asserted), and since OD-7d a decision model places each new class or
value under its most specific seed parent; recall, duplicates and attachment are printed beside the
agreed go/no-go bars (gated after OD-7).

OD-7f confirms the bars on frozen code with four settings: `OD7F_SALT` (the hold-out's salt, default `od-2`),
`OD7F_HOLD_OUT` (the share held out; `1` holds out every supported term and passes no seed: the derive run),
`OD7F_NOTICES` (default 60; a smoke runs a few) and `OD7F_RUN` (the output folder under `eval_outputs/od6/`).
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

import pytest

from rag_wright.evals.ontology import EVAL_MERGE_AT, gold_terms, match_proposal, score_ontology_proposal
from rag_wright.ontology.derivation import (consolidate_terms, ground_terms, jev_decide, judge_terms, link_terms,
                                           propose_terms, seed_sheets)
from rag_wright.ontology.matching import TermMatcher, jev_judge
from tests.ontology_derivation.procurement import _units, procurement_gold

pytestmark = [pytest.mark.model, pytest.mark.embed]

GOLD = Path(__file__).parent / "gold"
CPV = "http://data.europa.eu/cpv/cpv/"
NS = "http://derived.example/procurement#"
OUT = Path(__file__).resolve().parents[2] / "eval_outputs" / "od6" / os.getenv("OD7F_RUN", "")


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

    gold = procurement_gold(hold_out=float(os.getenv("OD7F_HOLD_OUT", 1 / 3)), salt=os.getenv("OD7F_SALT", "od-2"))
    derive = float(os.getenv("OD7F_HOLD_OUT", 1 / 3)) >= 1  # derive from nothing: every supported term held out
    seed = [] if derive else [t for t in gold_terms(gold) if t.id not in gold.held_out]
    units = _units(int(os.getenv("OD7F_NOTICES", "60")))
    log(f"start: {len(units)} notices, seed {len(seed)} terms, {len(gold.held_out)} held out")

    embedder = BGEM3Embedder()
    embed = lambda texts: embedder.encode_batch(texts)[0]  # noqa: E731
    if seed:  # a derive run has no seed, so Propose reads no sheet
        sheets = seed_sheets(units, seed, embed, k=10, siblings=3)
        held_lines = {f"- {gold.terms[i].labels[0]} (" for i in gold.held_out}
        assert not any(h in s for h in held_lines for s in sheets), "a held-out term reached a prompt"
        log(f"seed sheets: {sum(s.count(chr(10) + '- ') for s in sheets) / len(sheets):.0f} terms per unit, "
            "no held-out term")
    proposed = await propose_terms(units, model="qwen3.8-27b-modal-or", seed=seed, embed=embed)
    kept, dropped = ground_terms(proposed, units)
    seed_labels = {t.label.lower() for t in seed}
    echoes = sum(c.label.lower() in seed_labels for c in kept)
    log(f"propose+ground {len(units)}/{len(units)}: {len(proposed)} proposed, {len(kept)} kept, {len(dropped)} unquoted; "
        f"{echoes} kept candidates reuse a seed label ({time.perf_counter() - started:.0f}s)")
    terms = await consolidate_terms(kept, document_of={u.index: str(u.index) for u in units}, embed=embed,
                                    judge=jev_judge())
    log(f"consolidate: {len(terms)} terms ({time.perf_counter() - started:.0f}s)")
    kept_terms, rejected = await judge_terms(terms)
    retyped = sum(t.kind != next(o.kind for o in terms if o.id == t.id) for t in kept_terms)
    log(f"judge: {len(kept_terms)} kept ({retyped} retyped), {len(rejected)} rejected: "
        f"{[t.label for t in rejected[:15]]} ({time.perf_counter() - started:.0f}s)")
    proposal = await link_terms(kept_terms, seed, namespace=NS, embed=embed, judge=jev_judge(), rejected=rejected,
                                place=jev_decide())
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
    log(f"placement: parents {d['parent_misses']}, top-3 {d['attachment_parent_top3']}, graded "
        f"{d['attachment_graded']}, by relation {d['attachment_by_relation']}")
    log(f"for review {len(d['for_review'])}; attachment errors {d['attachment_errors'][:8]}")
    log(f"done ({time.perf_counter() - started:.0f}s)")
    assert result.gate["seed_untouched"] == 1.0, "nothing is minted in a seed namespace"
    assert result.gate["non_duplicate"] is not None and result.gate["attachment"] is not None
