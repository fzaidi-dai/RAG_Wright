"""OD-13 live: the loop's first half on real documents. Three English TED contract notices that are NOT among the 60
of the gold (same countries, window and CPV division, fetched from the TED Search API) are ingested with
`build_ingestion(units_hook=ontology_flagger(seed))` into a live ArcadeDB workspace, against the whole ePO + CPV
seed: Propose on Qwen through OpenRouter, BGE-M3 and Jev for the rest. The queue is then read back: every entry
pending, cited (each quote's span is in the store, with its chunk), none a seed label; then one entry is rejected and its notice
flagged again, and the rejected entry gains nothing. Writes `eval_outputs/od13/`."""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

import httpx
import pytest

from rag_wright.contracts.ingestion import UnitExtraction
from tests.ontology_derivation.procurement import FIELDS, notices

pytestmark = [pytest.mark.model, pytest.mark.embed, pytest.mark.store]

GOLD = Path(__file__).parent / "gold"
OUT = Path(__file__).resolve().parents[2] / "eval_outputs" / "od13"
N = 3


def log(message: str) -> None:
    print(f"[od13] {message}", flush=True)


def _fresh_notices(n: int) -> list[dict]:
    """`n` English contract notices outside the gold's 60, one per CPV group from 451 on."""
    from scripts.fetch_ontology_derivation_gold import TED_COUNTRIES, TED_GROUPS, TED_WINDOW, _english, _search

    taken = {x["publication-number"] for x in notices()}
    out: list[dict] = []
    with httpx.Client(timeout=60) as client:
        for group in TED_GROUPS[:n]:
            query = (f"classification-cpv={group} AND buyer-country IN ({' '.join(TED_COUNTRIES)}) AND "
                     f"notice-type=cn-standard AND publication-date>={TED_WINDOW[0]} AND "
                     f"publication-date<={TED_WINDOW[1]}")
            out.append(next(_english(x) for x in _search(client, query, limit=100)
                            if x["publication-number"] not in taken and (_english(x).get("BT-24-Procedure")
                                                                         or _english(x).get("BT-24-Lot"))))
    return out


def _markdown(notice: dict) -> str:
    parts = []
    for key, heading in FIELDS:
        value = notice.get(key)
        if value:
            parts.append(f"## {heading}\n\n" + "\n\n".join(value if isinstance(value, list) else [value]))
    return "\n\n".join(parts) + "\n"


async def _no_records(unit, *, source_doc_id):
    return UnitExtraction()


async def test_INGESTED_NOTICES_FILL_THE_QUEUE_AND_A_REJECTED_TERM_STAYS_OUT(tmp_path) -> None:
    from dotenv import load_dotenv

    from rag_wright.api import (EngineConfig, StoreConfig, build_ingestion, engine_capabilities, measure_usage,
                                open_workspace, register_capability)
    from rag_wright.evals.ontology import ontology_terms
    from rag_wright.ontology.flags import flag_key, ontology_flagger, set_flag_status, term_flags
    from tests.ontology_derivation.procurement import graph

    load_dotenv()
    register_capability(next(c for c in engine_capabilities() if c.slug == "jev_decision"))
    ws = open_workspace(EngineConfig(store=StoreConfig(
        host=os.environ["ARCADEDB_HOST"], port=os.environ["ARCADEDB_PORT"], user=os.environ["ARCADEDB_USER"],
        password=os.environ["ARCADEDB_PASSWORD"], protocol=os.getenv("ARCADEDB_PROTOCOL", "http"))),
        corpus="ragwright_od13_flags", reset=True)
    seed = sorted(str(p) for p in GOLD.glob("epo/*.ttl")) + sorted(str(p) for p in GOLD.glob("cpv/*.ttl"))
    fresh = _fresh_notices(N)
    paths = []
    for notice in fresh:
        path = tmp_path / f"{notice['publication-number']}.md"
        path.write_text(_markdown(notice), encoding="utf-8")
        paths.append(str(path))
    log(f"start: {len(paths)} fresh notices {[n['publication-number'] for n in fresh]}, {len(seed)} seed files")

    seen: dict[str, list] = {}
    flagger = ontology_flagger(seed, model="qwen3.8-27b-modal-or")

    async def hook(w, document, units):
        seen[document.source_doc_id] = units
        log(f"flag {len(seen)}/{len(paths)} {document.source_doc_id}: {len(units)} units")
        await flagger(w, document, units)

    started = time.perf_counter()
    with measure_usage() as spent:
        async def beat():
            while True:
                await asyncio.sleep(15)
                log(f"[alive] {time.perf_counter() - started:.0f}s: "
                    + (", ".join(f"{m} {u.calls}" for m, u in spent.by_model.items()) or "no model calls yet"))
        task = asyncio.create_task(beat())
        try:
            report = await build_ingestion(_no_records, units_hook=hook, progress=log).aingest(
                ws, paths, cache_dir=tmp_path / "cache")
            queue = term_flags(ws)
            OUT.mkdir(parents=True, exist_ok=True)
            (OUT / "queue.json").write_text(json.dumps([f.model_dump() for f in queue], indent=1))
            log(f"queue: {len(queue)} pending")
            for f in queue:
                log(f"  {f.kind:18} {f.label!r} docs={len(f.documents)} uncertain={f.uncertain} "
                    f"parent={(f.parent_candidates or ['-'])[0]} quote={f.evidence[0].quote[:50]!r}")

            assert all(d.dead_letter is None for d in report.documents)
            assert queue and all(f.status == "pending" and f.source == "derived" and f.evidence for f in queue)
            stored = {r["span_id"]: r["parent_chunk_id"]
                      for r in ws._store.kg_read("Span", fields=["span_id", "parent_chunk_id"])}
            assert all(e.chunk_id and stored.get(e.span_id) == e.chunk_id for f in queue for e in f.evidence), \
                "every quote cites a stored span and its chunk"
            seed_keys = {flag_key(t.kind, t.label) for t in ontology_terms(graph())}
            assert not {f.key for f in queue} & seed_keys, "a seed label is never flagged"

            rejected = queue[0]
            set_flag_status(ws, rejected.key, "rejected")
            doc = rejected.documents[0]
            log(f"rejected {rejected.label!r}; flagging {doc} again")

            class Doc:
                source_doc_id = doc
            await flagger(ws, Doc(), seen[doc])
            after = {f.key: f for f in term_flags(ws, status=None)}
            assert after[rejected.key].status == "rejected" and after[rejected.key].documents == rejected.documents
            assert rejected.key not in {f.key for f in term_flags(ws)}
        finally:
            task.cancel()
    log("calls: " + ", ".join(f"{m} {u.calls} (${u.cost_usd:.3f})" for m, u in spent.by_model.items()))
