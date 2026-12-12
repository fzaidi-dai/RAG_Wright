"""OD-9b live: a PostgreSQL database read through its catalog and, where nothing is declared, its data. Needs pagila
(https://github.com/devrimgunduz/pagila) and Chinook (https://github.com/lerocha/chinook-database) loaded in their own
container, never another service's database:

    docker run -d --name od9b-postgres -e POSTGRES_PASSWORD=od9b -e POSTGRES_DB=pagila \
        -p 127.0.0.1:5434:5432 pgvector/pgvector:pg18      # pagila now needs pgvector and uuidv7 (18)
    psql -d pagila -f pagila-schema.sql; psql -d pagila -f pagila-data.sql
    psql -d postgres -f Chinook_PostgreSql.sql            # creates the database `chinook`

(`OD9B_POSTGRES` overrides the server, without the database.) The declared terms must be pagila's gold
(`pagila_terms.csv`, types exact). For what only the data shows, a copy of each database (`<name>_bare`) has every
foreign key dropped; pagila's also has its rating enum made plain text, its views dropped and a small table added
(8 rows, 3 colours). The keys recovered are scored against those dropped (precision, and recall of the keys whose
column holds any value); the rating must come back as a value set with its five values, and no column of the small
table may be one. Chinook was not looked at while the rules were written: it is the held-out check. Inference asks
the decision model (Jev) only where a column's name does not settle its key: a few calls a database. Writes
`eval_outputs/od9b/`."""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path

import pytest

pytestmark = [pytest.mark.store, pytest.mark.model]

psycopg = pytest.importorskip("psycopg")

SERVER = os.getenv("OD9B_POSTGRES", "postgresql://postgres:od9b@127.0.0.1:5434")
GOLD = Path(__file__).parent / "gold" / "schema"
OUT = Path(__file__).resolve().parents[2] / "eval_outputs" / "od9b"
# A key pagila does not declare though its data and its `staff_list` view use it: a true find, counted as correct.
UNDECLARED = {("store", "manager_staff_id", "staff")}

_FOREIGN_KEYS = """
SELECT DISTINCT r.relname, a.attname, f.relname
FROM pg_constraint k
JOIN pg_class r ON r.oid = COALESCE(pg_partition_root(k.conrelid), k.conrelid)
JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = k.conkey[1]
JOIN pg_class f ON f.oid = k.confrelid
WHERE k.contype = 'f' AND cardinality(k.conkey) = 1"""

_PAGILA_CHANGES = [
    "ALTER TABLE film ALTER COLUMN rating DROP DEFAULT", "ALTER TABLE film ALTER COLUMN rating TYPE text",
    "DROP TYPE mpaa_rating",
    "CREATE TABLE paint (paint_id integer PRIMARY KEY, colour text, finish text)",
    "INSERT INTO paint VALUES (1, 'red', 'matt'), (2, 'red', 'gloss'), (3, 'blue', 'matt'), (4, 'blue', 'gloss'),"
    " (5, 'green', 'matt'), (6, 'green', 'gloss'), (7, 'red', 'matt'), (8, 'blue', 'matt')"]


def log(message: str) -> None:
    print(f"[od9b] {message}", flush=True)


@pytest.fixture(scope="module", autouse=True)
def _jev() -> None:
    from dotenv import load_dotenv

    from rag_wright.api import engine_capabilities, register_capability

    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    register_capability(next(c for c in engine_capabilities() if c.slug == "jev_decision"))


