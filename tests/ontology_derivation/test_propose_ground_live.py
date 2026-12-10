"""OD-4 live: Propose (Qwen) and Ground (the verbatim-quote check) on 10 real TED notices.

Each notice is one unit, one span per field. Reports how many candidates each stage keeps and why the rest were
dropped; checks that Propose finds terms in most notices, that most quotes are verbatim, and that every kept
candidate cites a span of its own unit.
"""

from __future__ import annotations

from collections import Counter

import pytest

from rag_wright.ontology.derivation import ground_terms, propose_terms
from tests.ontology_derivation.procurement import _units

pytestmark = pytest.mark.model

async def test_PROPOSE_AND_GROUND_ON_TEN_NOTICES() -> None:
    from dotenv import load_dotenv

    load_dotenv()
    units = _units(10)
    proposed = await propose_terms(units, model="qwen3.8-27b-modal-or")
    kept, dropped = ground_terms(proposed, units)
    reasons = Counter(d.reason for d in dropped)
    per_unit = Counter(c.unit_index for c in proposed)
    print(f"[live] proposed {len(proposed)} in {len(per_unit)}/{len(units)} units; kept {len(kept)} "
          f"({Counter(c.kind for c in kept)}); dropped {dict(reasons)}", flush=True)
    for c in kept[:12]:
        print(f"[live]   {c.kind:18} {c.label!r} <- {c.quote!r}", flush=True)
    for d in dropped[:6]:
        print(f"[live]   dropped {d.reason}: {d.candidate.label!r} <- {d.candidate.quote!r}", flush=True)
    assert len(per_unit) == len(units), "Propose finds terms in every notice (a missing answer is re-asked)"
    assert reasons["quote_not_in_unit"] <= 0.2 * len(proposed), "most quotes are verbatim"
    spans = {u.index: {s.span_id for s in u.spans} for u in units}
    assert kept and all(c.evidence.span_id in spans[c.unit_index] for c in kept)
