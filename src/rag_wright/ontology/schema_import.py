"""OD-9 (FR-C.8, ADR-0163 decision 4): the deterministic schema importer, the derivation path without a model.

SQL DDL (parsed by sqlglot, any dialect it reads) becomes the `ConsolidatedTerm`s that Link reads, so an imported
schema is linked against a seed like terms read from text:

- a table is a class, its `COMMENT ON TABLE` the definition;
- a column is an attribute, "has <column>" (a datatype property), with the table as its domain and its declared
  type's XSD datatype as its range (OD-9b; a type with no XSD counterpart, JSON say, leaves the range open);
- a foreign key is a relation, "has <column without _id>" (an object property), ranging over the table it references;
- a table whose columns are exactly two foreign keys (a join table) is one relation from the first's table to the
  second's, named after the second;
- a closed list, `CHECK (col IN (...))` or a column of an `ENUM` type, is a value set (a value named "<table> <col>",
  or after the type) with a value per member, and the column a relation ranging over the set;
- a single-column primary key is a surrogate key, not a term.

Properties of the same name merge (their domains and ranges are votes); values do not (the "active" of one list is not
the "active" of another). Every term cites the statement it came from: `unit_id` is the table's (or type's) name and
the quote that statement's SQL.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import TYPE_CHECKING, Optional

import sqlglot
from rdflib.namespace import XSD
from sqlglot import exp
from sqlglot.errors import ErrorLevel

from rag_wright.contracts.ontology_derivation import CandidateTerm, ConsolidatedTerm, Evidence, TermKind

if TYPE_CHECKING:
    from rag_wright.ontology.derivation import Decide

logger = logging.getLogger(__name__)


def _words(name: str) -> str:
    """An identifier as lower-case words: `tender_period_end_date` and `tenderPeriodEndDate` both read
    `tender period end date`."""
    return " ".join(re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name).replace("_", " ").lower().split())


def _title(name: str) -> str:
    words = _words(name)
    return words[:1].upper() + words[1:]


def _member(value: str) -> str:
    """A list member as a label: as written, first letter capitalised, so a code keeps its case (`PG`, `NC-17`)."""
    words = " ".join(value.replace("_", " ").split())
    return words[:1].upper() + words[1:]


_XSD = str(XSD)
_T = exp.DataType.Type
_XSD_OF = {_XSD + x: types for x, types in {
    "short": (_T.SMALLINT, _T.TINYINT, _T.SMALLSERIAL), "int": (_T.INT, _T.SERIAL),
    "long": (_T.BIGINT, _T.BIGSERIAL), "decimal": (_T.DECIMAL, _T.MONEY, _T.SMALLMONEY), "float": (_T.FLOAT,),
    "double": (_T.DOUBLE,), "boolean": (_T.BOOLEAN,), "date": (_T.DATE,),
    "dateTime": (_T.TIMESTAMP, _T.TIMESTAMPTZ, _T.TIMESTAMPLTZ, _T.DATETIME), "time": (_T.TIME, _T.TIMETZ),
    "base64Binary": (_T.BINARY, _T.VARBINARY),
    "string": (_T.TEXT, _T.VARCHAR, _T.CHAR, _T.NCHAR, _T.NVARCHAR, _T.UUID)}.items()}
_XSD_TYPE = {t: iri for iri, types in _XSD_OF.items() for t in types}


def _ref_table(ref: exp.Reference) -> str:
    return ref.this.this.name if isinstance(ref.this, exp.Schema) else ref.this.name


def _literal(v: exp.Expression) -> Optional[str]:
    """A string literal, as written or cast (`'a'::text`, as Postgres prints it)."""
    v = v.this if isinstance(v, exp.Cast) else v
    return v.this if isinstance(v, exp.Literal) and v.is_string else None


def _check_values(check: exp.Expression) -> Optional[tuple[str, list[str]]]:
    """The column and members of a closed list, `CHECK (col IN ('a', 'b'))` or as Postgres prints it,
    `CHECK ((col = ANY (ARRAY['a'::text, 'b'::text])))`; None for any other check."""
    expr = check.this
    while isinstance(expr, exp.Paren):
        expr = expr.this
    if isinstance(expr, exp.In):
        col, items = expr.this, expr.expressions
    elif isinstance(expr, exp.EQ) and isinstance(expr.expression, exp.Any):
        col, array = expr.this, expr.expression.this
        array = array.this if isinstance(array, exp.Paren) else array
        items = array.expressions if isinstance(array, exp.Array) else []
    else:
        return None
    values = [_literal(v) for v in items]
    if isinstance(col, exp.Column) and values and None not in values:
        return col.name, values
    return None


_DOMAIN = re.compile(r"^CREATE\s+DOMAIN\s+(?:\S+\.)?(\S+)\s+AS\s+(.+?)"
                     r"(?:\s+(?:CONSTRAINT|NOT|NULL|DEFAULT|CHECK|COLLATE)\b|;|$)", re.IGNORECASE | re.DOTALL)
_PARTITION = re.compile(r"^ALTER\s+TABLE\s+(?:ONLY\s+)?(?:\S+\.)?(\w+)\s+ATTACH\s+PARTITION\s+(?:\S+\.)?(\w+)",
                        re.IGNORECASE)


def _parse(ddl: str, dialect: Optional[str]) -> list[exp.Expression]:
    """The statements of a script as a dump writes it: psql meta-commands (`\\restrict`, `\\connect`) dropped, and a
    statement sqlglot cannot read (a function body, an `ALTER INDEX ... ATTACH PARTITION`) kept as a raw command,
    unparsed, instead of failing the script."""
    ddl = re.sub(r"(?m)^\\.*$", "", ddl)
    log = logging.getLogger("sqlglot")
    level = log.level
    log.setLevel(logging.ERROR)  # each unsupported statement is otherwise a warning; they are expected in a dump
    try:
        return [s for s in sqlglot.parse(ddl, read=dialect, error_level=ErrorLevel.IGNORE) if s is not None]
    finally:
        log.setLevel(level)


def import_ddl(ddl: str, *, dialect: Optional[str] = None) -> list[ConsolidatedTerm]:
    """The terms a DDL script declares (OD-9), in the order it declares them; no model. A `pg_dump --schema-only`
    script reads as written (OD-9b): keys added by `ALTER TABLE`, partitions (not classes of their own), domains
    (typed as their base type)."""
    statements = _parse(ddl, dialect)
    comments = {s.this.name: s.expression.this for s in statements
                if isinstance(s, exp.Comment) and str(s.args.get("kind")).upper() == "TABLE"}
    enums = {s.this.name: ([v.this for v in s.expression.expressions], s.sql(dialect=dialect))
             for s in statements if isinstance(s, exp.Create) and str(s.args.get("kind")).upper() == "TYPE"
             and isinstance(s.expression, exp.DataType) and s.expression.this == exp.DataType.Type.ENUM}
    commands = [f"{s.this} {s.expression}" for s in statements if isinstance(s, exp.Command)]
    domains = {m.group(1): exp.DataType.build(m.group(2).strip(), dialect=dialect)
               for m in (_DOMAIN.match(c.strip()) for c in commands) if m}
    partitions = {m.group(2): m.group(1) for m in (_PARTITION.match(c.strip()) for c in commands) if m}
    # table -> each constraint an `ALTER TABLE ... ADD CONSTRAINT` adds, with that statement (what a term from it cites)
    added: dict[str, list[tuple[exp.Expression, Optional[str]]]] = {}
    for s in statements:
        if isinstance(s, exp.Alter) and str(s.args.get("kind")).upper() == "TABLE":
            added.setdefault(s.this.name, []).extend(
                (e, s.sql(dialect=dialect)) for a in s.args.get("actions") or [] if isinstance(a, exp.AddConstraint)
                for e in a.expressions)
    for child, parent in partitions.items():  # a key declared on each partition is the parent's
        added.setdefault(parent, []).extend(added.pop(child, []))
    terms: dict[tuple, ConsolidatedTerm] = {}

    def add(kind: TermKind, label: str, unit: str, quote: str, *, parent: str = "", domain: str = "",
            range_: str = "", definition: str = "") -> None:
        key = (kind, label, parent) if kind in ("class", "value") else (kind, label)
        t = terms.get(key)
        if t is None:
            t = terms[key] = ConsolidatedTerm(id=f"s{len(terms)}", kind=kind, label=label, definition=definition,
                                              support_documents=1)
        t.members.append(CandidateTerm(unit_index=0, kind=kind, label=label, definition=definition, quote=quote,
                                       parent=parent or None, domain=domain or None, range=range_ or None,
                                       evidence=Evidence(unit_id=unit, quote=quote)))
        t.support_units = len(t.members)
        for votes, v in ((t.parent, parent), (t.domain, domain), (t.range, range_)):
            if v:
                votes[v] = votes.get(v, 0) + 1

    def value_set(label: str, members: list[str], unit: str, quote: str) -> None:
        add("value", label, unit, quote)
        for m in members:
            add("value", _member(m), unit, quote, parent=label)

    for s in statements:
        if not (isinstance(s, exp.Create) and str(s.args.get("kind")).upper() == "TABLE"
                and isinstance(s.this, exp.Schema)):
            continue
        table = s.this.this.name
        if table in partitions:  # a partition holds some of its parent's rows: the parent is the class
            continue
        cols = [c for c in s.this.expressions if isinstance(c, exp.ColumnDef)]
        # column -> (what it references or its closed list, the statement declaring it where not the column's own)
        refs: dict[str, tuple[str, Optional[str]]] = {
            c.name: (_ref_table(k.kind), None) for c in cols for k in c.constraints
            if isinstance(k.kind, exp.Reference)}
        table_level = [(c, None) for c in s.this.expressions if not isinstance(c, exp.ColumnDef)]
        constraints = [(e, q) for c, q in table_level + added.get(table, [])
                       for e in (c.expressions if isinstance(c, exp.Constraint) else [c])]
        for fk, q in ((e, q) for e, q in constraints if isinstance(e, exp.ForeignKey)):
            refs.update({col.name: (_ref_table(fk.args["reference"]), q) for col in fk.expressions})
        pk = [c.name for c in cols if any(isinstance(k.kind, exp.PrimaryKeyColumnConstraint) for k in c.constraints)]
        pk += [i.name for e, _ in constraints if isinstance(e, exp.PrimaryKey) for i in e.expressions]
        closed = {v[0]: (v[1], q) for e, q in constraints if isinstance(e, exp.CheckColumnConstraint)
                  for v in [_check_values(e)] if v}
        if len(cols) == 2 and set(refs) == {c.name for c in cols}:  # a join table: one relation
            a, b = (refs[c.name][0] for c in cols)
            add("object_property", f"has {_words(re.sub(r'_id$', '', cols[1].name))}", table, s.sql(dialect=dialect),
                domain=_title(a), range_=_title(b))
            continue
        cls = _title(table)
        add("class", cls, table, s.sql(dialect=dialect), definition=comments.get(table, ""))
        for c in cols:
            if len(pk) == 1 and c.name == pk[0]:
                continue
            quote = c.sql(dialect=dialect)
            checks = [v[1] for k in c.constraints if isinstance(k.kind, exp.CheckColumnConstraint)
                      for v in [_check_values(k.kind)] if v]
            if not checks and c.name in closed:
                checks, quote = [closed[c.name][0]], closed[c.name][1] or quote
            kind_name = c.args["kind"].args["kind"].name if c.args.get("kind") is not None \
                and c.args["kind"].args.get("kind") is not None else ""
            if c.name in refs:
                target, declared_in = refs[c.name]
                add("object_property", f"has {_words(re.sub(r'_id$', '', c.name))}", table, declared_in or quote,
                    domain=cls, range_=_title(target))
            elif checks:
                values = f"{cls} {_words(c.name)}"
                value_set(values, checks[0], table, quote)
                add("object_property", f"has {_words(c.name)}", table, quote, domain=cls, range_=values)
            elif kind_name in enums:
                values = _title(kind_name)
                if ("value", values, "") not in terms:
                    value_set(values, enums[kind_name][0], kind_name, enums[kind_name][1])
                add("object_property", f"has {_words(c.name)}", table, quote, domain=cls, range_=values)
            else:
                declared = domains.get(kind_name, c.args.get("kind"))
                add("datatype_property", f"has {_words(c.name)}", table, quote, domain=cls,
                    range_=_XSD_TYPE.get(declared.this, "") if isinstance(declared, exp.DataType) else "")
    return list(terms.values())


_ENUMS = """
SELECT format('CREATE TYPE %%I AS ENUM (%%s);', t.typname, string_agg(quote_literal(e.enumlabel), ', '
       ORDER BY e.enumsortorder))
