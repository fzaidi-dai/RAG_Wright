"""OD-9 (FR-C.8, ADR-0163 decision 4): the deterministic schema importer, the derivation path without a model.

SQL DDL (parsed by sqlglot, any dialect it reads) becomes the `ConsolidatedTerm`s that Link reads, so an imported
schema is linked against a seed like terms read from text:

- a table is a class, its `COMMENT ON TABLE` the definition;
- a column is an attribute, "has <column>" (a datatype property), with the table as its domain;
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

import re
from typing import Optional

import sqlglot
from sqlglot import exp

from rag_wright.contracts.ontology_derivation import CandidateTerm, ConsolidatedTerm, Evidence, TermKind


def _words(name: str) -> str:
    """An identifier as lower-case words: `tender_period_end_date` and `tenderPeriodEndDate` both read
    `tender period end date`."""
    return " ".join(re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name).replace("_", " ").lower().split())


def _title(name: str) -> str:
    words = _words(name)
    return words[:1].upper() + words[1:]


def _ref_table(ref: exp.Reference) -> str:
    return ref.this.this.name if isinstance(ref.this, exp.Schema) else ref.this.name


def _check_values(constraint: exp.Expression) -> Optional[list[str]]:
    """The members of a `CHECK (col IN ('a', 'b'))`, or None for any other check."""
    expr = constraint.this
    if isinstance(expr, exp.In) and expr.expressions and all(isinstance(v, exp.Literal) and v.is_string
                                                             for v in expr.expressions):
        return [v.this for v in expr.expressions]
    return None


def import_ddl(ddl: str, *, dialect: Optional[str] = None) -> list[ConsolidatedTerm]:
    """The terms a DDL script declares (OD-9), in the order it declares them; no model."""
    statements = [s for s in sqlglot.parse(ddl, read=dialect) if s is not None]
    comments = {s.this.name: s.expression.this for s in statements
                if isinstance(s, exp.Comment) and str(s.args.get("kind")).upper() == "TABLE"}
    enums = {s.this.name: ([v.this for v in s.expression.expressions], s.sql(dialect=dialect))
             for s in statements if isinstance(s, exp.Create) and str(s.args.get("kind")).upper() == "TYPE"
             and isinstance(s.expression, exp.DataType) and s.expression.this == exp.DataType.Type.ENUM}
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
            add("value", _title(m), unit, quote, parent=label)

    for s in statements:
        if not (isinstance(s, exp.Create) and str(s.args.get("kind")).upper() == "TABLE"
                and isinstance(s.this, exp.Schema)):
            continue
        table = s.this.this.name
        cols = [c for c in s.this.expressions if isinstance(c, exp.ColumnDef)]
        refs = {c.name: _ref_table(k.kind) for c in cols for k in c.constraints if isinstance(k.kind, exp.Reference)}
        for c in s.this.expressions:
            fks = [c] if isinstance(c, exp.ForeignKey) else [e for e in c.expressions if isinstance(e, exp.ForeignKey)] \
                if isinstance(c, exp.Constraint) else []
            for fk in fks:
                refs.update({col.name: _ref_table(fk.args["reference"]) for col in fk.expressions})
        pk = [c.name for c in cols if any(isinstance(k.kind, exp.PrimaryKeyColumnConstraint) for k in c.constraints)]
        pk += [i.name for c in s.this.expressions if isinstance(c, exp.PrimaryKey) for i in c.expressions]
        if len(cols) == 2 and set(refs) == {c.name for c in cols}:  # a join table: one relation
            a, b = (refs[c.name] for c in cols)
            add("object_property", f"has {_words(re.sub(r'_id$', '', cols[1].name))}", table, s.sql(dialect=dialect),
                domain=_title(a), range_=_title(b))
            continue
        cls = _title(table)
        add("class", cls, table, s.sql(dialect=dialect), definition=comments.get(table, ""))
        for c in cols:
            if len(pk) == 1 and c.name == pk[0]:
                continue
            quote = c.sql(dialect=dialect)
            checks = [v for k in c.constraints if isinstance(k.kind, exp.CheckColumnConstraint)
                      for v in [_check_values(k.kind)] if v]
            kind_name = c.args["kind"].args["kind"].name if c.args.get("kind") is not None \
                and c.args["kind"].args.get("kind") is not None else ""
            if c.name in refs:
                add("object_property", f"has {_words(re.sub(r'_id$', '', c.name))}", table, quote, domain=cls,
                    range_=_title(refs[c.name]))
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
                add("datatype_property", f"has {_words(c.name)}", table, quote, domain=cls)
    return list(terms.values())


__all__ = ["import_ddl"]
