"""OD-2 (FR-C.8, ADR-0163): what ontology derivation emits -- a PROPOSAL against a read-only seed pack, never an edit.

A run over a corpus places every candidate it finds in one of four lists (the Link stage's outcomes):

- `new_terms`: genuinely new terms, each with its relations to the seed or to other new terms;
- `covered`: a new wording of a term the seed already has (a proposed synonym, not a new term);
- `conflicts`: the corpus uses a seed term differently (a review finding only);
- `uncertain`: candidates a person must place.

`schema_proposals` proposes, for each new term the store must hold, its entries in the engine's bridge vocabulary
(`eng:KgVertexType`, `eng:kgProperty`, `eng:uniqueIndexOn`, `eng:KgStructuralEdge`); a product writes them into its
own decision documents. A relation names its target by `TermRef`: a seed IRI, or the `id` of a term in the same
proposal.
"""

from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from rag_wright.contracts.ingestion import Unit

TermKind = Literal["class", "object_property", "datatype_property", "value"]
TermRef = str  # a seed IRI (http...), or the `id` of a new term in the same proposal

# The property types ArcadeDB 26.11 accepts in `CREATE PROPERTY` (probed live, OD-2); the type string goes
# straight into SQL (`ensure_pack_schema`), so nothing else may be proposed.
ARCADEDB_PROPERTY_TYPES = frozenset({
    "BOOLEAN", "BYTE", "SHORT", "INTEGER", "LONG", "FLOAT", "DOUBLE", "DECIMAL", "DATE", "DATETIME", "STRING",
    "BINARY", "LINK", "LIST", "MAP", "EMBEDDED", "ARRAY_OF_SHORTS", "ARRAY_OF_INTEGERS", "ARRAY_OF_LONGS",
    "ARRAY_OF_FLOATS", "ARRAY_OF_DOUBLES"})
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class Evidence(BaseModel):
    """Where a claim comes from: the unit and span, and the verbatim quote."""

    unit_id: str
    span_id: Optional[str] = None
    quote: str
    chunk_id: Optional[str] = None  # the chunk the span is in, where it is known (OD-13's flags carry it)


class ProposedTerm(BaseModel):
    """A term the corpus supports. `value` is a member of a value set (a SKOS concept); `in_scheme` names its set,
    `parent` its broader concept or superclass."""

    id: str
    kind: TermKind
    label: str
    alt_labels: list[str] = Field(default_factory=list)
    definition: Optional[str] = None
    parent: Optional[TermRef] = None
    parent_candidates: list[TermRef] = Field(default_factory=list)  # ranked, most likely first (OD-7d)
    domain: list[TermRef] = Field(default_factory=list)
    range: list[TermRef] = Field(default_factory=list)
    in_scheme: Optional[TermRef] = None
    evidence: list[Evidence] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class CandidateTerm(BaseModel):
    """What Propose reads in one unit (OD-4): a term the text names, its relations by LABEL (resolved to terms only in
    Consolidate and Link), and the verbatim quote it rests on. Ground fills `evidence` (the span the quote is in)."""

    unit_index: int
    kind: TermKind
    label: str
    definition: str = ""
    quote: str
    parent: Optional[str] = None
    domain: Optional[str] = None
    range: Optional[str] = None
    evidence: Optional[Evidence] = None


class ConsolidatedTerm(BaseModel):
    """One concept across the corpus (OD-5): the grounded candidates that name it, merged. `label` is its most
    frequent wording, `alt_labels` the others; `definition` the most frequent one; support counts the documents and
    units naming it; parent / domain / range are votes BY LABEL ({label: candidates naming it}), resolved in Link."""

    id: str
    kind: TermKind
    label: str
    alt_labels: list[str] = Field(default_factory=list)
    definition: str = ""
    members: list[CandidateTerm] = Field(default_factory=list)
    support_documents: int = 0
    support_units: int = 0
    parent: dict[str, int] = Field(default_factory=dict)
    domain: dict[str, int] = Field(default_factory=dict)
    range: dict[str, int] = Field(default_factory=dict)


class DroppedCandidate(BaseModel):
    """A candidate Ground removed, and why (`quote_not_in_unit`: its quote is not in its unit)."""

    candidate: CandidateTerm
    reason: Literal["quote_not_in_unit"]


class CoveredTerm(BaseModel):
    """A wording the seed already covers: proposed as a synonym of `seed_term`."""

    seed_term: str
    label: str
    evidence: list[Evidence] = Field(default_factory=list)
    step: Optional[int] = None  # the matcher's step that decided it: 1 by key, 3 by the judge (OD-16)


