"""OD-15 live: the review loop end to end, through the capabilities, on the gold's 60 TED notices.

The pack is the gold without its held-out third (`seed_graph`, as the batch gate's seed). The 60 notices are ingested
into a live ArcadeDB workspace with the OD-13 flagger. A simulated reviewer (`review`) reads the queue through
`ontology_flags` and matches every wording of each entry (its label and alternative labels, as a person reading the
entry would) to the gold with the batch gate's ruler: the first entry naming a held-out term is accepted with no
parent (so Jev places it), a later entry naming the same term is made its synonym, everything else is rejected. Each
decision is applied through `ontology_term_update`, invoked by name. `score` then scores held-out recall and
attachment as the batch gate does, and the queue's recall by the batch gate's rule (a held-out compound found in
parts counts across everything put up for review, as across a batch proposal: the OD-6 run scored 0.581). `review` and `score` read only the
workspace, so a stored run can be replayed or re-scored without ingesting again. Writes `eval_outputs/od15/`."""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

import pytest

from tests.ontology_derivation.procurement import graph, notices, procurement_gold
from tests.ontology_derivation.test_flags_live import _markdown, _no_records

pytestmark = [pytest.mark.model, pytest.mark.embed, pytest.mark.store]

OUT = Path(__file__).resolve().parents[2] / "eval_outputs" / "od15"
NS = "https://example.org/procurement/derived#"
CORPUS = "ragwright_od15_loop"


def log(message: str) -> None:
    print(f"[od15] {message}", flush=True)


def workspace(*, reset: bool):
    from dotenv import load_dotenv

    from rag_wright.api import EngineConfig, StoreConfig, engine_capabilities, open_workspace, register_capability

    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    for slug in ("jev_decision", "ontology_flags", "ontology_term_update"):
        register_capability(next(c for c in engine_capabilities() if c.slug == slug))
    return open_workspace(EngineConfig(store=StoreConfig(
        host=os.environ["ARCADEDB_HOST"], port=os.environ["ARCADEDB_PORT"], user=os.environ["ARCADEDB_USER"],
        password=os.environ["ARCADEDB_PASSWORD"], protocol=os.getenv("ARCADEDB_PROTOCOL", "http"))),
        corpus=CORPUS, reset=reset)


def seed_file(gold, folder: Path) -> Path:
    from rag_wright.evals.ontology import seed_graph

    seed = folder / "seed.ttl"
    seed.write_text(seed_graph(graph(), gold).serialize(format="turtle"), encoding="utf-8")
    return seed


async def review(ws, gold, seed: Path, *, limit: int | None = None) -> dict:
    """The simulated reviewer: match every wording of every pending entry (the first `limit`, for a smoke) to the
    gold, decide, apply each decision through `ontology_term_update`. Returns the queue, each entry's gold term, and
    the minted terms."""
    from rag_wright.api import OntologyProposal, ProposedTerm, ainvoke_subgraph
    from rag_wright.evals.ontology import EVAL_MERGE_AT, gold_terms, match_proposal
    from rag_wright.ontology.matching import TermMatcher, jev_judge

    queue = (await ainvoke_subgraph("ontology_flags", {"limit": limit} if limit else {}, resources=ws))["flags"]
    wordings = {f"{f['key']}|{i}": (f, w) for f in queue for i, w in enumerate([f["label"], *f["alt_labels"]])}
    as_terms = OntologyProposal(namespace=NS, new_terms=[
        ProposedTerm(id=wid, kind=f["kind"], label=w, definition=f["definition"]) for wid, (f, w) in wordings.items()])
    ruler = TermMatcher(gold_terms(gold), embed=lambda texts: ws.embedder.encode_batch(texts)[0], judge=jev_judge(),
                        merge_at=EVAL_MERGE_AT)
    log(f"review: {len(queue)} entries, {len(wordings)} wordings to match")
    hits = await match_proposal(gold, as_terms, ruler)
    gold_of: dict[str, str] = {}
    for wid, hit in hits.items():
        key = wid.rsplit("|", 1)[0]
        if hit and (key not in gold_of or (hit in gold.held_out and gold_of[key] not in gold.held_out)):
            gold_of[key] = hit  # a held-out term any wording names wins over a pack term another names
    minted: dict[str, str] = {}   # held-out gold term -> the term the loop minted for it
    accepted: dict[str, str] = {}  # minted term -> the entry it was accepted from
    decided = {"accept": 0, "synonym": 0, "reject": 0}
    for i, f in enumerate(queue, 1):
        hit = gold_of.get(f["key"])
        if hit in gold.held_out and hit not in minted:
            decision = {"id": f["key"], "action": "accept", "reviewer": "gold"}
        elif hit in minted:
            decision = {"id": f["key"], "action": "synonym", "seed_term": minted[hit], "reviewer": "gold"}
        else:
            decision = {"id": f["key"], "action": "reject", "reviewer": "gold"}
        delta = (await ainvoke_subgraph("ontology_term_update", {
            "decision": decision, "seed": [str(seed)], "namespace": NS}, resources=ws))["delta"]
        decided[decision["action"]] += 1
        if decision["action"] == "accept":
            minted[hit], accepted[delta["term"]] = delta["term"], f["key"]
        log(f"decide {i}/{len(queue)} {decision['action']} {f['label']!r} -> v{delta['version']}"
            + (f" = {hit}" if hit else ""))
    return {"queue": queue, "gold_of": gold_of, "minted": minted, "accepted": accepted, "decided": decided}