FROM pg_type t JOIN pg_enum e ON e.enumtypid = t.oid JOIN pg_namespace n ON n.oid = t.typnamespace
WHERE n.nspname = %(schema)s GROUP BY t.typname ORDER BY t.typname"""

# A table (not a partition: its keys are its root's) with its columns, a domain column typed as its base type, an
# enum column by its bare name, and every key and check declared on it or on its partitions; then its comment.
# (`%%` is a literal `%` to psycopg, for `format`.)
_TABLES = """
WITH tables AS (
    SELECT c.oid, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = %(schema)s AND c.relkind IN ('r', 'p') AND NOT c.relispartition),
cols AS (
    SELECT a.attrelid, string_agg(format('%%I %%s%%s', a.attname,
           CASE WHEN t.typtype = 'e' THEN quote_ident(t.typname)
                WHEN t.typtype = 'd' THEN format_type(t.typbasetype, t.typtypmod)
                ELSE format_type(a.atttypid, a.atttypmod) END,
           CASE WHEN a.attnotnull THEN ' NOT NULL' ELSE '' END), ', ' ORDER BY a.attnum) AS body
    FROM pg_attribute a JOIN pg_type t ON t.oid = a.atttypid
    WHERE a.attrelid IN (SELECT oid FROM tables) AND a.attnum > 0 AND NOT a.attisdropped GROUP BY a.attrelid),
