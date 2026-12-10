"""OD-2: measure the matcher's step 3 -- a decision model saying how each candidate gold term relates to a wording:
same, broader, narrower, related or unrelated (only `same` may merge; the rest is review or a parent link).

For every business term in `tests/ontology_derivation/gold/matcher/relation_labels.csv`: one call whose state holds
the wording (its name and eForms description) and its candidates (label, kind, definition) -- BGE-M3's top K over
name + description, plus every term the labels name for it -- with one `choice` question per candidate and one
`noul` ("does any candidate record the same concept?"). Labelled (wording, term) pairs are scored; whether the right
`same` term was in BGE-M3's top K is reported apart (step 2).

    uv run python scripts/measure_ontology_matcher.py [--k 5] [--concurrency 8] [--reversed] [--judge jev|deepseek]

Writes `eval_outputs/ontology_matcher_relations.json` (every answer, with its probabilities); prints X/N progress.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import rdflib
from rdflib.namespace import SKOS

from rag_wright.evals.ontology import _terms

ROOT = Path(__file__).resolve().parents[1]
MATCHER = ROOT / "tests" / "ontology_derivation" / "gold" / "matcher"
OUT = ROOT / "eval_outputs" / "ontology_matcher_relations.json"
EPO = "http://data.europa.eu/a4g/ontology#"
RELATIONS = {
    "same": "The candidate records the same concept as the wording: one could replace the other. A wording that "
            "names an attribute is the same concept as the property that records that attribute.",
    "broader": "The candidate is a more general concept that includes what the wording names (the wording is a "
               "kind or part of it); not the same concept.",
    "narrower": "The candidate is a more specific concept than the wording (it is a kind or part of what the wording "
                "names); not the same concept.",
    "related": "The candidate is linked to the wording's concept (it describes, identifies, contains or points to "
               "it) but is neither the same, broader nor narrower.",
    "unrelated": "The candidate has nothing to do with the wording's concept."}


def log(message: str) -> None:
    print(message, flush=True)


def _graph() -> rdflib.Graph:
    graph = rdflib.Graph()
    for path in sorted(json.loads((MATCHER.parent / "manifest.json").read_text())["sha256"]):
        if path.startswith("epo/"):
            graph.parse(MATCHER.parent / path)
    return graph


LLM_MODEL = "deepseek/deepseek-v4-pro"


def _llm_judge(state: dict, relations: dict) -> dict:
    """The same judgement from an LLM through the tag-parse seam (ADR-0045): one typed field per candidate. An LLM
    gives no probabilities, so its answers come back without them."""
    from typing import Literal

    from pydantic import create_model

    from rag_wright.models.tag_structured import build_tag_structured

    outcome = Literal[tuple(relations)]  # type: ignore[valid-type]
    schema = create_model("Relations", **{cid: (outcome, ...) for cid in state["candidates"]})
    prompt = ("For each candidate ontology term, say how it relates to the wording. The outcomes:\n"
              + "\n".join(f"- {name}: {meaning}" for name, meaning in relations.items())
              + "\n\nThe wording and the candidates:\n" + json.dumps(state, indent=1, ensure_ascii=False))
    parsed = build_tag_structured(LLM_MODEL, schema, max_tokens=8192, label="od2-relation-judge").invoke(prompt)
    return {cid: {"choice": getattr(parsed, cid), "probabilities": None} for cid in state["candidates"]}


async def main() -> None:
    from dotenv import load_dotenv

    from rag_wright.api import ainvoke_model, engine_capabilities, register_capability
    from rag_wright.capabilities.embedding import BGEM3Embedder

    load_dotenv(ROOT / ".env")
    register_capability(next(c for c in engine_capabilities() if c.slug == "jev_decision"))
    parser = argparse.ArgumentParser()
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--judge", choices=["jev", "deepseek"], default="jev")
    parser.add_argument("--reversed", action="store_true", help="offer the outcomes in reverse order (Jev leans first)")
    args = parser.parse_args()
    relations = dict(reversed(RELATIONS.items())) if args.reversed else RELATIONS
    out = OUT.with_name(OUT.stem + ("_reversed" if args.reversed else "") + ("_deepseek" if args.judge == "deepseek" else "")
                        + ".json")

    graph = _graph()
    terms = _terms(graph)
    describe = {r["bt_id"]: r["description"] for r in csv.DictReader(open(MATCHER / "business_terms.csv"))}
    gold: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)  # (bt id, wording) -> {term iri: relation}
    for r in csv.DictReader(open(MATCHER / "relation_labels.csv")):
        gold[(r["bt_id"], r["business_term"])][EPO + r["epo_term"]] = r["relation"]
    wordings = sorted(gold)

    def definition(iri: str) -> str:
        return str(graph.value(rdflib.URIRef(iri), SKOS.definition) or "")[:400]

    iris = [i for i in terms if terms[i].kind != "value"]
    embedder = BGEM3Embedder()
    vectors = np.array(embedder.encode_batch([f"{terms[i].labels[0]}: {definition(i)}" for i in iris])[0])
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    queries = np.array(embedder.encode_batch([f"{w}: {describe.get(b, '')}" for b, w in wordings])[0])
    queries /= np.linalg.norm(queries, axis=1, keepdims=True)
    top = {key: [iris[j] for j in np.argsort(-row)[:args.k]] for key, row in zip(wordings, queries @ vectors.T)}
    log(f"[relations] start: {len(wordings)} wordings, {len(wordings)} decision-model calls, k={args.k}, "
        f"{sum(len(v) for v in gold.values())} labelled pairs")

    sem, done, started = asyncio.Semaphore(args.concurrency), 0, time.perf_counter()

    async def ask(key):
        nonlocal done
        bt, wording = key
        candidates = list(dict.fromkeys(top[key] + list(gold[key])))
        state = {"wording": {"name": wording, "description": describe.get(bt, "")},
                 "candidates": {f"c{i}": {"label": terms[iri].labels[0], "kind": terms[iri].kind.replace("_", " "),
                                          "definition": definition(iri)} for i, iri in enumerate(candidates)}}
        questions = {f"c{i}": {"type": "choice", "instructions": f"How does candidate `c{i}` relate to the `wording`?",
                               "criteria": relations} for i in range(len(candidates))}
        questions["any_same"] = {"type": "noul", "instructions": "Does any candidate record the same concept as the "
                                 "`wording`?", "criteria": {"true": "At least one candidate is the same concept.",
                                                            "false": "No candidate is the same concept."}}
        async with sem:
            try:
                if args.judge == "deepseek":
                    answers = await asyncio.to_thread(_llm_judge, state, relations)
                else:
                    answers = (await ainvoke_model("jev_decision", {"state": state, "questions": questions},
                                                   resources=None))["answers"]
                error = None
            except Exception as exc:  # a failed call is reported apart, never an answer
                answers, error = {}, repr(exc)
        done += 1
        if done % 10 == 0 or done == len(wordings):
            log(f"[relations] {done}/{len(wordings)} ({time.perf_counter() - started:.0f}s)")
        rows = [{"term": iri, "label": terms[iri].labels[0], "expected": gold[key].get(iri),
                 "in_top_k": iri in top[key], "answer": answers.get(f"c{i}", {}).get("choice"),
                 "probabilities": answers.get(f"c{i}", {}).get("probabilities")} for i, iri in enumerate(candidates)]
        return {"bt_id": bt, "wording": wording, "any_same": answers.get("any_same", {}).get("noul"),
                "error": error, "candidates": rows}

    results = await asyncio.gather(*(ask(k) for k in wordings))
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(results, indent=1))
    pairs = [c for r in results if not r["error"] for c in r["candidates"] if c["expected"]]
    confusion = Counter((c["expected"], c["answer"]) for c in pairs)
    log(f"[relations] errors {sum(bool(r['error']) for r in results)}; labelled pairs answered {len(pairs)}")
    for expected in RELATIONS:
        row = {a: confusion[(expected, a)] for a in RELATIONS if confusion[(expected, a)]}
        if row:
            log(f"[relations] expected {expected:9} -> {row}")
    log(f"[relations] written {out.relative_to(ROOT)}")


if __name__ == "__main__":
    asyncio.run(main())
