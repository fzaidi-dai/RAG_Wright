"""OD-6, option (a): mark which cited CPV codes a notice's TEXT names, so the derivation eval asks only for terms a
deriver can find.

A notice is classified under CPV codes, but the classification is metadata, not the text Propose reads. For every
(notice, cited code) pair whose label the text does not already contain word for word, the decision model answers one
yes/no: does the notice's text (the fields Propose reads) name or describe that work type, in any wording? A code is
text-supported when some notice's text names it (probability of yes at least 0.5).

The same check covers every other term the gold counts as supported because its label occurs in the corpus: for up
to three notices whose text contains the label, the model is asked whether the text uses the term in its sense (the
term's definition), so a word in an organisation's name ("Fund") or a common word ("purpose") is not counted.

    uv run python scripts/mark_text_support.py [--concurrency 8]

Writes `tests/ontology_derivation/gold/text_support.csv` (one row per code: its best notice, probability, `supported`,
`reviewed_by`), a REVIEWED decision file: a person spot-checks it before it is trusted. Prints X/N progress.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import re
import sys
import time
from pathlib import Path

from rdflib import RDF, URIRef
from rdflib.namespace import SKOS

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.ontology_derivation.procurement import CPV, GOLD, _units, graph, notices  # noqa: E402

OUT = GOLD / "text_support.csv"


def log(message: str) -> None:
    print(message, flush=True)


def _squash(text: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", text.lower()).split())


async def main() -> None:
    from dotenv import load_dotenv

    from rag_wright.api import ainvoke_model, engine_capabilities, register_capability

    load_dotenv(ROOT / ".env")
    register_capability(next(c for c in engine_capabilities() if c.slug == "jev_decision"))
    parser = argparse.ArgumentParser()
    parser.add_argument("--concurrency", type=int, default=8)
    args = parser.parse_args()
    g = graph()
    concepts = {str(c) for c in g.subjects(RDF.type, SKOS.Concept) if str(c).startswith(CPV)}
    label = {c: str(g.value(URIRef(c), SKOS.prefLabel)) for c in concepts}
    broader = {c: str(g.value(URIRef(str(g.value(URIRef(c), SKOS.broader))), SKOS.prefLabel) or "")
               if g.value(URIRef(c), SKOS.broader) is not None else "" for c in concepts}
    units = _units(len(notices()))
    pairs = []  # (code, notice index, already in the text word for word)
    for unit, notice in zip(units, notices()):
        for code in dict.fromkeys(notice["classification-cpv"]):
            term = CPV + code
            if term in concepts:
                pairs.append((term, unit.index, f" {_squash(label[term])} " in f" {_squash(unit.text)} "))
    asked = [p for p in pairs if not p[2]]
    log(f"[support] start: {len(pairs)} notice/code pairs, {len({p[0] for p in pairs})} codes; "
        f"{len(pairs) - len(asked)} named word for word; {len(asked)} decision-model calls")
    sem, done, started = asyncio.Semaphore(args.concurrency), 0, time.perf_counter()
    text = {u.index: u.text for u in units}

    async def ask(term: str, index: int) -> float:
        nonlocal done
        state = {"text": text[index], "term": {"label": label[term], "a kind of": broader[term]}}
        question = {"named": {"type": "noul",
                              "instructions": "Does the `text` name or describe the `term`, in any wording?",
                              "criteria": {"true": "The text speaks of this kind of work (by its name, a synonym, or "
                                                   "a description of it).",
                                           "false": "The text never speaks of this kind of work; it is at most "
                                                    "implied by the broader subject."}}}
        async with sem:
            reply = await ainvoke_model("jev_decision", {"state": state, "questions": question}, resources=None)
        done += 1
        if done % 20 == 0 or done == len(asked):
            log(f"[support] {done}/{len(asked)} ({time.perf_counter() - started:.0f}s)")
        return float(reply["answers"]["named"]["noul"])

    yes = await asyncio.gather(*(ask(term, index) for term, index, _ in asked))

    from rag_wright.evals.ontology import build_ontology_gold, normalise

    prose = [json.dumps({k: v for k, v in n.items() if k != "classification-cpv"}) for n in notices()]
    lexical = build_ontology_gold(g, prose, hold_out=0.0)
    words = {iri: normalise(t.labels[0]) for iri, t in lexical.terms.items() if iri in lexical.supported
             and not iri.startswith(CPV)}
    sense_pairs = [(iri, u.index) for iri, w in words.items()
                   for u in [u for u in units if f" {w} " in f" {normalise(u.text)} "][:3]]
    log(f"[support] sense: {len(words)} lexically supported terms, {len(sense_pairs)} decision-model calls")
    done, started = 0, time.perf_counter()

    async def sense(iri: str, index: int) -> float:
        nonlocal done
        term = lexical.terms[iri]
        state = {"text": text[index], "term": {"label": term.labels[0], "meaning": term.definition[:300]}}
        question = {"used": {"type": "noul",
                             "instructions": "Does the `text` use the `term` with its `meaning`?",
                             "criteria": {"true": "The text speaks of this concept, with this meaning.",
                                          "false": "The word appears only in another sense (a name, a phrase about "
                                                   "something else) or not at all."}}}
        async with sem:
            reply = await ainvoke_model("jev_decision", {"state": state, "questions": question}, resources=None)
        done += 1
        if done % 20 == 0 or done == len(sense_pairs):
            log(f"[support] sense {done}/{len(sense_pairs)} ({time.perf_counter() - started:.0f}s)")
        return float(reply["answers"]["used"]["noul"])

    used = await asyncio.gather(*(sense(iri, index) for iri, index in sense_pairs))
    best: dict[str, tuple[float, int]] = {}
    for term, index, verbatim in pairs:
        if verbatim:
            best[term] = max(best.get(term, (0.0, index)), (1.0, index))
    for (term, index, _), p in zip(asked, yes):
        best[term] = max(best.get(term, (0.0, index)), (p, index))
    with open(OUT, "w", newline="") as sink:
        writer = csv.writer(sink, lineterminator="\n")
        writer.writerow(["term", "label", "basis", "notice", "p_named", "supported", "reviewed_by"])
        for term in sorted(best):
            p, index = best[term]
            writer.writerow([term, label[term], "cited", notices()[index]["publication-number"], f"{p:.2f}",
                             "yes" if p >= 0.5 else "no", "jev (first pass)"])
        sense_best: dict[str, tuple[float, int]] = {iri: (0.0, -1) for iri in words}
        for (iri, index), p in zip(sense_pairs, used):
            sense_best[iri] = max(sense_best[iri], (p, index))
        for iri in sorted(sense_best):
            p, index = sense_best[iri]
            writer.writerow([iri, lexical.terms[iri].labels[0], "lexical",
                             notices()[index]["publication-number"] if index >= 0 else "", f"{p:.2f}",
                             "yes" if p >= 0.5 else "no", "jev (first pass)"])
    supported = sum(p >= 0.5 for p, _ in best.values())
    kept = sum(p >= 0.5 for p, _ in sense_best.values())
    log(f"[support] done: {supported} of {len(best)} cited codes and {kept} of {len(sense_best)} lexically supported "
        f"terms text-supported; written {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    asyncio.run(main())
