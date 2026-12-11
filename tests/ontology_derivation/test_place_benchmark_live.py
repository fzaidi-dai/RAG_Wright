"""OD-7d live: the placement benchmark. 150 seed classes and values that have a seed parent, each left out of the seed
in turn; its parent chosen three ways (the nearest seed concept, the first candidate the judge calls broader, and
`place_terms`), scored exact, top-3 (placement), graded (Wu & Palmer) and how each miss misses, with the candidate hit
rate. Jev only, no Qwen (about 300 calls). A steady n beside the 60-notice gate, where only a few parents are scored.
"""

from __future__ import annotations

import asyncio
import json
import random
from collections import Counter
from pathlib import Path

import pytest

from rag_wright.contracts.ontology_derivation import ConsolidatedTerm
from rag_wright.evals.ontology import _miss, _wup, gold_terms
from rag_wright.ontology.derivation import _with_parent, jev_decide, place_terms
from rag_wright.ontology.matching import TermMatcher, Wording, jev_judge
from tests.ontology_derivation.procurement import procurement_gold

pytestmark = [pytest.mark.model, pytest.mark.embed]

OUT = Path(__file__).resolve().parents[2] / "eval_outputs" / "od6"
METHODS = ("nearest", "broader", "place")


def log(message: str) -> None:
    print(f"[bench] {message}", flush=True)


async def test_PLACEMENT_ON_LEFT_OUT_SEED_TERMS() -> None:
    from dotenv import load_dotenv

    from rag_wright.api import engine_capabilities, register_capability
    from rag_wright.capabilities.embedding import BGEM3Embedder

    load_dotenv()
    register_capability(next(c for c in engine_capabilities() if c.slug == "jev_decision"))
    gold = procurement_gold()
    seed = [t for t in gold_terms(gold) if t.id not in gold.held_out]
    by_id = {t.id: t for t in seed}
    pool = [t for t in seed if t.kind in ("class", "value") and t.parents and t.parents[0] in by_id]
    rnd = random.Random(0)
    sample = [t for kind in ("class", "value") for t in rnd.sample([t for t in pool if t.kind == kind], 75)]
    embedder = BGEM3Embedder()
    matcher = TermMatcher([_with_parent(t, by_id) for t in seed], embed=lambda x: embedder.encode_batch(x)[0],
                          judge=jev_judge(), k=5)
    words = [Wording(t.id, t.kind, t.label, t.definition) for t in sample]
    near = matcher.candidates(words, exclude_self=True)
    log(f"start: {len(sample)} terms, {2 * len(sample)} Jev calls")
    sem, done, decide = asyncio.Semaphore(8), Counter(), jev_decide()

    async def broader(w: Wording) -> list[str]:
        async with sem:
            try:
                m = (await matcher.match([w], exclude_self=True))[0]
            except Exception as e:  # a failed judge call is no broader candidate
                log(f"judge failed {w.label}: {e}")
                return []
        done["judge"] += 1
        log(f"judge {done['judge']}/{len(sample)}")
        return [tid for tid, (rel, _) in m.relations.items() if rel == "broader"]

    broad = await asyncio.gather(*(broader(w) for w in words))

    async def placed(t, cands, br) -> list[str]:
        term = ConsolidatedTerm(id=t.id, kind=t.kind, label=t.label, definition=t.definition)
        ranked = (await place_terms([term], [s for s in seed if s.id != t.id],
                                    {t.id: [c.id for c in cands] + br}, decide))[t.id]
        done["place"] += 1
        log(f"place {done['place']}/{len(sample)}")
        return ranked or []

    ranked = await asyncio.gather(*(placed(t, c, b) for t, c, b in zip(sample, near, broad)))
    rows = []
    for t, cands, br, rk in zip(sample, near, broad, ranked):
        reach = {c.id for c in cands} | set(br) | {p for c in cands for p in by_id[c.id].parents[:1]}
        rows.append({"id": t.id, "kind": t.kind, "label": t.label, "want": sorted(t.parents), "top3": rk[:3],
                     "guess": {"nearest": cands[0].id if cands else None, "broader": br[0] if br else None,
                               "place": rk[0] if rk else None},
                     "hit": bool(set(t.parents) & reach)})
    for kind in ("class", "value", "all"):
        rs = [r for r in rows if kind in ("all", r["kind"])]
        parts = []
        for m in METHODS:
            exact = sum(r["guess"][m] in r["want"] for r in rs) / len(rs)
            graded = sum(max(_wup(gold, r["guess"][m], w) for w in r["want"]) if r["guess"][m] else 0.0
                         for r in rs) / len(rs)
            misses = Counter(_miss(gold, {r["guess"][m]}, set(r["want"])) for r in rs)
            parts.append(f"{m}: exact {exact:.2f} graded {graded:.2f} {dict(misses)}")
        top3 = sum(bool(set(r["top3"]) & set(r["want"])) for r in rs) / len(rs)
        hit = sum(r["hit"] for r in rs) / len(rs)
        log(f"{kind} n={len(rs)}: " + " | ".join(parts) + f" | place top3 {top3:.2f} | candidate hit {hit:.2f}")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "place_bench.json").write_text(json.dumps(rows, indent=1))
    assert len(rows) == len(sample)