keys AS (
    SELECT DISTINCT COALESCE(pg_partition_root(k.conrelid), k.conrelid) AS rel, k.contype,
           pg_get_constraintdef(k.oid) AS def
    FROM pg_constraint k WHERE k.contype IN ('p', 'f', 'c')),
constraints AS (
    SELECT rel, string_agg(def, ', ' ORDER BY contype DESC, def) AS body FROM keys GROUP BY rel)
SELECT format('CREATE TABLE %%I (%%s%%s);', t.relname, cols.body, COALESCE(', ' || constraints.body, '')),
       CASE WHEN obj_description(t.oid, 'pg_class') IS NOT NULL THEN format('COMMENT ON TABLE %%I IS %%L;', t.relname,
            obj_description(t.oid, 'pg_class')) END
FROM tables t JOIN cols ON cols.attrelid = t.oid LEFT JOIN constraints ON constraints.rel = t.oid
ORDER BY t.relname"""


# Each column of each table, its type family where a key can be of it, and what is declared on it (its root's keys for
# a partitioned table, matched by name).
_COLUMNS = """
WITH tables AS (
    SELECT c.oid, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = %(schema)s AND c.relkind IN ('r', 'p') AND NOT c.relispartition),
keys AS (
    SELECT COALESCE(pg_partition_root(k.conrelid), k.conrelid) AS rel, k.contype,
           ARRAY(SELECT a.attname FROM pg_attribute a
                 WHERE a.attrelid = k.conrelid AND a.attnum = ANY(k.conkey)) AS cols
    FROM pg_constraint k WHERE k.contype IN ('p', 'u', 'f', 'c'))
