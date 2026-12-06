"""ING-1 (ADR-0124): the generic ingestion hook contracts.

Ingestion is parse -> chunk -> segment -> (tag) -> group into units -> extract -> write, plus the span index and the
entity graph. The engine owns the wiring, indexing, page provenance, ids, writing, progress and dead-lettering; a
DOMAIN overrides only the domain-shaped hooks below, each with a domain-neutral engine default. The reference
(contract) pack's legal segmenter, provision grouping, boundary decider, function classifier and clause extractor
are one set of implementations of these hooks, not the engine's definition of them.

The `check_*` functions are what the engine enforces on every hook's output, default or override alike.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal, Optional, Protocol, Sequence

from pydantic import BaseModel, Field, model_validator

from rag_wright.contracts.provenance import ConfidenceTag
from rag_wright.store.seam import KgEdge, KgNode


class IngestionContractError(ValueError):
    """A hook's output broke the ingestion contract (tiling, unit integrity, or record provenance)."""


# The engine's domain-neutral layout kinds. The docling-backed default maps docling's item labels onto these, so a
# hook never depends on the parser's own label set.
LayoutKind = Literal[
    "title", "heading", "paragraph", "list_item", "table", "caption", "footnote",
    "page_header", "page_footer", "code", "formula", "form", "other",
]


# What a span starts with: a layout kind, or `table_row` for a table row after the header. A span that opens with a
# heading is `heading` (the heading joins the content it introduces).
SpanKind = Literal[
    "title", "heading", "paragraph", "list_item", "table", "table_row", "caption", "footnote",
    "page_header", "page_footer", "code", "formula", "form", "other",
]


class LayoutItem(BaseModel):
    """One layout element of the parsed document that overlaps a chunk, in CHUNK-relative offsets."""

    model_config = {"frozen": True}

    kind: LayoutKind
    text: str
    start: int
    end: int  # exclusive
    level: Optional[int] = None  # heading depth (1 = top), when the parse knows it
    pages: list[int] = []  # 1-based source pages, when the parse carried them

    @model_validator(mode="after")
    def _offsets(self) -> "LayoutItem":
        if self.start < 0 or self.end < self.start:
            raise ValueError(f"invalid layout offsets [{self.start}, {self.end})")
        return self


class Span(BaseModel):
    """One span: the smallest citeable unit, indexed for retrieval. It points back to its parent chunk; `span_id` is
    `<parent_chunk_id>#<span_index>` (identifier rule) and `start`/`end` are offsets into the chunk text."""

    model_config = {"extra": "forbid"}  # ING-8d: a dropped field (`parent_okf_path`) fails loudly, never silently

    span_id: str
    parent_chunk_id: str
    span_index: int
    start: int
    end: int  # exclusive; the spans of a chunk tile its text
    text: str  # text[start:end], raw (strip at use time)
    pages: list[int] = []  # the source page(s) the span overlaps (set at ingest)
    bbox: tuple[float, float, float, float] | None = None  # best-effort single-item box (l, t, r, b)
    kind: Optional[SpanKind] = None  # set by the segmenter; None = plain text to a unit grouper (ING-3)

    @model_validator(mode="after")
    def _offsets(self) -> "Span":
        if self.start < 0 or self.end < self.start:
            raise ValueError(f"invalid span offsets [{self.start}, {self.end})")
        return self


class TaggedSpan(BaseModel):
    """A span with the optional span tagger's soft tags (primary first) and their scores. `primary` states the
    primary tag explicitly when it is not simply the first tag (e.g. a placeholder for an untagged span)."""

    span: Span
    tags: list[str] = []
    scores: dict[str, float] = {}
    primary: Optional[str] = None

    @property
    def primary_tag(self) -> str:
        return self.primary if self.primary is not None else (self.tags[0] if self.tags else "")


class TableRow(BaseModel):
    """One data row of a parsed table, read from the parse's cell GRID (exact cell text, whitespace collapsed)
    -- whole even when the chunker split the table. `columns` is the table's first row as parsed; `row_index` is the
    0-based grid row (data rows start at 1). Domain-neutral: what a column MEANS is the domain's decision."""

    model_config = {"frozen": True}

    table_ref: str  # the parse's table self-ref
    sheet: Optional[str] = None  # spreadsheet sheet name, when the table came from one
    page: Optional[int] = None  # 1-based page, when the parse carried one
    row_index: int
    columns: list[str]
    values: list[str]

    def cell(self, column: str) -> Optional[str]:
        """The value under the first column named `column` (exact match), or None."""
        return self.values[self.columns.index(column)] if column in self.columns else None


