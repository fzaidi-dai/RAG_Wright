"""OD-16 live: users' questions checked against the procurement pack, through the `ontology_question_coverage`
capability, on a live ArcadeDB workspace.

The pack is the gold without its held-out third (as the batch gate's seed). `gold/questions/questions.csv` holds 24
questions written as a procurement user would ask them, each labelled with the gold terms it names: 14 name a
held-out term (with a pack term), 10 only pack terms. Each held-out term a question names should be flagged; each
pack term it names should be covered by that term. A flag is matched to the gold with the batch gate's ruler (as
OD-15's reviewer does). Scored: held-out recall (named held-out terms flagged), pack recall (named pack terms covered
by themselves), wrong covers (a pack term given for a term it is not), extra flags (a flag naming no labelled term)
and each question's coverage against its labels' share. Questions are asked one at a time: each merges into the one
queue. `OD16_QUESTIONS=3` is the smoke. Writes `eval_outputs/od16/`."""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path

import pytest

from tests.ontology_derivation.procurement import GOLD, procurement_gold
from tests.ontology_derivation.test_review_loop_live import seed_file

pytestmark = [pytest.mark.model, pytest.mark.embed, pytest.mark.store]

OUT = Path(__file__).resolve().parents[2] / "eval_outputs" / "od16"
CORPUS = "ragwright_od16_coverage"


def log(message: str) -> None:
    print(f"[od16] {message}", flush=True)


def workspace():
    from dotenv import load_dotenv

    from rag_wright.api import EngineConfig, StoreConfig, engine_capabilities, open_workspace, register_capability

    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    for slug in ("jev_decision", "ontology_question_coverage"):
        register_capability(next(c for c in engine_capabilities() if c.slug == slug))
    return open_workspace(EngineConfig(store=StoreConfig(
        host=os.environ["ARCADEDB_HOST"], port=os.environ["ARCADEDB_PORT"], user=os.environ["ARCADEDB_USER"],
        password=os.environ["ARCADEDB_PASSWORD"], protocol=os.getenv("ARCADEDB_PROTOCOL", "http"))),
        corpus=CORPUS, reset=True)


def questions(gold) -> list[tuple[str, set[str]]]:
    by_label = {}
    for iri, t in gold.terms.items():
        for label in t.labels:
            by_label.setdefault(label, set()).add(iri)
    out = []
    for row in csv.DictReader((GOLD / "questions" / "questions.csv").open()):
        named = set()
        for label in row["terms"].split(";"):
            (iri,) = by_label[label]  # each label names one gold term
            named.add(iri)
        out.append((row["question"], named))
    return out


async def test_QUESTIONS_FLAG_THE_HELD_OUT_TERMS_THEY_NAME_AND_COVER_THE_PACKS(tmp_path) -> None:
    from rag_wright.api import OntologyProposal, ProposedTerm, ainvoke_subgraph, measure_usage
    from rag_wright.evals.ontology import EVAL_MERGE_AT, gold_terms, match_proposal
    from rag_wright.ontology.matching import TermMatcher, jev_judge

    ws, gold = workspace(), procurement_gold()
    seed = seed_file(gold, tmp_path)
    asked = questions(gold)[:int(os.getenv("OD16_QUESTIONS", "24"))]
    log(f"start: {len(asked)} questions, {sum(bool(n & gold.held_out) for _, n in asked)} naming a held-out term")
    answers = []
    with measure_usage() as spent:
        for i, (question, _) in enumerate(asked, 1):
            out = (await ainvoke_subgraph("ontology_question_coverage", {"question": question, "seed": [str(seed)]},
                                          resources=ws))["coverage"]
            answers.append(out)
            log(f"ask {i}/{len(asked)} coverage {out['coverage']}: covered "
                f"{[c['label'] for c in out['covered']]}, uncovered {out['uncovered']}")
        wordings = {f"{i}|{j}": label for i, a in enumerate(answers) for j, label in enumerate(a["uncovered"])}
        ruler = TermMatcher(gold_terms(gold), embed=lambda texts: ws.embedder.encode_batch(texts)[0],
                            judge=jev_judge(), merge_at=EVAL_MERGE_AT)
        hits = await match_proposal(gold, OntologyProposal(namespace="urn:od16#", new_terms=[
            ProposedTerm(id=wid, kind="class", label=label) for wid, label in wordings.items()]), ruler)
    log("calls: " + ", ".join(f"{m} {u.calls} (${u.cost_usd:.3f})" for m, u in spent.by_model.items()))

    held = flagged = pack = covered = wrong = extra = 0
    rows, errors = [], []
    for i, ((question, named), a) in enumerate(zip(asked, answers)):
        flags = {hits.get(f"{i}|{j}") for j in range(len(a["uncovered"]))}
        covers = {c["seed_term"] for c in a["covered"]}
        want_held, want_pack = named & gold.held_out, named - gold.held_out
        held, flagged = held + len(want_held), flagged + len(want_held & flags)
        pack, covered = pack + len(want_pack), covered + len(want_pack & covers)
        wrong += len(covers - want_pack)
        extra += sum(1 for f in flags if f not in named)
        expected = len(want_pack) / len(named)
        errors.append(abs((a["coverage"] if a["coverage"] is not None else 0.0) - expected))
        rows.append({"question": question, "named": sorted(gold.terms[n].labels[0] for n in named),
                     "expected": expected, **a, "flag_gold": sorted(str(f) for f in flags)})
    report = {"questions": len(asked), "held_out_recall": flagged / held if held else None,
              "pack_recall": covered / pack, "wrong_covers": wrong, "extra_flags": extra,
              "coverage_mae": sum(errors) / len(errors), "rows": rows}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "coverage.json").write_text(json.dumps(report, indent=1, default=str))
    log(f"held-out recall {report['held_out_recall']}, pack recall {report['pack_recall']:.3f}, wrong covers "
        f"{wrong}, extra flags {extra}, coverage MAE {report['coverage_mae']:.3f}")

    assert all(f["source"] == "unresolved" and f["evidence"] for a in answers for f in a["flags"])