SELECT t.relname, a.attname,
       CASE WHEN b.typname IN ('int2', 'int4', 'int8') THEN 'int' WHEN b.typname IN ('text', 'varchar', 'bpchar')
            THEN 'text' WHEN b.typname = 'uuid' THEN 'uuid' END,
       EXISTS (SELECT 1 FROM keys k WHERE k.rel = t.oid AND k.contype = 'p' AND k.cols = ARRAY[a.attname]),
       EXISTS (SELECT 1 FROM keys k WHERE k.rel = t.oid AND k.contype = 'u' AND k.cols = ARRAY[a.attname]),
       EXISTS (SELECT 1 FROM keys k WHERE k.rel = t.oid AND k.contype IN ('f', 'c') AND a.attname = ANY(k.cols))
FROM tables t JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum > 0 AND NOT a.attisdropped
JOIN pg_type ty ON ty.oid = a.atttypid
JOIN pg_type b ON b.oid = CASE WHEN ty.typtype = 'd' THEN ty.typbasetype ELSE ty.oid END
ORDER BY t.relname, a.attnum"""

MIN_CONTAINMENT = 0.9  # Auto Ontology's: a reference's values are (nearly) all its target's
VALUE_SET_MAX = 25  # at most this many distinct values for a value set (Auto Ontology's low-cardinality bound)
VALUE_SET_SHARE = 0.1  # and at most this share of the sampled rows: a small table's every column is otherwise one
_REFERENCE_WORDS = frozenset({"id", "key", "ref", "code", "fk", "no"})
_LABEL_WORDS = frozenset({"name", "title", "label", "description", "desc", "comment", "note", "notes"})


def _stem(word: str) -> str:
    return word[:-1] if word.endswith("s") and len(word) > 3 else word


def _head(column: str) -> str:
    """The word a column name is about: its last, after a reference suffix (`manager_staff_id` -> `staff`)."""
    words = _words(column).split()
    return _stem(words[-2] if len(words) > 1 and words[-1] in _REFERENCE_WORDS else words[-1])


def _names(column: str, table: str) -> bool:
    """Name evidence: the column's head word names the table (`manager_staff_id` names `staff`; `rental_duration`,
    about a duration, does not name `rental`)."""
    return _head(column) in {_stem(w) for w in _words(table).split()}


def _wholly(column: str, table: str) -> bool:
    """Every word of the table is in the column's name (`actor_id` names `actor` wholly, `film_actor` only in part)."""
    return {_stem(w) for w in _words(table).split()} <= {_stem(w) for w in _words(column).split()}


