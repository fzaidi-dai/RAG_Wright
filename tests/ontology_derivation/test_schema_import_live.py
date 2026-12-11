"""OD-9 live: the imported OCDS layout through Link against the whole ePO + CPV seed (BGE-M3, Jev judge and placement;
no Qwen, at most about 70 Jev calls). Reported: what Link finds covered (with the seed term), new (with its parent,
domain and range) and uncertain. Writes `eval_outputs/od9/proposal.json`."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from rag_wright.evals.ontology import gold_terms
from rag_wright.ontology.derivation import jev_decide, link_terms
from rag_wright.ontology.matching import jev_judge
from rag_wright.ontology.schema_import import import_ddl
from tests.ontology_derivation.procurement import procurement_gold

pytestmark = [pytest.mark.model, pytest.mark.embed]

DDL = Path(__file__).parent / "gold" / "schema" / "ocds_tables.sql"
OUT = Path(__file__).resolve().parents[2] / "eval_outputs" / "od9"


def log(message: str) -> None:
    print(f"[import] {message}", flush=True)


async def test_THE_IMPORTED_SCHEMA_LINKS_AGAINST_THE_SEED() -> None:
    from dotenv import load_dotenv

    from rag_wright.api import engine_capabilities, register_capability
    from rag_wright.capabilities.embedding import BGEM3Embedder

    load_dotenv()
    register_capability(next(c for c in engine_capabilities() if c.slug == "jev_decision"))
    seed = gold_terms(procurement_gold())
    terms = import_ddl(DDL.read_text(), dialect="postgres")
    log(f"start: {len(terms)} imported terms, seed {len(seed)} terms, at most ~{len(terms) + 28} Jev calls")
    embedder = BGEM3Embedder()
    done = Counter()
    judge, place = jev_judge(), jev_decide()

    async def counted_judge(wording, candidates):
        out = await judge(wording, candidates)
        done["judge"] += 1
        log(f"judge {done['judge']}/{len(terms)}")
        return out

    async def counted_place(state, questions):
        out = await place(state, questions)
        done["place"] += 1
        log(f"place {done['place']}")
        return out

    proposal = await link_terms(terms, seed, namespace="http://derived.example/ocds#",
                                embed=lambda x: embedder.encode_batch(x)[0], judge=counted_judge,
                                place=counted_place)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "proposal.json").write_text(proposal.model_dump_json(indent=1))
    labels = {t.id: t.label for t in seed}
    name = lambda ref: labels.get(ref) or ref.rsplit("#", 1)[-1]  # noqa: E731
    for c in proposal.covered:
        log(f"covered  {c.label!r} -> {name(c.seed_term)!r}")
    for t in proposal.new_terms:
        log(f"new      {t.kind} {t.label!r} parent={name(t.parent) if t.parent else None} "
            f"domain={[name(d) for d in t.domain]} range={[name(r) for r in t.range]}")
    for t in proposal.uncertain:
        log(f"uncertain {t.kind} {t.label!r}")
    log(f"covered {len(proposal.covered)}, new {len(proposal.new_terms)}, uncertain {len(proposal.uncertain)}; "
        f"calls {dict(done)}")
    assert len(proposal.covered) + len(proposal.new_terms) + len(proposal.uncertain) == len(terms)
