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


XSD = "http://www.w3.org/2001/XMLSchema#"


def test_A_COLUMN_TYPE_IS_THE_ATTRIBUTES_XSD_RANGE() -> None:
    """OD-9b (a): the declared type is kept as the attribute's datatype; a type with no XSD counterpart is left open."""
    terms = {t.label: t for t in import_ddl(
        "CREATE TABLE t (id SERIAL PRIMARY KEY, n INTEGER, s SMALLINT, b BIGINT, f REAL, d DOUBLE PRECISION,"
        " m NUMERIC(9, 2), ok BOOLEAN, day DATE, at TIMESTAMPTZ, raw BYTEA, word VARCHAR(9), doc JSONB)",
        dialect="postgres")}
    assert {label: set(t.range) for label, t in terms.items() if t.kind == "datatype_property"} == {
        "has n": {XSD + "int"}, "has s": {XSD + "short"}, "has b": {XSD + "long"}, "has f": {XSD + "float"},
        "has d": {XSD + "double"}, "has m": {XSD + "decimal"}, "has ok": {XSD + "boolean"}, "has day": {XSD + "date"},
        "has at": {XSD + "dateTime"}, "has raw": {XSD + "base64Binary"}, "has word": {XSD + "string"}, "has doc": set()}


async def test_THE_TYPE_REACHES_THE_ADDITIONS_AND_THE_STORE_PROPERTY() -> None:
    """Through Link (an empty seed: every term is new) the range stays the XSD datatype, the additions say so in
    `rdfs:range`, and the schema proposal's property takes the store type it maps to (STRING where none is declared,
    or where the tables sharing the attribute declare different types)."""
    from rdflib import Graph, URIRef
    from rdflib.namespace import RDFS

    from rag_wright.ontology.derivation import emit_additions, link_terms, schema_proposals

    ns = "https://example.org/t#"
    proposal = await link_terms(import_ddl("CREATE TABLE award (id TEXT PRIMARY KEY, award_date DATE,"
                                           " amount NUMERIC(18, 2), seats INT, note JSONB, active BOOLEAN);"
                                           "CREATE TABLE staff (id INT PRIMARY KEY, active INT)", dialect="postgres"),
                                [], namespace=ns, embed=None, judge=None)
    by_label = {t.label: t for t in proposal.new_terms}
    assert by_label["has award date"].range == [XSD + "date"]
    assert by_label["has active"].range == [], "tables that disagree on its type leave it open"
    schema = {s.vertex_name: s for s in schema_proposals(proposal)}["Award"]
    assert {p.name: p.type for p in schema.properties} == {
        "award_id": "STRING", "has_award_date": "DATE", "has_amount": "DECIMAL", "has_seats": "INTEGER",
        "has_note": "STRING", "has_active": "STRING"}
    ttl = Graph().parse(data=emit_additions(proposal), format="turtle")
    assert (URIRef(by_label["has amount"].id), RDFS.range, URIRef(XSD + "decimal")) in ttl


PG_DUMP = r"""
\restrict k3Y
SET statement_timeout = 0;
CREATE DOMAIN public.year AS integer
	CONSTRAINT year_check CHECK (((VALUE >= 1901) AND (VALUE <= 2155)));
CREATE TYPE public.rating AS ENUM ('G', 'PG');
CREATE FUNCTION public.last_day(timestamp with time zone) RETURNS date
    LANGUAGE sql IMMUTABLE STRICT
    AS $_$ SELECT CASE WHEN EXTRACT(MONTH FROM $1) = 12 THEN 1 END $_$;
CREATE TABLE public.film (
    film_id integer DEFAULT nextval('public.film_film_id_seq'::regclass) NOT NULL,
    title text NOT NULL,
    release_year public.year,
    rating public.rating DEFAULT 'G'::public.rating,
    status text,
    CONSTRAINT film_status_check CHECK ((status = ANY (ARRAY['draft'::text, 'released'::text])))
);
CREATE TABLE public.store (store_id integer NOT NULL, name text);
CREATE TABLE public.payment (payment_id integer NOT NULL, store_id integer, film_id integer, amount numeric(5,2))
PARTITION BY RANGE (payment_id);
CREATE TABLE public.payment_p1 (payment_id integer NOT NULL, store_id integer, film_id integer,
    amount numeric(5,2));
ALTER TABLE ONLY public.payment ATTACH PARTITION public.payment_p1 FOR VALUES FROM (0) TO (100);
CREATE VIEW public.film_list AS SELECT film.title FROM public.film;
ALTER TABLE ONLY public.film ADD CONSTRAINT film_pkey PRIMARY KEY (film_id);
ALTER TABLE ONLY public.store ADD CONSTRAINT store_pkey PRIMARY KEY (store_id);
ALTER TABLE ONLY public.payment ADD CONSTRAINT payment_pkey PRIMARY KEY (payment_id);
ALTER TABLE public.payment
    ADD CONSTRAINT payment_store_id_fkey FOREIGN KEY (store_id) REFERENCES public.store(store_id);
ALTER TABLE ONLY public.payment_p1
    ADD CONSTRAINT payment_p1_film_id_fkey FOREIGN KEY (film_id) REFERENCES public.film(film_id);
\unrestrict k3Y
"""