class Conflict(BaseModel):
    """The corpus uses `seed_term` in a way its definition does not allow."""

    seed_term: str
    note: str
    evidence: list[Evidence] = Field(default_factory=list)


SourceIssueKind = Literal["empty_record", "untyped_column", "missing_link", "unparsed_frontmatter"]


class SourceIssue(BaseModel):
    """Something a source leaves out or gets wrong that only its owner can fix (OD-19d): an OKF record with no fields
    listed, a column with no type the reader knows (its range left open), a link to a concept not in the bundle, or
    frontmatter that does not parse. `source` is the document (`okf:<concept id>`); `evidence` where it is."""

    source: str
    issue: SourceIssueKind
    note: str
    evidence: list[Evidence] = Field(default_factory=list)


class SchemaProperty(BaseModel):
    name: str
    type: str

    @field_validator("name")
    @classmethod
    def _identifier(cls, value: str) -> str:
        if not _NAME.match(value):
            raise ValueError(f"not a store identifier: {value!r}")
        return value

    @field_validator("type")
    @classmethod
    def _arcadedb_type(cls, value: str) -> str:
        if value not in ARCADEDB_PROPERTY_TYPES:
            raise ValueError(f"not an ArcadeDB property type: {value!r}")
        return value


class SchemaProposal(BaseModel):
    """The store entries one new term needs, with the reason a reviewer reads."""

    term: TermRef
    vertex_name: str
    properties: list[SchemaProperty] = Field(default_factory=list)
    unique_index: Optional[str] = None
    edges: list[str] = Field(default_factory=list)
    reason: str

    @field_validator("vertex_name")
    @classmethod
    def _identifier(cls, value: str) -> str:
        if not _NAME.match(value):
            raise ValueError(f"not a store identifier: {value!r}")
        return value


ReviewItemKind = Literal["new_term", "uncertain", "rejected", "conflict", "store_property", "source_issue"]


class ReviewItem(BaseModel):
    """One thing a person decides (OD-10a). `id` is the term's id, a conflict's `conflict:<n>`, a store property's
    `<vertex>.<property>`, or a source issue's `source_issue:<n>` (OD-19d); `proposed` is what the run proposes, by name (parent, domain, range, kind, type)."""

    id: str
    item: ReviewItemKind
    label: str
    reason: str
    proposed: dict[str, str | list[str] | None] = Field(default_factory=dict)
    evidence: list[Evidence] = Field(default_factory=list)


class ReviewDecision(BaseModel):
    """A reviewer's decision on one item: accept (optionally with a new parent, kind, or store name and type),
    reject, or synonym (of `seed_term`). `direction` is free text for the update agent (OD-14); every decision is kept
    on the proposal as labelled data."""

    id: str
    action: Literal["accept", "reject", "synonym"]
    parent: Optional[TermRef] = None
    kind: Optional[TermKind] = None
    seed_term: Optional[str] = None
    name: Optional[str] = None
    type: Optional[str] = None
    direction: str = ""
    reviewer: str = ""


class OntologyProposal(BaseModel):
    """One derivation run's output. `namespace` is where new terms are minted; it is never the seed's."""

    namespace: str
    seed: Optional[str] = None
    new_terms: list[ProposedTerm] = Field(default_factory=list)
    covered: list[CoveredTerm] = Field(default_factory=list)
    conflicts: list[Conflict] = Field(default_factory=list)
    uncertain: list[ProposedTerm] = Field(default_factory=list)
    rejected: list[ProposedTerm] = Field(default_factory=list)  # judged not a domain term: kept for review (OD-7a)
    schema_proposals: list[SchemaProposal] = Field(default_factory=list)
    decisions: list[ReviewDecision] = Field(default_factory=list)  # applied review decisions (OD-10a)
    source_issues: list[SourceIssue] = Field(default_factory=list)  # for the sources' owners to fix (OD-19d)



class DerivationRequest(BaseModel):
    """The `ontology_registry_derivation` capability's input (OD-10b). `units` are the corpus's extraction units and
    `documents` the document each one is from (default: each its own); `seed` the pack `.ttl` files to augment (read,
    never written; none: derive from nothing); `ddl` a schema script imported without a model (`dialect` as sqlglot
    names it); `okf` the path of an OKF bundle whose concepts are read as further units (OD-19a); `model` Propose's
    model (default: the workspace's structured-reasoning model); `place` whether a decision model chooses each new
    class's or value's seed parent."""

    namespace: str
    units: list[Unit] = Field(default_factory=list)
    documents: list[str] = Field(default_factory=list)
    seed: list[str] = Field(default_factory=list)
    ddl: Optional[str] = None
    dialect: Optional[str] = None
    okf: Optional[str] = None
    model: Optional[str] = None
    place: bool = True


