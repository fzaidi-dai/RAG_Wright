"""OD-5 live: Consolidate the grounded candidates of 10 real TED notices (Propose with Qwen, matching with BGE-M3 and
Jev). Reports what merged and the most supported terms; checks that consolidation reduces the candidates, that every
candidate lands in exactly one term, and that support never exceeds the corpus."""

from __future__ import annotations

import pytest

from rag_wright.ontology.derivation import consolidate_terms, ground_terms, propose_terms
from rag_wright.ontology.matching import jev_judge, term_key
from tests.ontology_derivation.test_propose_ground_live import _units

pytestmark = [pytest.mark.model, pytest.mark.embed]


async def test_CONSOLIDATE_TEN_NOTICES() -> None:
    from dotenv import load_dotenv

    from rag_wright.api import engine_capabilities, register_capability
    from rag_wright.capabilities.embedding import BGEM3Embedder

    load_dotenv()
    register_capability(next(c for c in engine_capabilities() if c.slug == "jev_decision"))
    units = _units(10)
    kept, _ = ground_terms(await propose_terms(units, model="qwen3.8-27b-modal-or"), units)
    embedder = BGEM3Embedder()
    terms = await consolidate_terms(kept, document_of={u.index: f"notice-{u.index}" for u in units},
                                    embed=lambda texts: embedder.encode_batch(texts)[0], judge=jev_judge())
    groups = len({(c.kind.endswith("property"), term_key(c.label)) for c in kept})
    merged = [t for t in terms if len({term_key(m.label) for m in t.members}) > 1]
    print(f"[live] {len(kept)} candidates -> {groups} key groups -> {len(terms)} terms; "
          f"{len(merged)} terms merged by the judge", flush=True)
    for t in merged[:10]:
        print(f"[live]   merged: {t.label!r} + {t.alt_labels}", flush=True)
    for t in terms[:12]:
        print(f"[live]   {t.kind:18} {t.label!r}: {t.support_documents} docs, {t.support_units} units, "
              f"parent {t.parent}", flush=True)
    assert len(terms) < len(kept), "consolidation reduces the candidates"
    assert sum(len(t.members) for t in terms) == len(kept), "every candidate is in exactly one term"
    assert all(1 <= t.support_documents <= len(units) for t in terms)
