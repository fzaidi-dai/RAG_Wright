"""OD-19a/b/c/d live: an OKF bundle derived through the `ontology_registry_derivation` capability by name, on a live
workspace. The bundle is Google's public `ga4` sample from the OKF reference repository (`OKF_BUNDLE`, default the
local clone); `OD19_CONCEPTS=2` is the smoke (the first concepts copied into a temporary bundle). No seed: the run
derives from nothing, so this checks the path end to end (every concept read, every new term cited to a concept's
paragraph or, for a concept's type, to the concepts carrying it, each `# Schema` column a property cited to its row,
each nested record a class, the additions load), not the quality of what is
proposed. Writes `eval_outputs/od19/`."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
from rdflib import Graph

from tests.ontology_derivation.test_coverage_live import workspace as _coverage_workspace

pytestmark = [pytest.mark.model, pytest.mark.embed, pytest.mark.store]

OUT = Path(__file__).resolve().parents[2] / "eval_outputs" / "od19"
BUNDLE = Path(os.getenv("OKF_BUNDLE", Path.home() / "work/knowledge-catalog/okf/bundles/ga4"))


def log(message: str) -> None:
    print(f"[od19] {message}", flush=True)


def _bundle(tmp_path: Path) -> Path:
    from rag_wright.ontology.okf_import import read_bundle

    limit = os.getenv("OD19_CONCEPTS")
    if not limit:
        return BUNDLE
    root = tmp_path / "bundle"
    for concept in read_bundle(BUNDLE)[:int(limit)]:
        target = root / f"{concept.id}.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(BUNDLE / f"{concept.id}.md", target)
    return root


async def test_A_BUNDLE_IS_DERIVED_BY_NAME_WITH_EVERY_TERM_CITED_TO_ITS_CONCEPT(tmp_path) -> None:
    from rag_wright.api import ainvoke_subgraph, engine_capabilities, measure_usage, register_capability
    from rag_wright.ontology.okf_import import bundle_issues, bundle_units, read_bundle, schema_terms

    if not BUNDLE.is_dir():
        pytest.skip(f"no OKF bundle at {BUNDLE}")
    ws = _coverage_workspace()
    register_capability(next(c for c in engine_capabilities() if c.slug == "ontology_registry_derivation"))
    bundle = _bundle(tmp_path)
    concepts = {f"okf:{c.id}" for c in read_bundle(bundle)}
    types: dict[str, set[str]] = {}
    for c in read_bundle(bundle):
        if c.type:
            types.setdefault(c.type, set()).add(f"okf:{c.id}")
    units, documents = bundle_units(read_bundle(bundle))
    document_of = {str(u.index): d for u, d in zip(units, documents)}
    log(f"start: {len(concepts)} concepts from {BUNDLE.name}")
    with measure_usage() as spent:
        out = await ainvoke_subgraph("ontology_registry_derivation",
                                     {"namespace": "urn:od19#", "okf": str(bundle)}, resources=ws)
    log("calls: " + ", ".join(f"{m} {u.calls} (${u.cost_usd:.3f})" for m, u in spent.by_model.items()))
    proposal = out["proposal"]
    new = proposal["new_terms"]
    cited = {e["span_id"].split("#")[0] for t in new for e in t["evidence"] if e.get("span_id")}
    log(f"new terms {len(new)}, rejected {len(proposal['rejected'])}, concepts cited {len(cited)}/{len(concepts)}")
    for t in new:
        log(f"  {t['kind']:<16} {t['label']:<40} {t['evidence'][0].get('span_id') or t['evidence'][0]['quote']}")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "proposal.json").write_text(json.dumps(out, indent=1, default=str))

    assert cited == concepts, "with no seed every concept yields a new term, each cited to a concept of the bundle"
    assert all(e.get("span_id") or e["quote"].startswith("type: ") for t in new for e in t["evidence"])
    # OD-19b: each type a class, found by its quote (merged with a read term, it may carry that term's wording), citing
    # only the concepts carrying it (evidence is capped at five a term)
    cites: dict[str, set[str]] = {}
    for t in new:
        for e in t["evidence"]:
            if e["quote"].startswith("type: "):
                assert t["kind"] == "class", t["label"]
                cites.setdefault(e["quote"].removeprefix("type: "), set()).add(document_of[e["unit_id"]])
    assert set(cites) == set(types) and all(cites[k] <= types[k] for k in types), cites
    # OD-19c/d: each schema term a new term of the kind it is declared as (OD-19d: a read wording never outvotes it),
    # its nested records classes; two declared terms merged keep one label, the other an alternative
    schema = {(c.kind, c.label) for c in schema_terms(read_bundle(bundle), units, documents)}
    found = {(t["kind"], label) for t in new for label in [t["label"], *t["alt_labels"]]}
    log(f"schema terms {len(schema)}, found {len(schema & found)}")
    assert schema <= found, sorted(schema - found)
    # OD-19d: what the bundle leaves out, each a source issue in the proposal and a review item
    issues = [(i.issue, i.note) for i in bundle_issues(read_bundle(bundle), units, documents)]
    log("source issues: " + "; ".join(note for _, note in issues))
    assert [(i["issue"], i["note"]) for i in proposal["source_issues"]] == issues
    assert sum(i["item"] == "source_issue" for i in out["review"]) == len(issues)
    assert len(Graph().parse(data=out["additions"], format="turtle")) > 0, "the additions load"
