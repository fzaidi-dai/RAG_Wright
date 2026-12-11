"""RAG_Wright ontology derivation: propose the terms your documents use that your pack does not have yet, review them,
and write the reviewed additions as a pack file.

A product brings:
  - its pack (`quickstart_data/pack.ttl`, the seed: read, never written; this one declares record types only, so the
    run derives every term from the documents);
  - its documents, as extraction units (here, one unit per section of each report);
  - optionally a database schema (SQL DDL), imported without a model.
The engine runs the `ontology_registry_derivation` capability by name: Propose (a model, each term with a verbatim
quote), Ground (the quote must be in its unit), Consolidate, Judge (is it a term of the domain?), Link (against the
seed) and Emit. A person then decides each review item, and the reviewed additions load as a pack. Everything is
imported from `rag_wright.api`.

Prerequisites (docs/installation.md): ArcadeDB running, with ARCADEDB_* in a .env at the repo root; a model provider
(OPENROUTER_API_KEY in .env by default; the decision model, Jev, is reached with the same key).

Run from the repo root:
    uv run python examples/ontology_derivation.py
"""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path

from dotenv import load_dotenv

from rag_wright.api import (
    EngineConfig,
    OntologyProposal,
    ReviewDecision,
    Span,
    StoreConfig,
    Unit,
    ainvoke_subgraph,
    apply_decisions,
    emit_additions,
    engine_capabilities,
    measure_usage,
    open_workspace,
    register_capability,
)

DATA = Path(__file__).resolve().parent / "quickstart_data"
PACK_TTL = DATA / "pack.ttl"
REPORTS = [DATA / "spring_quality_report.md", DATA / "summer_quality_report.md"]
NAMESPACE = "https://example.org/quality-reports/derived#"
SCHEMA = """
CREATE TABLE batch (
    batch_id TEXT PRIMARY KEY,
    tensile_strength NUMERIC,
    verdict TEXT CHECK (verdict IN ('pass', 'fail'))
);
"""


def units(paths: list[Path]) -> tuple[list[Unit], list[str]]:
    """One unit per `## ` section of each report, each paragraph a span; and the document each unit is from."""
    out, documents = [], []
    for path in paths:
        for section in re.split(r"\n(?=## )", path.read_text(encoding="utf-8")):
            chunk, spans, start = f"{path.stem}#c{len(out)}", [], 0
            for paragraph in re.split(r"(?<=\n)\n", section):
                if paragraph.strip():
                    spans.append(Span(span_id=f"{chunk}#{len(spans)}", parent_chunk_id=chunk, span_index=len(spans),
                                      start=start, end=start + len(paragraph), text=paragraph))
                start += len(paragraph)
            if spans:
                out.append(Unit(index=len(out), anchor=spans[0], spans=spans, text="".join(s.text for s in spans)))
                documents.append(path.stem)
    return out, documents


def review(proposal: OntologyProposal) -> list[ReviewDecision]:
    """Stands in for a person: accept every new class and value, reject the rest. Your product shows each review item
    (`review_items(proposal)`) on a screen and records what the reviewer decides."""
    return [ReviewDecision(id=t.id, action="accept" if t.kind in ("class", "value") else "reject",
                           reviewer="example") for t in proposal.new_terms]


async def main(corpus: str = "ontology_derivation_demo"):
    load_dotenv()
    for slug in ("jev_decision", "ontology_registry_derivation"):  # opt in to the engine capabilities used
        register_capability(next(c for c in engine_capabilities() if c.slug == slug))
    ws = open_workspace(EngineConfig(store=StoreConfig(
        host=os.environ.get("ARCADEDB_HOST", "localhost"), port=os.environ.get("ARCADEDB_PORT", "2480"),
        user=os.environ.get("ARCADEDB_USER", "root"), password=os.environ["ARCADEDB_PASSWORD"],
        protocol=os.environ.get("ARCADEDB_PROTOCOL", "http"))), corpus=corpus, reset=True)
    found, documents = units(REPORTS)

    with measure_usage() as usage:
        out = await ainvoke_subgraph("ontology_registry_derivation", {
            "namespace": NAMESPACE, "seed": [str(PACK_TTL)], "ddl": SCHEMA, "dialect": "postgres",
            "units": [u.model_dump() for u in found], "documents": documents}, resources=ws)
    proposal = OntologyProposal.model_validate(out["proposal"])
    print(f"{len(found)} units -> {len(proposal.new_terms)} new term(s), {len(proposal.rejected)} rejected, "
          f"{len(out['review'])} review item(s)")
    for t in proposal.new_terms:
        quote = t.evidence[0].quote if t.evidence else ""
        print(f"  {t.kind:18} {t.label!r}  {quote[:60]!r}")

    reviewed = apply_decisions(proposal, review(proposal))
    additions = Path("ontology_additions.ttl")
    additions.write_text(emit_additions(reviewed), encoding="utf-8")
    print(f"\n{len(reviewed.new_terms)} term(s) accepted; additions written to {additions}")
    print(f"=== USAGE === {usage.calls} model call(s), ${usage.cost_usd:.4f}")
    return proposal, reviewed, additions


if __name__ == "__main__":
    asyncio.run(main())
