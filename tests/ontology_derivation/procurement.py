"""The procurement gold as the derivation tests read it: each TED notice as one unit (one span per English field),
the gold ontology graph, and the gold built over the notices with the codes their text supports."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import rdflib

from rag_wright.contracts.ingestion import Span, Unit

GOLD = Path(__file__).parent / "gold"
FIELDS = [("BT-21-Procedure", "Title"), ("BT-24-Procedure", "Description"), ("BT-21-Lot", "Lot title"),
          ("BT-24-Lot", "Lot description"), ("selection-criterion-description-lot", "Selection criteria"),
          ("award-criterion-name-lot", "Award criteria"), ("award-criterion-description-lot", "Award criterion")]


def _units(n: int) -> list[Unit]:
    units = []
    for index, line in enumerate((GOLD / "ted" / "notices.jsonl").read_text().splitlines()[:n]):
        notice, chunk, spans, start = json.loads(line), f"ted:{index}#c0", [], 0
        for key, heading in FIELDS:
            value = notice.get(key)
            if not value:
                continue
            text = f"{heading}: " + "; ".join(value if isinstance(value, list) else [value]) + "\n"
            spans.append(Span(span_id=f"{chunk}#{len(spans)}", parent_chunk_id=chunk, span_index=len(spans),
                              start=start, end=start + len(text), text=text))
            start += len(text)
        units.append(Unit(index=index, anchor=spans[0], spans=spans, text="".join(s.text for s in spans)))
    return units


CPV = "http://data.europa.eu/cpv/cpv/"


def notices() -> list[dict]:
    return [json.loads(line) for line in (GOLD / "ted" / "notices.jsonl").read_text().splitlines()]


def graph() -> rdflib.Graph:
    g = rdflib.Graph()
    for path in sorted(json.loads((GOLD / "manifest.json").read_text())["sha256"]):
        if path.endswith(".ttl"):
            g.parse(GOLD / path)
    return g


def text_support() -> tuple[set[str], set[str]]:
    """From `gold/text_support.csv` (reviewed): the cited codes some notice's text names, and the terms whose label
    occurs in the corpus only in another sense. Only text-supported terms are fair to ask a deriver for."""
    rows = list(csv.DictReader(open(GOLD / "text_support.csv")))
    cited = {r["term"] for r in rows if r["basis"] == "cited" and r["supported"] == "yes"}
    other_sense = {r["term"] for r in rows if r["basis"] == "lexical" and r["supported"] == "no"}
    return cited, other_sense


def text_supported_codes() -> set[str]:
    return text_support()[0]


def procurement_gold(hold_out: float = 1 / 3, salt: str = "od-2"):
    """The gold over the 60 notices: terms the prose names in their sense, plus the cited codes the text names."""
    from rag_wright.evals.ontology import build_ontology_gold

    prose = [json.dumps({k: v for k, v in n.items() if k != "classification-cpv"}) for n in notices()]
    cited, other_sense = text_support()
    return build_ontology_gold(graph(), prose, hold_out=hold_out, salt=salt, also_supported=cited,
                               not_supported=other_sense)