def bare(name: str) -> set[tuple[str, str, str]]:
    """Recreate `<name>_bare` from `<name>` with every foreign key dropped (and pagila's changes); return the
    single-column keys dropped."""
    with psycopg.connect(f"{SERVER}/postgres", autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {name}_bare WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {name}_bare TEMPLATE {name}")
    with psycopg.connect(f"{SERVER}/{name}_bare", autocommit=True) as conn:
        keys = {tuple(r) for r in conn.execute(_FOREIGN_KEYS)}
        for table, constraint in conn.execute("SELECT conrelid::regclass::text, conname FROM pg_constraint "
                                              "WHERE contype = 'f' AND conparentid = 0").fetchall():
            conn.execute(f'ALTER TABLE {table} DROP CONSTRAINT "{constraint}"')
        if name == "pagila":
            for view, kind in conn.execute("SELECT oid::regclass::text, relkind FROM pg_class "
                                           "WHERE relkind IN ('v', 'm') AND relnamespace = 'public'::regnamespace"):
                conn.execute(f"DROP {'MATERIALIZED VIEW' if kind == 'm' else 'VIEW'} IF EXISTS {view} CASCADE")
            for statement in _PAGILA_CHANGES:
                conn.execute(statement)
        assert not conn.execute("SELECT 1 FROM pg_constraint WHERE contype = 'f'").fetchone()
    log(f"{name}_bare: {len(keys)} single-column foreign keys dropped")
    return keys


async def recover(name: str) -> tuple[dict, list[str]]:
    """Infer on `<name>_bare`; score the keys against those dropped and collect the value sets."""
    import sqlglot
    from sqlglot import exp

    from rag_wright.api import infer_postgres, measure_usage
    from rag_wright.ontology.schema_import import _check_values

    dropped = bare(name)
    with measure_usage() as spent:
        statements = await infer_postgres(f"{SERVER}/{name}_bare")
    found, value_sets = set(), {}
    for s in statements:
        alter = sqlglot.parse_one(s, read="postgres")
        (named,) = alter.args["actions"][0].expressions
        (constraint,) = named.expressions
        if isinstance(constraint, exp.ForeignKey):
            found.add((alter.this.name, constraint.expressions[0].name, constraint.args["reference"].this.this.name))
        else:
            column, values = _check_values(constraint)
            value_sets[f"{alter.this.name}.{column}"] = values
    with psycopg.connect(f"{SERVER}/{name}_bare") as conn:  # a column NULL in every row leaves nothing to show
        observable = {k for k in dropped if conn.execute(
            f'SELECT EXISTS (SELECT 1 FROM "{k[0]}" WHERE "{k[1]}" IS NOT NULL)').fetchone()[0]}
    truth = dropped | UNDECLARED
    report = {"dropped": len(dropped), "observable": len(observable), "found": len(found),
              "precision": len(found & truth) / len(found) if found else 0.0,
              "recall": len(found & dropped) / len(dropped),
              "observable_recall": len(found & observable) / len(observable),
              "missed": sorted(observable - found), "wrong": sorted(found - truth), "value_sets": value_sets,
              "decision_calls": sum(u.calls for u in spent.by_model.values()),
              "chosen_by_model": [s.splitlines()[0] for s in statements if "decision model" in s],
              "statements": statements}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.json").write_text(json.dumps(report, indent=1, default=list))
    log(f"{name}: {len(found)} keys inferred of {len(dropped)} dropped ({len(observable)} with values); precision "
        f"{report['precision']:.3f}, recall {report['recall']:.3f} ({report['observable_recall']:.3f} of those with "
        f"values); missed {report['missed']}; wrong {report['wrong']}; value sets {value_sets}; "
        f"{report['decision_calls']} decision-model calls; chosen by the model: {report['chosen_by_model']}")
    return report, statements


def test_THE_DECLARED_SCHEMA_IS_READ_FROM_THE_CATALOG_WITH_ITS_TYPES() -> None:
    from rag_wright.api import postgres_ddl
    from rag_wright.ontology.schema_import import import_ddl

    def row(kind, label, parent, domain, range_) -> tuple:
        return kind, label, parent, frozenset(domain), frozenset(range_)

    want = {row(r["kind"], r["label"], r["parent"], filter(None, r["domain"].split(";")),
                filter(None, r["range"].split(";"))) for r in csv.DictReader((GOLD / "pagila_terms.csv").open())}
    got = {row(t.kind, t.label, next(iter(t.parent), ""), t.domain, t.range)
           for t in import_ddl(postgres_ddl(f"{SERVER}/pagila"), dialect="postgres")}
    log(f"declared: {len(got)} terms, {len(got & want)} as the gold")
    assert got == want


async def test_ON_THE_DECLARED_DATABASE_ONLY_THE_UNDECLARED_KEY_IS_INFERRED() -> None:
    from rag_wright.api import infer_postgres

    inferred = [s.splitlines()[-1] for s in await infer_postgres(f"{SERVER}/pagila")]
    log(f"inferred on pagila: {inferred}")
    assert inferred == ['ALTER TABLE "store" ADD CONSTRAINT "store_manager_staff_id_inferred_fkey" FOREIGN KEY '
                        '("manager_staff_id") REFERENCES "staff" ("staff_id");']


async def test_PAGILAS_DATA_RECOVERS_ITS_DROPPED_KEYS_AND_ITS_CLOSED_LIST() -> None:
    from rag_wright.api import postgres_ddl
    from rag_wright.ontology.schema_import import import_ddl

    report, statements = await recover("pagila")
    terms = {t.label: t for t in import_ddl(postgres_ddl(f"{SERVER}/pagila_bare") + "\n" + "\n".join(statements),
                                            dialect="postgres")}
    assert "inferred from the data" in terms["has rating"].members[0].evidence.quote, \
        "an inferred term cites the statement and its evidence"
    assert report["value_sets"].get("film.rating") == ["G", "NC-17", "PG", "PG-13", "R"]
    assert not any(k.startswith("paint.") for k in report["value_sets"]), "a small table's columns are no value sets"
    assert report["precision"] == 1.0 and report["observable_recall"] == 1.0


async def test_CHINOOK_HELD_OUT_RECOVERS_ITS_KEYS_WITHOUT_A_WRONG_ONE() -> None:
    report, _ = await recover("chinook")
    assert report["precision"] == 1.0 and report["observable_recall"] == 1.0