def _ambiguous(column: str, values: list) -> bool:
    """Whether containment alone is a coincidence (Auto Ontology's rule): values all under three characters (small
    integers, flags) are contained in any surrogate key, and a label column's text in other label columns."""
    return bool(set(_words(column).split()) & _LABEL_WORDS) or all(len(str(v)) < 3 for v in values)


def _pick(column: str, values: list, found: dict[tuple[str, str], int], *,
          key: bool = False) -> Optional[tuple[str, str]]:
    """The target column this column references, given how many of its sampled distinct `values` each candidate
    target (table, column) holds: one holding at least `MIN_CONTAINMENT` of them, named by the column where the values
    alone are ambiguous; where several qualify, the ones the column names (wholly, where it names several); none where
    that still leaves several. A table's own `key` (a one-to-one extension's) references another only where it names
    it: its values, numbered from one like every key's, say nothing alone."""
    held = [t for t, hits in found.items() if values and hits / len(values) >= MIN_CONTAINMENT]
    named = [t for t in held if _names(column, t[0])]
    named = [t for t in named if _wholly(column, t[0])] or named
    keep = named or ([] if key or _ambiguous(column, values) else held)
    return keep[0] if len(keep) == 1 else None


_TABLE_PICK = ("Which table's rows do the values of the `column` identify? Every listed table has a key that holds all "
               "of its sampled values, so decide from what the column and each table are, not from the values.")
_NOT_A_REFERENCE = ("None: the column records a measurement, a count, an amount, a flag, a year or a code of its own, "
                    "not which row of a listed table it is about.")
PICK_AT = 0.7  # the decision model's choice must be at least this sure (a wrong key misleads; a missed one is reviewed)


