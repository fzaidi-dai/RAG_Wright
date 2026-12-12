"""OD-14 live: a round trip on real terms. One English TED notice outside the gold is ingested with the OD-13
flagger into a live ArcadeDB workspace (ePO + CPV seed), then three queue entries are decided with `update_term`:
one accepted without a parent (placed by Jev, the reviewer's direction shown), one made a synonym of a seed term,
one rejected. Each is a numbered delta; the additions load with the seed as a pack; the accepted term's spans carry
it in the store; every entry keeps its decision. Writes `eval_outputs/od14/`."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from rdflib import Graph

from tests.ontology_derivation.test_flags_live import GOLD, _fresh_notices, _markdown, _no_records, log

pytestmark = [pytest.mark.model, pytest.mark.embed, pytest.mark.store]

OUT = Path(__file__).resolve().parents[2] / "eval_outputs" / "od14"
NS = "https://example.org/procurement/derived#"


async def test_A_DECIDED_TERM_IS_A_LOADABLE_DELTA_AND_TAGS_ITS_SPANS(tmp_path) -> None:
    from dotenv import load_dotenv

    from rag_wright.api import (EngineConfig, ReviewDecision, StoreConfig, build_ingestion, engine_capabilities,
                                measure_usage, ontology_flagger, open_workspace, register_capability, term_additions,
                                term_deltas, term_flags, update_term)
    from rag_wright.ontology.pack_schema import load_kg_schema

    load_dotenv()
    register_capability(next(c for c in engine_capabilities() if c.slug == "jev_decision"))
    ws = open_workspace(EngineConfig(store=StoreConfig(
        host=os.environ["ARCADEDB_HOST"], port=os.environ["ARCADEDB_PORT"], user=os.environ["ARCADEDB_USER"],
        password=os.environ["ARCADEDB_PASSWORD"], protocol=os.getenv("ARCADEDB_PROTOCOL", "http"))),
        corpus="ragwright_od14_update", reset=True)
    seed = sorted(str(p) for p in GOLD.glob("epo/*.ttl")) + sorted(str(p) for p in GOLD.glob("cpv/*.ttl"))
    (notice,) = _fresh_notices(1)
    path = tmp_path / f"{notice['publication-number']}.md"
    path.write_text(_markdown(notice), encoding="utf-8")

    with measure_usage() as spent:
        flagger = ontology_flagger(seed, model="qwen3.8-27b-modal-or")
        log(f"[od14] flag 1/1 {notice['publication-number']}")
        report = await build_ingestion(_no_records, units_hook=flagger, progress=log).aingest(
            ws, [str(path)], cache_dir=tmp_path / "cache")
        assert all(d.dead_letter is None for d in report.documents)
        queue = term_flags(ws)
        log(f"[od14] queue: {len(queue)} pending")
        concepts = [f for f in queue if f.kind in ("class", "value")]
        accept, synonym, reject = concepts[0], concepts[1], queue[-1]
        assert len({accept.key, synonym.key, reject.key}) == 3, "three distinct entries to decide"
        decisions = [
            ReviewDecision(id=accept.key, action="accept", reviewer="od14-live",
                           direction="place it under the narrowest seed term it is a kind of"),
            ReviewDecision(id=synonym.key, action="synonym", reviewer="od14-live",
                           seed_term=synonym.parent_candidates[0] if synonym.parent_candidates
                           else "http://data.europa.eu/cpv/cpv/45000000"),
            ReviewDecision(id=reject.key, action="reject", reviewer="od14-live", direction="not a domain term")]
        deltas = []
        for i, d in enumerate(decisions, 1):
            deltas.append(await update_term(ws, d, seed=seed, namespace=NS))
            log(f"[od14] decide {i}/3 {d.action} {d.id} -> v{deltas[-1].version} term={deltas[-1].term} "
                f"spans={len(deltas[-1].spans)}")

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "deltas.json").write_text(json.dumps([d.model_dump() for d in term_deltas(ws)], indent=1))
    (OUT / "additions.ttl").write_text(term_additions(ws))
    log("[od14] calls: " + ", ".join(f"{m} {u.calls} (${u.cost_usd:.3f})" for m, u in spent.by_model.items()))

    assert [d.version for d in term_deltas(ws)] == [1, 2, 3]
    accepted, synonymised, rejected = deltas
    assert accepted.term.startswith(NS) and accepted.spans and synonymised.spans
    assert (rejected.additions, rejected.term, rejected.spans) == ("", None, [])
    merged = tmp_path / "merged.ttl"
    g = Graph()
    for p in seed:
        g.parse(p)
    g.parse(data=term_additions(ws), format="turtle")
    merged.write_text(g.serialize(format="turtle"), encoding="utf-8")
    load_kg_schema(str(merged))
    stored = {r["span_id"]: json.loads(r.get("terms") or "[]")
              for r in ws._store.kg_read("Span", fields=["span_id", "terms"])}
    assert all(accepted.term in stored[s] for s in accepted.spans)
    assert all(synonymised.term in stored[s] for s in synonymised.spans)
    decided = {f.key: f for f in term_flags(ws, status=None)}
    assert decided[accept.key].status == "accepted" and decided[accept.key].decision.reviewer == "od14-live"
    assert decided[synonym.key].status == "accepted" and decided[reject.key].status == "rejected"