def test_A_PG_DUMP_IMPORTS_AS_ITS_DECLARED_SCHEMA() -> None:
    """OD-9b: a `pg_dump --schema-only` script as it really comes: psql meta-commands, functions and views around the
    tables, keys added by `ALTER TABLE`, a check as Postgres prints it (`= ANY (ARRAY[...])`), a partition attached to
    its parent (not a class of its own, its keys the parent's) and a domain typed as its base type."""
    got = {(t.kind, t.label, next(iter(t.parent), ""), frozenset(t.domain), frozenset(t.range))
           for t in import_ddl(PG_DUMP, dialect="postgres")}
    assert got == {
        ("class", "Film", "", frozenset(), frozenset()), ("class", "Store", "", frozenset(), frozenset()),
        ("class", "Payment", "", frozenset(), frozenset()),
        ("datatype_property", "has title", "", frozenset({"Film"}), frozenset({XSD + "string"})),
        ("datatype_property", "has release year", "", frozenset({"Film"}), frozenset({XSD + "int"})),
        ("datatype_property", "has name", "", frozenset({"Store"}), frozenset({XSD + "string"})),
        ("datatype_property", "has amount", "", frozenset({"Payment"}), frozenset({XSD + "decimal"})),
        ("value", "Rating", "", frozenset(), frozenset()), ("value", "G", "Rating", frozenset(), frozenset()),
        ("value", "PG", "Rating", frozenset(), frozenset()),
        ("object_property", "has rating", "", frozenset({"Film"}), frozenset({"Rating"})),
        ("value", "Film status", "", frozenset(), frozenset()),
        ("value", "Draft", "Film status", frozenset(), frozenset()),
        ("value", "Released", "Film status", frozenset(), frozenset()),
        ("object_property", "has status", "", frozenset({"Film"}), frozenset({"Film status"})),
        ("object_property", "has store", "", frozenset({"Payment"}), frozenset({"Store"})),
        ("object_property", "has film", "", frozenset({"Payment"}), frozenset({"Film"}))}
    store = next(t for t in import_ddl(PG_DUMP, dialect="postgres") if t.label == "has store")
    assert store.members[0].evidence.quote.startswith(
        "ALTER TABLE public.payment ADD CONSTRAINT payment_store_id_fkey"), "a key added by ALTER TABLE cites it"


def _terms(rows) -> set:
    return {_row(r["kind"], r["label"], r["parent"], filter(None, r["domain"].split(";")),
                 filter(None, r["range"].split(";"))) for r in rows}


def test_THE_PAGILA_DUMP_IMPORTS_AS_ITS_LIVE_CATALOG_DOES() -> None:
    """The real `pg_dump --schema-only` of pagila (functions, views, triggers, 52 partitions, a domain, an enum) gives
    the terms its live catalog gives (`pagila_terms.csv`, written from `postgres_ddl` and checked by hand; the live
    side is `test_postgres_import_live.py`)."""
    want = _terms(csv.DictReader((GOLD / "pagila_terms.csv").open()))
    got = {_row(t.kind, t.label, next(iter(t.parent), ""), t.domain, t.range)
           for t in import_ddl((GOLD / "pagila_dump.sql").read_text(), dialect="postgres")}
    assert got - want == set() and want - got == set()


def test_A_REFERENCE_IS_PICKED_BY_ITS_VALUES_AND_ITS_NAME() -> None:
    """OD-9b (c), the rule `infer_postgres` applies to what it samples (Auto Ontology's, with the name read at its
    head word): held values confirm alone unless they are ambiguous (all under three characters, or a label column),
    then only where the column names the table; of several, the named one; still several, none."""
    from rag_wright.ontology.schema_import import _pick

    long_ids = [100, 205, 310]
    assert _pick("owner_id", long_ids, {("staff", "staff_id"): 3}) == ("staff", "staff_id")
    assert _pick("owner_id", long_ids, {("staff", "staff_id"): 2}) is None, "2 of 3 is under 0.9"
    assert _pick("owner_id", [1, 2, 3], {("staff", "staff_id"): 3}) is None, "small integers are in any key"
    assert _pick("language_id", [1, 2, 3], {("language", "language_id"): 3}) == ("language", "language_id")
    assert _pick("rental_duration", [3, 5, 7], {("rental", "rental_id"): 3}) is None, "about a duration, not a rental"
    assert _pick("manager_staff_id", long_ids, {("staff", "staff_id"): 3, ("customer", "customer_id"): 3}) \
        == ("staff", "staff_id")
    assert _pick("owner_id", long_ids, {("staff", "staff_id"): 3, ("customer", "customer_id"): 3}) is None
    assert _pick("actor_id", long_ids, {("actor", "actor_id"): 3, ("film_actor", "film_actor_id"): 3}) \
        == ("actor", "actor_id")
    assert _pick("city_name", ["Abu Dhabi", "Adana", "Aden"], {("city", "city"): 3}) is None, \
        "a label's text matches other labels, not the key it describes"
    assert _pick("country_code", ["ARE", "ARG", "AUS"], {("country", "code"): 3}) == ("country", "code")
    assert _pick("film_id", long_ids, {("film", "film_id"): 3}, key=True) == ("film", "film_id"), \
        "a table's own key can reference another's (a one-to-one extension)"
    assert _pick("embedding_id", long_ids, {("film", "film_id"): 3}, key=True) is None, \
        "a key's values are in any key: only its name can say which"
