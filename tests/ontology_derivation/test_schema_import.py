"""OD-9: the deterministic schema importer. SQL DDL becomes the terms Link reads, with no model: a table is a class (its
comment the definition), a column an attribute, a foreign key a relation to the table it references, a table that only
joins two others a relation between them, and a closed list (a CHECK ... IN or an ENUM type) a value set with its
members. A single-column primary key is a surrogate key, not a term. Scored exactly against a hand-labelled OCDS
layout (`gold/schema/`). Hermetic."""

from __future__ import annotations

import csv
from pathlib import Path

from rag_wright.ontology.schema_import import import_ddl

GOLD = Path(__file__).parent / "gold" / "schema"


def _row(kind, label, parent, domain, range_) -> tuple:
    return kind, label, parent, frozenset(domain), frozenset(range_)


def test_THE_OCDS_LAYOUT_IMPORTS_EXACTLY_AS_LABELLED() -> None:
    want = {_row(r["kind"], r["label"], r["parent"], filter(None, r["domain"].split(";")),
                 filter(None, r["range"].split(";")))
            for r in csv.DictReader((GOLD / "ocds_terms.csv").open())}
    terms = import_ddl((GOLD / "ocds_tables.sql").read_text(), dialect="postgres")
    got = {_row(t.kind, t.label, next(iter(t.parent), ""), t.domain, t.range) for t in terms}
    assert len(got) == len(terms), "one term per concept"
    print(f"[import] precision {len(got & want) / len(got):.2f} recall {len(got & want) / len(want):.2f}")
    assert got - want == set() and want - got == set()


def test_EVERY_TERM_CITES_THE_STATEMENT_IT_CAME_FROM() -> None:
    terms = {t.label: t for t in import_ddl((GOLD / "ocds_tables.sql").read_text(), dialect="postgres")}
    assert terms["Organization"].definition == "A party taking part in a contracting process"
    quote = terms["has procuring entity"].members[0].evidence
    assert quote.unit_id == "tender" and "REFERENCES organization" in quote.quote
    assert all(m.evidence for t in terms.values() for m in t.members)


def test_A_JOIN_TABLE_IS_A_RELATION_AND_A_SURROGATE_KEY_IS_NO_TERM() -> None:
    terms = import_ddl("CREATE TABLE a (id INT PRIMARY KEY, code TEXT);"
                       "CREATE TABLE b (id INT PRIMARY KEY);"
                       "CREATE TABLE a_b (a_id INT REFERENCES a (id), b_id INT REFERENCES b (id),"
                       " PRIMARY KEY (a_id, b_id));")
    assert {(t.kind, t.label) for t in terms} == {("class", "A"), ("class", "B"), ("datatype_property", "has code"),
                                                  ("object_property", "has b")}
