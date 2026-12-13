"""OD-19a (FR-C.8, ADR-0163): an OKF bundle read into the derivation's units.

OKF (the Open Knowledge Format) is a directory of markdown files, one concept each, with a YAML frontmatter block
whose only required key is `type`; `index.md` and `log.md` are reserved listings, not concepts. Each concept becomes
one unit (a large one, several: `bundle_units`): its title, its description and its body's paragraphs, one span each,
so a proposed term's quote is cited to a paragraph and its document is the concept's id (`okf:<path without .md>`). Reading is best effort, as the format
asks of a consumer: unknown keys are kept, a file without frontmatter or with frontmatter that does not parse is read
as body only, and no OKF version is refused.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Optional

import yaml
from pydantic import BaseModel, Field

from rag_wright.contracts.ingestion import Span, Unit
from rag_wright.contracts.ontology_derivation import CandidateTerm, Evidence

log = logging.getLogger(__name__)

_RESERVED = {"index.md", "log.md"}
_FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)
_PARAGRAPHS = re.compile(r"\n\s*\n")
BUDGET = 2000  # characters of a unit: a 9.5 KB schema in one unit overran Propose's 2048-token reply (OD-19a live)


class OkfConcept(BaseModel):
    """One concept document: `id` is its path in the bundle without `.md`; `title` falls back to the file name."""

    id: str
    type: Optional[str] = None
    title: str
    description: Optional[str] = None
    frontmatter: dict[str, Any] = Field(default_factory=dict)
    body: str = ""


def _text(value: Any) -> Optional[str]:
    if value is None:
        return None
    return str(value).strip() or None


def _split(path: Path) -> tuple[dict[str, Any], str]:
    text = path.read_text(encoding="utf-8")
    match = _FRONTMATTER.match(text)
    if not match:
        return {}, text.strip()
    try:
        frontmatter = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError as e:
        log.warning("OKF concept %s: frontmatter does not parse (%s); read as body", path, e)
        return {}, text.strip()
    if not isinstance(frontmatter, dict):
        log.warning("OKF concept %s: frontmatter is not a mapping; read as body", path)
        return {}, text.strip()
    return frontmatter, text[match.end():].strip()


def read_bundle(path: str | Path) -> list[OkfConcept]:
    """Every concept in the bundle at `path`, in path order (reserved files and hidden directories skipped)."""
    root = Path(path)
    if not root.is_dir():
        raise ValueError(f"OKF bundle {root} is not a directory")
    concepts = []
    for file in sorted(root.rglob("*.md")):
        relative = file.relative_to(root)
        if file.name in _RESERVED or any(part.startswith(".") for part in relative.parts):
            continue
        frontmatter, body = _split(file)
        concepts.append(OkfConcept(id=relative.with_suffix("").as_posix(), type=_text(frontmatter.get("type")),
                                   title=_text(frontmatter.get("title")) or file.stem,
                                   description=_text(frontmatter.get("description")), frontmatter=frontmatter,
                                   body=body))
    return concepts


def _parts(blocks: list[str], budget: int) -> list[list[str]]:
    """`blocks` packed in order into parts of at most `budget` characters with a separator after each (a longer
    block alone)."""
    parts: list[list[str]] = [[]]
    for block in blocks:
        if parts[-1] and sum(len(b) + 1 for b in parts[-1]) + len(block) > budget:
            parts.append([])
        parts[-1].append(block)
    return parts


def _paragraphs(body: str, budget: int) -> list[str]:
    """The body's paragraphs, one over `budget` split at its lines (OD-19b live: a 5.4 KB markdown table is one
    paragraph, and its unit's Propose reply lost its candidates)."""
    out = []
    for paragraph in (p.strip() for p in _PARAGRAPHS.split(body)):
        if len(paragraph) > budget:
            out.extend("\n".join(part) for part in _parts(paragraph.split("\n"), budget))
        elif paragraph:
            out.append(paragraph)
    return out


def bundle_units(concepts: list[OkfConcept], *, start: int = 0, budget: int = BUDGET) -> tuple[list[Unit], list[str]]:
    """The units of `concepts`, indexed from `start`, and the document each is from (`okf:<concept id>`). A concept
    is one unit, or, when its text is over `budget` characters, one per part of its paragraphs (each its own chunk,
    each led by the concept's title; a paragraph over `budget` split at its lines), so no unit asks Propose for more
    terms than one reply holds."""
    units, documents = [], []
    for concept in concepts:
        paragraphs = _paragraphs(concept.body, budget)
        lead = [concept.description] if concept.description else []
        for k, part in enumerate(_parts([*lead, *paragraphs], budget)):
            blocks, chunk, spans, offset = [concept.title, *part], f"okf:{concept.id}#c{k}", [], 0
            for i, block in enumerate(blocks):
                text = block + ("\n\n" if i < len(blocks) - 1 else "\n")
                spans.append(Span(span_id=f"{chunk}#{i}", parent_chunk_id=chunk, span_index=i, start=offset,
                                  end=offset + len(text), text=text))
                offset += len(text)
            units.append(Unit(index=start + len(units), anchor=spans[0], spans=spans,
                              text="".join(s.text for s in spans)))
            documents.append(f"okf:{concept.id}")
    return units, documents