def score(ws, gold, seed: Path, reviewed: dict):
    """Score what the loop minted as the batch gate scores a proposal; the pack with every delta must load."""
    from rdflib import Graph, URIRef
    from rdflib.namespace import RDFS, SKOS

    from rag_wright.api import OntologyProposal, ProposedTerm, term_additions
    from rag_wright.evals.ontology import _factored, score_ontology_proposal
    from rag_wright.ontology.pack_schema import load_kg_schema

    additions = Graph().parse(data=term_additions(ws), format="turtle")

    def placed(term: str, relation) -> str | None:
        return next((str(o) for o in additions.objects(URIRef(term), relation)), None)

    entry = {f["key"]: f for f in reviewed["queue"]}
    proposal = OntologyProposal(namespace=NS, new_terms=[
        ProposedTerm(id=term, kind=entry[key]["kind"], label=entry[key]["label"],
                     parent=placed(term, RDFS.subClassOf) or placed(term, SKOS.broader),
                     in_scheme=placed(term, SKOS.inScheme))
        for term, key in reviewed["accepted"].items()])
    matches = {term: gold_iri for gold_iri, term in reviewed["minted"].items()}
    result = score_ontology_proposal(gold, proposal, matches=matches, recall=0.0, non_duplicate=0.0, attachment=0.0)
    merged = OUT / "pack_with_additions.ttl"
    OUT.mkdir(parents=True, exist_ok=True)
    merged.write_text((Graph().parse(str(seed)) + additions).serialize(format="turtle"), encoding="utf-8")
    load_kg_schema(str(merged))
    d = result.diagnostics
    # the batch gate credits a compound found in parts across its whole proposal; the loop's whole proposal is
    # every entry it put up for review, so its comparable recall reads the queue, not only what was accepted
    found = set(reviewed["minted"])
    in_parts = _factored(gold, OntologyProposal(namespace=NS, new_terms=[
        ProposedTerm(id=f["key"], kind=f["kind"], label=f["label"], alt_labels=f["alt_labels"])
        for f in reviewed["queue"]]), gold.held_out - found)
    d["queue_recall"] = (len(found) + len(in_parts)) / len(gold.held_out)
    d["queue_factored"] = sorted(gold.terms[i].labels[0] for i in in_parts)
    (OUT / "review.json").write_text(json.dumps(reviewed, indent=1))
    (OUT / "additions.ttl").write_text(term_additions(ws))
    (OUT / "score.json").write_text(json.dumps({"gate": result.gate, "diagnostics": d}, indent=1, default=str))
    log(f"decided {reviewed['decided']}; gate {result.gate}; queue recall {d['queue_recall']:.3f} (the batch gate's "
        f"rule; OD-6 batch run 0.581: 0.290 exact + 0.290 in parts); "
        f"recall exact {d['recall_exact']}, by kind {d['recall_by_kind']}; parent misses {d['parent_misses']}")
    return result


async def test_THE_LOOP_RECOVERS_HELD_OUT_TERMS_THROUGH_THE_CAPABILITIES(tmp_path) -> None:
    from rag_wright.api import build_ingestion, measure_usage, ontology_flagger

    ws = workspace(reset=True)
    gold = procurement_gold()
    seed = seed_file(gold, tmp_path)
    limit = int(os.getenv("OD15_NOTICES", "60"))  # a smoke runs the same path on a few notices
    paths = []
    for notice in notices()[:limit]:
        path = tmp_path / f"{notice['publication-number']}.md"
        path.write_text(_markdown(notice), encoding="utf-8")
        paths.append(str(path))
    log(f"start: {len(paths)} notices, {len(gold.held_out)} held out")

    started = time.perf_counter()
    with measure_usage() as spent:
        async def beat():
            while True:
                await asyncio.sleep(30)
                log(f"[alive] {time.perf_counter() - started:.0f}s: "
                    + (", ".join(f"{m} {u.calls}" for m, u in spent.by_model.items()) or "no model calls yet"))
        task = asyncio.create_task(beat())
        try:
            report = await build_ingestion(_no_records, units_hook=ontology_flagger(
                [str(seed)], model="qwen3.8-27b-modal-or"), progress=log).aingest(ws, paths,
                                                                                    cache_dir=tmp_path / "cache")
            dead = [d.source_doc_id for d in report.documents if d.dead_letter is not None]
            log(f"ingested; dead-lettered {dead}")
            reviewed = await review(ws, gold, seed)
        finally:
            task.cancel()
    log("calls: " + ", ".join(f"{m} {u.calls} (${u.cost_usd:.3f})" for m, u in spent.by_model.items()))
    result = score(ws, gold, seed, reviewed)

    assert not dead and reviewed["queue"]
    assert reviewed["decided"]["accept"] == len(reviewed["minted"])
    assert result.gate["seed_untouched"] == 1.0 and result.gate["schema_valid"] == 1.0
    assert result.gate["non_duplicate"] == (1.0 if reviewed["minted"] else None), "an accepted term is never a pack's"
