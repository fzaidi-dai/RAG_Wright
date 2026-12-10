"""OD-6 error analysis: trace every missed held-out term and every attachment error to the stage that lost it, from
the stage outputs the live gate writes (`eval_outputs/od6/`). No paid model call: key matches, plus BGE-M3 nearest
neighbours to show what the corpus said instead.

    uv run python scripts/analyse_od6_misses.py

A missed term falls in the first cause that fits:
  merged_or_routed  a candidate with its exact key was proposed, but its term was covered by a seed term, went to
                    review (uncertain), or became a new term the ruler matched to a different gold term
  ruler_miss        a new term with its exact key exists, but the ruler matched it to nothing
  not_proposed      no candidate has its key; the nearest candidates (BGE-M3) show what the corpus called it instead
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "eval_outputs" / "od6"


def main() -> None:
    from rag_wright.capabilities.embedding import BGEM3Embedder
    from rag_wright.ontology.matching import family, term_key
    from tests.ontology_derivation.procurement import procurement_gold

    gold = procurement_gold()
    load = lambda name: json.loads((OUT / name).read_text())  # noqa: E731
    candidates, terms, proposal = load("candidates.json"), load("terms.json"), load("proposal.json")
    matches, score = load("matches.json"), load("score.json")
    found = {g for g in matches.values() if g in gold.held_out}
    factored = {iri for iri in gold.held_out if gold.terms[iri].labels[0] in set(score["diagnostics"]["factored"])}
    missed = sorted(set(load("held_out.json")) - found - factored, key=lambda i: gold.terms[i].labels[0])

    term_of = {}  # candidate key -> the consolidated term holding it
    for t in terms:
        for m in t["members"]:
            term_of.setdefault((family(m["kind"]), term_key(m["label"])), t)
    outcome = {}  # consolidated label -> where Link put it
    for r in proposal.get("rejected", []):
        outcome[r["label"]] = "rejected by Judge"
    for c in proposal["covered"]:
        outcome[c["label"]] = f"covered by {c['seed_term'].rsplit('/', 1)[-1].rsplit('#', 1)[-1]}"
    for u in proposal["uncertain"]:
        outcome[u["label"]] = "uncertain (review)"
    new_by_label = {n["label"]: n for n in proposal["new_terms"]}

    embedder = BGEM3Embedder()
    labels = sorted({c["label"] for c in candidates})
    vectors = np.array(embedder.encode_batch(labels)[0])
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)

    causes, rows = Counter(), []
    for iri in missed:
        g = gold.terms[iri]
        key = (family(g.kind), term_key(g.labels[0]))
        held = term_of.get(key)
        if held is not None:
            where = outcome.get(held["label"])
            if where is None:
                n = new_by_label.get(held["label"])
                hit = matches.get(n["id"]) if n else None
                where = f"new, ruler matched {hit.rsplit('#', 1)[-1].rsplit('/', 1)[-1]}" if hit else "new, ruler: nothing"
            cause = "ruler_miss" if where == "new, ruler: nothing" else "merged_or_routed"
            detail = f"proposed as {held['label']!r} -> {where}"
        else:
            q = np.array(embedder.encode_batch([g.labels[0]])[0][0])
            q /= np.linalg.norm(q)
            near = [labels[j] for j in np.argsort(-(vectors @ q))[:3]]
            cause, detail = "not_proposed", f"nearest candidates: {near}"
        causes[cause] += 1
        rows.append((cause, g.kind, g.labels[0], detail))
    print(f"held out {len(load('held_out.json'))}, found {len(found)} exact + {len(factored)} factored, "
          f"missed {len(missed)}: {dict(causes)}")
    for row in sorted(rows):
        print(f"  [{row[0]}] {row[1]:17} {row[2]!r}: {row[3]}")
    print("attachment errors:")
    for error in score["diagnostics"]["attachment_errors"]:
        print("  " + error.replace("http://data.europa.eu/a4g/ontology#", "epo:").replace(
            "http://data.europa.eu/cpv/cpv/", "cpv:").replace("http://derived.example/procurement#", "new:"))


if __name__ == "__main__":
    main()