class Unit(BaseModel):
    """The extraction unit: consecutive spans grouped by the unit grouper. `text` is what the extractor reads;
    `anchor` is the citation anchor for records read from it (a member span)."""

    index: int
    anchor: Span
    spans: list[Span]
    text: str
    tags: list[str] = []
    table_row: Optional[TableRow] = None  # ING-7: set when the unit is ONE data row of a parsed table

    @model_validator(mode="after")
    def _integrity(self) -> "Unit":
        if not self.spans:
            raise ValueError("a unit needs at least one span")
        if self.anchor.span_id not in {s.span_id for s in self.spans}:
            raise ValueError(f"anchor {self.anchor.span_id!r} is not a member of the unit")
        if not self.text.strip():
            raise ValueError("a unit needs non-blank text")
        return self


class UnitExtraction(BaseModel):
    """What an extractor returns for one unit: typed KG nodes/edges in the pack's schema (types the pack `.ttl`
    declares). Provenance (FR-S.4, enforced by `check_extraction`): a fact node or edge carries `span_id` (a span of
    this unit) and `confidence` (a `ConfidenceTag` value) as props; nodes without a `span_id` are shared vocabulary
    (value or taxonomy nodes); a non-empty extraction must cite at least once."""

    model_config = {"arbitrary_types_allowed": True}

    nodes: list[KgNode] = []
    edges: list[KgEdge] = []


# --- the hooks -------------------------------------------------------------------------------------------------

class Segmenter(Protocol):
    """chunk -> spans that tile its text. Sync (CPU). `layout` is the parse's layout overlapping the chunk (empty
    for a text-only source)."""

    def __call__(self, chunk_id: str, text: str, layout: Sequence[LayoutItem]) -> list[Span]: ...


class SpanTagger(Protocol):
    """Optional: soft tags per span of one chunk, aligned to `spans`."""

    def __call__(self, chunk_text: str, spans: Sequence[Span]) -> Awaitable[list[TaggedSpan]]: ...


# Optional residue decider for the unit grouper: candidate texts -> "starts a new unit?" per text.
BoundaryDecider = Callable[[list[str]], Awaitable[list[bool]]]


class UnitRepresentative(Protocol):
    """PS-R3: which member span represents a unit -- a DOMAIN decision. The engine applies it after grouping (to any
    grouper's units): the chosen span becomes the unit's `anchor` (the citation its records carry and the span their
    provenance points to) and its primary tag leads the unit's `tags` (the label the extractor reads). Must return
    one of `members` (the unit's spans, in order, with their tags and `scores`) -- or a copy of one with its `primary`
    set, when the unit's label is decided across members (e.g. a vote over their `scores`). Without it the grouper's own choice stands (the
    engine's default grouper: the first member, often a heading -- a weak label)."""

    def __call__(self, members: Sequence[TaggedSpan]) -> TaggedSpan: ...


class UnitGrouper(Protocol):
    """A document's spans (in order, across chunks) -> extraction units. May drop spans (e.g. page furniture); a
    dropped span stays in the span index. `decider` (a `BoundaryDecider`: candidate line texts -> "starts a new
    unit?" per text), when set, settles the boundaries the grouper's rules are unsure of."""

    def __call__(
        self, spans: Sequence[TaggedSpan], *, decider: Optional[BoundaryDecider] = None
    ) -> Awaitable[list[Unit]]: ...


class Extractor(Protocol):
    """One unit -> the domain's typed records (required; the domain-specific step)."""

    def __call__(self, unit: Unit, *, source_doc_id: str) -> Awaitable[UnitExtraction]: ...


class RecordWriter(Protocol):
    """Optional: persist a document's extractions. The engine default writes them with `kg_write`. Return the number of
    records now in the graph (written, or found already written); `None` lets the engine count the record nodes it
    handed over (RuleWright, 2026-10-31: only the writer knows what landed)."""

    def __call__(self, source_doc_id: str, extractions: Sequence[UnitExtraction]) -> Awaitable[Optional[int]]: ...


# --- the engine-enforced checks --------------------------------------------------------------------------------

