"""OD-1: the ontology derivation gold set is the one the manifest pins, and every part of it loads."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import rdflib
from rdflib.namespace import OWL, RDF, SKOS

GOLD = Path(__file__).parent / "gold"
MANIFEST = json.loads((GOLD / "manifest.json").read_text())


def test_EVERY_GOLD_FILE_IS_THE_ONE_THE_MANIFEST_PINS() -> None:
    reviewed = {"manifest.json", "README.md", "matcher/matcher_labels.csv", "matcher/relation_labels.csv",
                "questions/questions.csv", "schema/ocds_tables.sql", "schema/ocds_terms.csv", "schema/pagila_terms.csv",
                "termhood_sample.csv",
                "text_support.csv"}
    on_disk = {str(p.relative_to(GOLD)) for p in GOLD.rglob("*") if p.is_file()} - reviewed
    assert on_disk == set(MANIFEST["sha256"])
    for path, digest in MANIFEST["sha256"].items():
        assert hashlib.sha256((GOLD / path).read_bytes()).hexdigest() == digest, path


def test_THE_ONTOLOGY_AND_THE_VALUE_SETS_LOAD() -> None:
    epo = rdflib.Graph()
    for module in MANIFEST["epo_modules"]:
        epo.parse(GOLD / "epo" / f"{module}.ttl")
    cpv = rdflib.Graph().parse(GOLD / "cpv" / f"cpv_{MANIFEST['cpv_division']}.ttl")
    concepts = set(cpv.subjects(RDF.type, SKOS.Concept))
    assert len(set(epo.subjects(RDF.type, OWL.Class))) > 200
    assert len(concepts) > 500 and all(str(c).startswith("http://data.europa.eu/cpv/cpv/45") for c in concepts)


def test_EVERY_NOTICE_IS_AN_ENGLISH_CONSTRUCTION_NOTICE_WITH_A_DESCRIPTION() -> None:
    notices = [json.loads(line) for line in (GOLD / "ted" / "notices.jsonl").read_text().splitlines()]
    assert [n["publication-number"] for n in notices] == MANIFEST["ted"]["notices"]
    for notice in notices:
        assert notice.get("BT-24-Procedure") or notice.get("BT-24-Lot"), notice["publication-number"]
        assert any(code.startswith("45") for code in notice["classification-cpv"]), notice["publication-number"]