def _sample(conninfo: str, schema: str, sample: int, timeout_ms: int) -> tuple[list[dict], dict[str, list[str]]]:
    """Each column's sampled distinct values and the keys holding at least `MIN_CONTAINMENT` of them with a join that
    returns a row, each with the row the column's first value names there (what the decision model is shown, as a
    person would look it up), read-only; and each table's columns."""
    import psycopg
    from psycopg import sql

    with psycopg.connect(conninfo) as conn:
        conn.read_only = True
        conn.execute(sql.SQL("SET statement_timeout = {}").format(sql.Literal(timeout_ms)))
        cols = list(conn.execute(_COLUMNS, {"schema": schema}))
        has_pk = {t for t, _, _, pk, _, _ in cols if pk}
        targets = [(t, c, fam) for t, c, fam, pk, uq, _ in cols if fam and (pk or (uq and t not in has_pk))]
        columns_of: dict[str, list[str]] = {}
        for t, c, *_ in cols:
            columns_of.setdefault(t, []).append(c)

        def q(table: str) -> sql.Identifier:
            return sql.Identifier(schema, table)

        out = []
        for table, column, fam, pk, _, declared in cols:
            if not fam or declared or _wholly(column, table):
                continue  # a column named after its own table (`film.film_id`) is that table's own key
            rows = conn.execute(sql.SQL("SELECT {c} FROM {t} WHERE {c} IS NOT NULL LIMIT {n}").format(
                c=sql.Identifier(column), t=q(table), n=sql.Literal(sample))).fetchall()
            values = sorted({r[0] for r in rows}, key=str)
            held: dict[tuple[str, str], tuple[int, str, str]] = {}  # target -> (values held, the join, the row named)
            for t, k, tfam in targets if values else []:
                if tfam != fam or (t, k) == (table, column):
                    continue
                hits = conn.execute(sql.SQL("SELECT count(*) FROM {t} WHERE {k} = ANY({v})").format(
                    t=q(t), k=sql.Identifier(k), v=sql.Literal(values))).fetchone()[0]
                if hits / len(values) < MIN_CONTAINMENT:
                    continue
                join = sql.SQL("SELECT 1 FROM {a} AS a JOIN {b} AS b ON b.{k} = a.{c} LIMIT 1").format(
                    a=q(table), b=q(t), k=sql.Identifier(k), c=sql.Identifier(column))
                if conn.execute(join).fetchone():
                    named = conn.execute(sql.SQL("SELECT * FROM {t} WHERE {k} = {v} LIMIT 1").format(
                        t=q(t), k=sql.Identifier(k), v=sql.Literal(values[0])))
                    cells = zip((d.name for d in named.description), named.fetchone() or ())
                    held[(t, k)] = (hits, join.as_string(conn), ", ".join(f"{n}={str(v)[:30]}" for n, v in
                                                                         list(cells)[:8]))
            out.append({"table": table, "column": column, "family": fam, "key": pk, "values": values,
                        "rows": len(rows), "held": held})
    return out, columns_of


