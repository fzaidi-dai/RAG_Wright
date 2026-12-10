"""OD-4 live: Propose (Qwen) and Ground (the verbatim-quote check) on 10 real TED notices.

Each notice is one unit, one span per field. Reports how many candidates each stage keeps and why the rest were
dropped; checks that Propose finds terms in most notices, that most quotes are verbatim, and that every kept
candidate cites a span of its own unit.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from rag_wright.contracts.ingestion import Span, Unit
from rag_wright.ontology.derivation import ground_terms, propose_terms

pytestmark = pytest.mark.model

GOLD = Path(__file__).parent / "gold"
FIELDS = [("BT-21-Procedure", "Title"), ("BT-24-Procedure", "Description"), ("BT-21-Lot", "Lot title"),
          ("BT-24-Lot", "Lot description"), ("selection-criterion-description-lot", "Selection criteria"),
          ("award-criterion-name-lot", "Award criteria"), ("award-criterion-description-lot", "Award criterion")]


def _units(n: int) -> list[Unit]:
    units = []
    for index, line in enumerate((GOLD / "ted" / "notices.jsonl").read_text().splitlines()[:n]):
        notice, chunk, spans, start = json.loads(line), f"ted:{index}#c0", [], 0
        for key, heading in FIELDS:
            value = notice.get(key)
            if not value:
                continue
            text = f"{heading}: " + "; ".join(value if isinstance(value, list) else [value]) + "\n"
            spans.append(Span(span_id=f"{chunk}#{len(spans)}", parent_chunk_id=chunk, span_index=len(spans),
                              start=start, end=start + len(text), text=text))
            start += len(text)
        units.append(Unit(index=index, anchor=spans[0], spans=spans, text="".join(s.text for s in spans)))
    return units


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