def check_tiling(chunk_id: str, text: str, spans: Sequence[Span]) -> None:
    """A segmenter's spans must tile `text` in order, byte-faithfully, under the `span_id` scheme."""
    pos = 0
    for i, s in enumerate(spans):
        if s.parent_chunk_id != chunk_id:
            raise IngestionContractError(f"span {i}: parent_chunk_id {s.parent_chunk_id!r} != {chunk_id!r}")
        if s.span_index != i or s.span_id != f"{chunk_id}#{i}":
            raise IngestionContractError(f"span {i}: span_id {s.span_id!r} / span_index {s.span_index} off the "
                                         f"'<chunk_id>#<index>' scheme")
        if s.start != pos:
            raise IngestionContractError(f"span {i}: starts at {s.start}, expected {pos} (spans must tile the text)")
        if s.text != text[s.start:s.end]:
            raise IngestionContractError(f"span {i}: text is not the slice text[{s.start}:{s.end}]")
        pos = s.end
    if pos != len(text):
        raise IngestionContractError(f"spans end at {pos}, text has {len(text)} chars (spans must tile the text)")


def check_units(spans: Sequence[Span], units: Sequence[Unit]) -> None:
    """A grouper's units must use known spans, each at most once, in document order, indexed 0..k-1."""
    order = {s.span_id: i for i, s in enumerate(spans)}
    seen: set[str] = set()
    last = -1
    for k, u in enumerate(units):
        if u.index != k:
            raise IngestionContractError(f"unit {k}: index {u.index}, expected {k}")
        for s in u.spans:
            if s.span_id not in order:
                raise IngestionContractError(f"unit {k}: unknown span {s.span_id!r}")
            if s.span_id in seen:
                raise IngestionContractError(f"unit {k}: span {s.span_id!r} is in more than one unit")
            if order[s.span_id] <= last:
                raise IngestionContractError(f"unit {k}: span {s.span_id!r} is out of document order")
            seen.add(s.span_id)
            last = order[s.span_id]


_CONFIDENCE = {c.value for c in ConfidenceTag}


def check_extraction(unit: Unit, extraction: UnitExtraction) -> None:
    """Provenance (FR-S.4), wherever the facts live -- on nodes or on edges (ADR-0124): every node or edge
    that carries a `span_id` must cite a span of its unit, every `confidence` must be a `ConfidenceTag`, and a
    non-empty extraction must cite at least once. Nodes without a `span_id` are shared vocabulary (value or taxonomy
    nodes) and are allowed beside a cited fact."""
    members = {s.span_id for s in unit.spans}
    cited = False
    for kind, element in [("node", n) for n in extraction.nodes] + [("edge", e) for e in extraction.edges]:
        span_id, confidence = element.props.get("span_id"), element.props.get("confidence")
        if span_id is not None:
            if span_id not in members:
                raise IngestionContractError(f"{element.type} {kind}: span_id {span_id!r} is not a span of "
                                             f"unit {unit.index}")
            cited = True
        if confidence is not None and confidence not in _CONFIDENCE:
            raise IngestionContractError(f"{element.type} {kind}: confidence {confidence!r} is not one of "
                                         f"{sorted(_CONFIDENCE)}")
    if (extraction.nodes or extraction.edges) and not cited:
        raise IngestionContractError(f"no provenance: no node or edge cites a span_id of unit {unit.index}")


# --- ING-4b: tuning + sources -----------------------------------------------------------------------------------

TableMode = Literal["auto", "record", "block"]

# PS-13: the fields the engine writes on every `Document` node; product metadata may not shadow them
DOCUMENT_FIELDS = ("doc_id", "parent_doc_id", "filename", "media_type", "sha256")
_METADATA_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_SCALAR = (str, int, float, bool)


def _check_metadata(metadata: dict[str, Any]) -> None:
    for key, value in metadata.items():
        if not isinstance(key, str) or not _METADATA_KEY.fullmatch(key):
            raise ValueError(f"metadata key {key!r} must be an identifier (letters, digits, underscore)")
        if key in DOCUMENT_FIELDS:
            raise ValueError(f"metadata key {key!r} is an engine field of the Document node")
        if not (value is None or isinstance(value, _SCALAR)
                or (isinstance(value, list) and all(isinstance(v, _SCALAR) for v in value))):
            raise ValueError(f"metadata {key!r}: a value is a string, number, boolean, None or a list of those")