async def infer_postgres(conninfo: str, *, schema: str = "public", sample: int = 1000, timeout_ms: int = 30_000,
                         decide: Optional[Decide] = None, concurrency: int = 8) -> list[str]:
    """What only the data shows (OD-9b), as `ALTER TABLE` statements for review, each with its evidence as a comment.

    An undeclared reference: a column whose sampled distinct values a table's key holds (at least
    `MIN_CONTAINMENT`), confirmed by a join returning a row. Where its name settles which key (`_pick`), no model;
    where several keys hold its values and its name names none of them (a role, `support_rep_id`, `reports_to`), the
    decision model (`decide`, default Jev) chooses among those tables or none, kept at `PICK_AT` or above. An
    undeclared closed list: a text column with at most `VALUE_SET_MAX` distinct values over at least ten times as many
    sampled rows. Reads at most `sample` rows of a column, in a read-only session with a statement timeout; writes
    nothing. A failed decision leaves its column unresolved (logged)."""
    from psycopg import sql

    from rag_wright.ontology.derivation import jev_decide

    columns, columns_of = await asyncio.to_thread(_sample, conninfo, schema, sample, timeout_ms)
    decide = decide or jev_decide()
    sem = asyncio.Semaphore(concurrency)

    async def resolve(c: dict) -> Optional[tuple[tuple[str, str], str]]:
        held, column = c["held"], c["column"]
        found = {t: hits for t, (hits, _, _) in held.items()}
        named = any(_names(column, t) for t, _ in held if t != c["table"]) or _words(column).split()[-1] in \
            _REFERENCE_WORDS
        target = _pick(column, c["values"], found, key=c["key"]) if named else None
        if target:
            return target, "its name and values settle it"
        if not held or c["key"]:  # a table's own key (`id`) references another only where its name names it
            return None
        options = {f"t{i}": f"Table `{t}`: the row the column's first value names there reads {held[(t, k)][2]}"
                   for i, (t, k) in enumerate(sorted(held))}
        state = {"column": {"table": c["table"], "name": column, "sample_values": [str(v) for v in c["values"][:10]],
                            "other_columns_of_its_table": [x for x in columns_of[c["table"]] if x != column][:12]}}
        question = {"table": {"type": "choice", "instructions": _TABLE_PICK,
                              "criteria": {**options, "none": _NOT_A_REFERENCE}}}
        async with sem:
            try:
                answer = (await decide(state, question))["table"]
            except Exception:  # unresolved, never a verdict
                logger.warning("the table pick failed for %s.%s", c["table"], column, exc_info=True)
                return None
        chosen, p = answer.get("choice"), (answer.get("probabilities") or {}).get(answer.get("choice"), 0.0)
        if chosen not in options or p < PICK_AT:
            return None
        return sorted(held)[int(chosen[1:])], f"{len(held)} keys hold them all; the decision model chose this at {p:.2f}"

    picks = await asyncio.gather(*(resolve(c) for c in columns))
    out: list[str] = []
    for c, pick in zip(columns, picks):
        table, column, values = c["table"], c["column"], c["values"]
        if pick:
            (t, k), how = pick
            hits, join, _ = c["held"][(t, k)]
            out.append(sql.SQL("-- inferred from the data (OD-9b): {h} of {d} sampled distinct values of {tc} are "
                               "{kc} values ({how}), and {j} returns a row\nALTER TABLE {a} ADD CONSTRAINT {name} "
                               "FOREIGN KEY ({c}) REFERENCES {b} ({k});").format(
                name=sql.Identifier(f"{table}_{column}_inferred_fkey"), h=sql.SQL(str(hits)),
                d=sql.SQL(str(len(values))), tc=sql.SQL(f"{table}.{column}"), kc=sql.SQL(f"{t}.{k}"),
                how=sql.SQL(how), j=sql.SQL(join), a=sql.Identifier(table), c=sql.Identifier(column),
                b=sql.Identifier(t), k=sql.Identifier(k)).as_string())
        elif not c["key"] and c["family"] == "text" and 2 <= len(values) <= VALUE_SET_MAX \
                and len(values) <= VALUE_SET_SHARE * c["rows"]:
            out.append(sql.SQL("-- inferred from the data (OD-9b): {d} distinct values over {n} sampled rows of "
                               "{tc}\nALTER TABLE {a} ADD CONSTRAINT {name} CHECK ({c} IN ({v}));").format(
                name=sql.Identifier(f"{table}_{column}_inferred_check"), d=sql.SQL(str(len(values))),
                n=sql.SQL(str(c["rows"])), tc=sql.SQL(f"{table}.{column}"), a=sql.Identifier(table),
                c=sql.Identifier(column), v=sql.SQL(", ").join(sql.Literal(v) for v in values)).as_string())
    return out


def postgres_ddl(conninfo: str, *, schema: str = "public") -> str:
    """The DDL a live PostgreSQL database declares in `schema` (OD-9b), read from its catalog: its enum types, then
    each table with its columns (typed), keys and checks, and comment; a database and its `pg_dump --schema-only`
    import as the same terms. Pass it (with `infer_postgres`'s statements, once reviewed) as a derivation request's
    `ddl`, `dialect="postgres"`: the connection stays with the caller. Needs the `postgres` extra (psycopg 3)."""
    import psycopg

    with psycopg.connect(conninfo) as conn:
        conn.read_only = True
        enums = [row[0] for row in conn.execute(_ENUMS, {"schema": schema})]
        tables = [s for row in conn.execute(_TABLES, {"schema": schema}) for s in row if s]
    return "\n".join(enums + tables)


__all__ = ["import_ddl", "infer_postgres", "postgres_ddl"]