def type_terms(concepts: list[OkfConcept], units: list[Unit], documents: list[str]) -> list[CandidateTerm]:
    """OD-19b: each concept's `type` a class candidate, without a model, cited to the concept's first unit (`units`
    and `documents` as `bundle_units` returned them) by the quote `type: <type>`. Consolidated, a type is one class
    whose support is the concepts carrying it; the derivation keeps it unjudged, as it does a schema's terms."""
    first: dict[str, int] = {}
    for unit, document in zip(units, documents):
        first.setdefault(document, unit.index)
    out = []
    for concept in concepts:
        if concept.type:
            index, quote = first[f"okf:{concept.id}"], f"type: {concept.type}"
            out.append(CandidateTerm(unit_index=index, kind="class", label=concept.type, quote=quote,
                                     evidence=Evidence(unit_id=str(index), quote=quote)))
    return out


_SCHEMA = re.compile(r"^#\s+Schema\s*$", re.M | re.I)
_HEADING = re.compile(r"^#\s", re.M)
_LINK = re.compile(r"\[([^\]]*)\]\(([^)]*)\)")
_NAMES = {"column", "column name", "field", "field name", "name"}
_ITEM = re.compile(r"^[-*]\s+`(\w+)`:\s*(.*)$")  # - `column`: description, its type optional
_TYPE = r"([A-Z][A-Z0-9_]*(?:\([\d, ]+\))?)"
_ITEM_TYPE = re.compile(rf"^`{_TYPE}`|\({_TYPE}\)\s*$")  # `TYPE` first, or (TYPE) last


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _schema_rows(body: str) -> list[tuple[str, str, Optional[str], str]]:
    """Each column under the body's `# Schema` heading, in a table naming a column and its type or a list item
    `` - `column`: description `` (its type, where given, `` `TYPE` `` first or ``(TYPE)`` last): (column, type or "",
    the concept the row links to or None, the row as written). A nested (dotted) field is left out."""
    match = _SCHEMA.search(body)
    if not match:
        return []
    end = _HEADING.search(body, match.end())
    lines = body[match.end():end.start() if end else len(body)].split("\n")
    rows, i = [], 0
    while i < len(lines):
        if not lines[i].strip().startswith("|"):
            item = _ITEM.match(lines[i].strip())
            if item:
                typed = _ITEM_TYPE.search(item.group(2))
                rows.append((item.group(1), (typed.group(1) or typed.group(2)) if typed else "", _linked(lines[i]),
                             lines[i].strip()))
            i += 1
            continue
        table = []
        while i < len(lines) and lines[i].strip().startswith("|"):
            table.append(lines[i].strip())
            i += 1
        header = [c.lower() for c in _cells(table[0])]
        name = next((k for k, h in enumerate(header) if h in _NAMES), None)
        if name is None or "type" not in header:
            continue
        for row in table[2:]:
            cells = _cells(row)
            if len(cells) != len(header):
                continue
            column = _LINK.sub(r"\1", cells[name]).replace("`", "").replace("*", "").strip()
            if re.fullmatch(r"\w+", column):
                rows.append((column, cells[header.index("type")].replace("`", ""), _linked(row), row))
    return rows


def _linked(row: str) -> Optional[str]:
    """The concept a row first links to (its file name), or None."""
    return next((Path(href).stem for _, href in _LINK.findall(row) if href.split("#")[0].endswith(".md")), None)


def _sql_type(declared: str) -> str:
    """A column's type as BigQuery SQL reads it, or JSON (no XSD counterpart: the range left open) when it gives none
    or one the dialect does not know (a mode, `NULLABLE`, say)."""
    from sqlglot import exp

    try:
        built = exp.DataType.build(declared, dialect="bigquery")
    except Exception:  # noqa: BLE001 - a type the dialect cannot read leaves the range open, never fails the bundle
        return "JSON"
    return "JSON" if built.this == exp.DataType.Type.USERDEFINED else built.sql(dialect="bigquery")


def schema_terms(concepts: list[OkfConcept], units: list[Unit], documents: list[str]) -> list[CandidateTerm]:
    """OD-19c: each concept's `# Schema` table (a column, its type and its description per row) through the DDL
    import, without a model: the concept a class named after its file (its `type` the parent, its description the
    definition), each column a datatype property with the XSD range of its type, a column whose row links another
    concept an object property ranging over that concept's class. Each term is cited to its row's span (the class to
    the concept's title); the derivation keeps them unjudged, as it does a schema's terms."""
    from rag_wright.ontology.schema_import import import_ddl

    out = []
    for concept in concepts:
        rows = {column: (kind, ref, row) for column, kind, ref, row in _schema_rows(concept.body)}
        if not rows:
            continue
        table = re.sub(r"\W", "_", Path(concept.id).name)
        columns = ", ".join(f"`{c}` {_sql_type(k)}" + (f" REFERENCES `{re.sub(r'\W', '_', r)}`" if r else "")
                            for c, (k, r, _) in rows.items())
        spans = [(u.index, sp) for u, d in zip(units, documents) if d == f"okf:{concept.id}" for sp in u.spans]

        def cite(quote: str) -> dict:
            index, span = next((i, sp) for i, sp in spans if quote in sp.text)
            return {"unit_index": index, "quote": quote,
                    "evidence": Evidence(unit_id=str(index), span_id=span.span_id, quote=quote)}

        for term in import_ddl(f"CREATE TABLE `{table}` ({columns});", dialect="bigquery"):
            for m in term.members:
                if m.quote.startswith("CREATE"):
                    extra = {"parent": concept.type, "definition": concept.description or ""} \
                        if m.kind == "class" else {}
                    out.append(m.model_copy(update={**cite(concept.title), **extra}))
                else:
                    out.append(m.model_copy(update=cite(rows[m.quote.split()[0].strip("`")][2])))
    return out


__all__ = ["OkfConcept", "bundle_units", "read_bundle", "schema_terms", "type_terms"]