class RecordTableRule(BaseModel):
    """When `auto` treats a table as a DATABASE (one unit per row): a header of `min_header_cols`+ named columns,
    `distinct_ratio`+ of them distinct (a merged cell's adjacent repeats count once), and either a serial first
    column in `serial_ratio`+ of the rows or `min_cols`+ columns."""

    model_config = {"frozen": True}

    min_header_cols: int = 3
    distinct_ratio: float = 0.8
    serial_ratio: float = 0.8
    min_cols: int = 8


class IdentifierRule(BaseModel):
    """What counts as a record IDENTIFIER when linking an embedded file to a row: a token (4+ chars, contains a
    digit) on at most `max_rows` table rows and in at most `max_files` embedded files."""

    model_config = {"frozen": True}

    max_rows: int = 3
    max_files: int = 3


class IngestionTuning(BaseModel):
    """Every structural threshold of the default ingestion hooks, in one place (defaults = the evaluated values).
    Mechanism tuning, not domain knowledge (ADR-0066): set it from `evaluate_ingestion` runs on your own samples."""

    model_config = {"frozen": True}

    max_unit_chars: int = 6000  # unit cap; a split table's continuation units repeat the header row
    min_fragment_alnum: int = 2  # a span with fewer letters/digits folds into a neighbour
    record_table: RecordTableRule = RecordTableRule()
    identifier: IdentifierRule = IdentifierRule()
    extract_concurrency: int = 8  # in-flight extractor calls per run (network-bound extractors)
    document_concurrency: int = 2  # documents ingested at once
    # GR-3a (ADR-0155): the product's rule for an OCR'd page the vision model re-read: (page, ocr_text, vlm_text)
    # -> readable? It has the last word on every escalated page (reject invented text, accept a data sheet); a page
    # it rejects loses its vision text (ADR-0157). Without a judge that text is kept and the page flagged.
    # The verdict is cached with the parse: clear the parse cache after changing the judge.
    page_judge: Optional[Callable[[int, str, str], bool]] = None
    # PS-30 (ADR-0158): parse PDFs in this many spawned worker processes (0: in this process, one PDF at a time). A
    # worker owns its pdfium and docling models (about 1-2 GB and a few seconds to load), so PDFs parse side by side
    # and a native crash ends one document, not the ingest. With workers, `page_judge` must be a module-level function,
    # and a script that runs the ingest must guard it with `if __name__ == "__main__":` (a spawned worker imports it).
    parse_processes: int = Field(default=0, ge=0)


class IngestSource(BaseModel):
    """One document to ingest: either a file `path`, or in-memory `data` (bytes, e.g. an upload) with its file `name`
    (the extension picks the format); its `doc_id` (default: derived from the file name), how its tables are grouped
    (`auto` decides per table; `record` / `block` force one mode), whether hidden spreadsheet sheets are ingested,
    and the product's own `metadata`: written onto the document's `Document` node in the same write as the
    engine's fields, and onto each embedded file's. Keys are identifiers that do not shadow an engine field
    (`doc_id`, `parent_doc_id`, `filename`, `media_type`, `sha256`); values are strings, numbers, booleans, None or lists of those. Read or filter it with
    `kg_read(ws, "Document", where={...})`; change it later with `kg_update`."""

    model_config = {"frozen": True}

    path: Optional[str] = None
    data: Optional[bytes] = Field(default=None, repr=False)
    name: Optional[str] = None
    doc_id: Optional[str] = None
    table_mode: TableMode = "auto"
    include_hidden_sheets: bool = True
    metadata: Optional[dict[str, Any]] = None

    @model_validator(mode="after")
    def _one_form(self) -> "IngestSource":
        if (self.path is None) == (self.data is None):
            raise ValueError("an IngestSource takes either `path` or `data` (with `name`), not both or neither")
        if self.data is not None and not self.name:
            raise ValueError("`data` needs a `name` (the file name; its extension picks the format)")
        if self.metadata:
            _check_metadata(self.metadata)
        return self

    @property
    def display_name(self) -> str:
        """The file name: `name` for bytes, the path's file name otherwise."""
        return self.name if self.data is not None else Path(self.path).name

    def read_bytes(self) -> bytes:
        """The document's bytes: `data`, or the file at `path`."""
        return self.data if self.data is not None else Path(self.path).read_bytes()