class TermFlag(BaseModel):
    """OD-13 (ADR-0163 decision 6): one entry of a workspace's review queue, a term the pack does not cover yet.
    `key` (family and lemma key, set when flagged) is what a later flag of the same term merges on; `documents` is
    its support; `uncertain` marks a term Link found may be a seed term already. `source` says who flagged it: the
    ingestion flagger (`derived`), a mention that resolved to no ontology entity (`unresolved`) or an agent. A
    `rejected` entry is never flagged again."""

    key: str = ""
    kind: TermKind
    label: str
    alt_labels: list[str] = Field(default_factory=list)
    definition: Optional[str] = None
    source: Literal["derived", "unresolved", "agent"] = "derived"
    status: Literal["pending", "accepted", "rejected"] = "pending"
    uncertain: bool = False
    documents: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    parent_candidates: list[TermRef] = Field(default_factory=list)  # seed parents, most likely first
    decision: Optional[ReviewDecision] = None  # the reviewer's decision once applied (OD-14), kept as labelled data
    wording_counts: dict[str, int] = Field(default_factory=dict)  # how often each wording was flagged; label = most


class TermDelta(BaseModel):
    """OD-14 (ADR-0163 decision 6): one applied decision on a queue entry, as a numbered delta. `additions` is the
    `.ttl` it adds to the pack (empty for a rejection); `term` is the term the cited spans are now tagged with (the
    new term, or the seed term for a synonym); `spans` the spans tagged."""

    version: int
    flag_key: str
    decision: ReviewDecision
    term: Optional[TermRef] = None
    additions: str = ""
    spans: list[str] = Field(default_factory=list)
    applied_at: str = ""
    relies_on: list[TermRef] = Field(default_factory=list)  # OD-17: pack terms its additions point to (read from them)
    incompatible: list[TermRef] = Field(default_factory=list)  # OD-17: of those, the ones the pack no longer has



class FlagsRequest(BaseModel):
    """OD-15: the `ontology_flags` input, list the workspace's review queue: the entries with `status` (None: all),
    most supported first, at most `limit`."""

    status: Optional[Literal["pending", "accepted", "rejected"]] = "pending"
    limit: Optional[int] = Field(default=None, ge=1)


class FlagRequest(BaseModel):
    """OD-15: the `ontology_flag` input, terms to put in the review queue (a mention a resolver could not place,
    `source="unresolved"`, or a term an agent noticed, `source="agent"`), each with its quotes."""

    flags: list[TermFlag] = Field(min_length=1)


class TermUpdateRequest(BaseModel):
    """OD-15: the `ontology_term_update` input, a reviewer's decision on one pending entry (its `id` is the entry's
    key), applied against the pack (`seed` `.ttl` paths, read, never written), minting new terms under
    `namespace`."""

    decision: ReviewDecision
    seed: list[str]
    namespace: str


class CoverageRequest(BaseModel):
    """OD-16: the `ontology_question_coverage` input, a user's question checked against the pack (`seed` `.ttl` paths
    plus the workspace's accepted deltas); the terms it names that the pack lacks go to the review queue."""

    question: str = Field(min_length=1)
    seed: list[str]


class QuestionCoverage(BaseModel):
    """OD-16: how much of a question the pack covers. `coverage` is the share of the terms the question names that
    the pack has (None: it names none); `uncovered` are the others' labels, `flags` the queue entries they wrote (none
    for a term already decided)."""

    question: str
    coverage: Optional[float] = None
    covered: list[CoveredTerm] = Field(default_factory=list)
    uncovered: list[str] = Field(default_factory=list)
    flags: list[TermFlag] = Field(default_factory=list)


__all__ = ["ARCADEDB_PROPERTY_TYPES", "CandidateTerm", "Conflict", "ConsolidatedTerm", "CoverageRequest", "CoveredTerm", "DerivationRequest", "DroppedCandidate", "Evidence", "FlagRequest", "FlagsRequest", "OntologyProposal", "ProposedTerm", "QuestionCoverage",
           "ReviewDecision", "ReviewItem", "ReviewItemKind",
           "SchemaProperty", "SchemaProposal", "SourceIssue", "SourceIssueKind", "TermDelta", "TermFlag", "TermKind", "TermRef", "TermUpdateRequest"]
