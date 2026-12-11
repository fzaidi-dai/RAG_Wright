"""OD-7e live: the termhood test on the 50-term sample (`gold/termhood_sample.csv`: each new term a run proposed, with
the action a reviewer gave it: keep, reject, demote to a value, or generalise to a broader term). Judge alone, no
Propose re-run (50 Jev calls). Reported: action accuracy, keep precision (the share of kept terms the reviewer kept)
and keep recall, and the confusion of actions.
"""

from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path

import pytest

from rag_wright.contracts.ontology_derivation import CandidateTerm, ConsolidatedTerm, Evidence
from rag_wright.evals.ontology import gold_terms
from rag_wright.ontology import derivation
from tests.ontology_derivation.procurement import procurement_gold

pytestmark = [pytest.mark.model]

SAMPLE = Path(__file__).parent / "gold" / "termhood_sample.csv"


def sample() -> list[tuple[ConsolidatedTerm, str]]:
    out = []
    for i, row in enumerate(csv.DictReader(SAMPLE.open())):
        member = CandidateTerm(unit_index=0, kind=row["kind"], label=row["label"], quote=row["quote"],
                               evidence=Evidence(unit_id="0", span_id="s0", quote=row["quote"]))
        out.append((ConsolidatedTerm(id=f"t{i}", kind=row["kind"], label=row["label"], definition=row["definition"],
                                     members=[member], support_documents=1, support_units=1), row["action"]))
    return out


async def test_TERMHOOD_ON_THE_REVIEWED_SAMPLE() -> None:
    from dotenv import load_dotenv

    from rag_wright.api import engine_capabilities, register_capability

    load_dotenv()
    register_capability(next(c for c in engine_capabilities() if c.slug == "jev_decision"))
    gold = procurement_gold()
    seed = [t for t in gold_terms(gold) if t.id not in gold.held_out]
    rows = sample()
    print(f"[termhood] start: {len(rows)} terms", flush=True)
    judged = await derivation.termhood([t for t, _ in rows], seed=seed)
    pairs = [(want, got) for (_, want), (got, _) in zip(rows, judged)]
    for (t, want), (got, term) in zip(rows, judged):
        mark = "  " if got == want else "XX"
        print(f"[termhood] {mark} {t.label!r}: want {want}, got {got}"
              + (f" -> {term.label!r}" if term.label != t.label else ""), flush=True)
    accuracy = sum(w == g for w, g in pairs) / len(pairs)
    kept = [w for w, g in pairs if g != "reject"]
    precision = sum(w != "reject" for w in kept) / len(kept)
    recall = sum(g != "reject" for w, g in pairs if w != "reject") / sum(w != "reject" for w, _ in pairs)
    print(f"[termhood] action accuracy {accuracy:.2f}; not rejected: precision {precision:.2f} recall {recall:.2f}; "
          f"confusion {dict(Counter(pairs))}", flush=True)
    assert len(judged) == len(rows)
