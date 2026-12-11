"""OD-10b live: `ontology_registry_derivation` invoked BY NAME through the capability layer (`ainvoke_subgraph`) over a
live ArcadeDB workspace: one TED notice against the whole ePO + CPV seed (`.ttl` files), Propose on Qwen through
OpenRouter, BGE-M3 and Jev for the rest (1 Qwen call, about 55 Jev calls). The returned proposal, additions and
review items are checked to fit each other; the additions load as a pack. Writes `eval_outputs/od10b/`."""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

import pytest

from rag_wright.contracts.ontology_derivation import OntologyProposal
from rag_wright.ontology.pack_schema import load_kg_schema
from tests.ontology_derivation.procurement import _units

pytestmark = [pytest.mark.model, pytest.mark.embed, pytest.mark.store]

GOLD = Path(__file__).parent / "gold"
OUT = Path(__file__).resolve().parents[2] / "eval_outputs" / "od10b"


def log(message: str) -> None:
    print(f"[derive] {message}", flush=True)


async def test_THE_CAPABILITY_RUNS_BY_NAME_ON_A_NOTICE() -> None:
    from dotenv import load_dotenv

    from rag_wright.api import (EngineConfig, StoreConfig, ainvoke_subgraph, engine_capabilities, measure_usage,
                                open_workspace, register_capability)

    load_dotenv()
    for slug in ("jev_decision", "ontology_registry_derivation"):
        register_capability(next(c for c in engine_capabilities() if c.slug == slug))
    ws = open_workspace(EngineConfig(store=StoreConfig(
        host=os.environ["ARCADEDB_HOST"], port=os.environ["ARCADEDB_PORT"], user=os.environ["ARCADEDB_USER"],
        password=os.environ["ARCADEDB_PASSWORD"], protocol=os.getenv("ARCADEDB_PROTOCOL", "http"))),
        corpus="ragwright_od10b_derive", reset=True)
    seed = sorted(str(p) for p in GOLD.glob("epo/*.ttl")) + sorted(str(p) for p in GOLD.glob("cpv/*.ttl"))
    units = _units(1)
    request = {"namespace": "http://derived.example/procurement#", "seed": seed, "model": "qwen3.8-27b-modal-or",
               "units": [u.model_dump() for u in units]}
    log(f"start: {len(units)} notice, {len(seed)} seed files")
    started = time.perf_counter()
    with measure_usage() as spent:
        async def beat():
            while True:
                await asyncio.sleep(15)
                log(f"[alive] {time.perf_counter() - started:.0f}s: "
                    + (", ".join(f"{m} {u.calls}" for m, u in spent.by_model.items()) or "no model calls yet"))
        task = asyncio.create_task(beat())
        try:
            out = await ainvoke_subgraph("ontology_registry_derivation", request, resources=ws)
        finally:
            task.cancel()
    log("calls: " + ", ".join(f"{m} {u.calls} (${u.cost_usd:.3f})" for m, u in spent.by_model.items()))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "result.json").write_text(json.dumps(out, indent=1, default=str))
    (OUT / "additions.ttl").write_text(out["additions"])
    proposal = OntologyProposal.model_validate(out["proposal"])
    log(f"new {len(proposal.new_terms)}, covered {len(proposal.covered)}, uncertain {len(proposal.uncertain)}, "
        f"rejected {len(proposal.rejected)}; review items {len(out['review'])} ({time.perf_counter() - started:.0f}s)")
    for t in proposal.new_terms[:12]:
        log(f"new {t.kind} {t.label!r} parent={t.parent}")
    vertices, _ = load_kg_schema(str(OUT / "additions.ttl"))
    assert len(vertices) == sum(t.kind == "class" for t in proposal.new_terms)
    assert {i["id"] for i in out["review"] if i["item"] == "new_term"} == {t.id for t in proposal.new_terms}
    assert all(t.id.startswith("http://derived.example/") for t in proposal.new_terms)
