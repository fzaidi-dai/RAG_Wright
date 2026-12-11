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


class Conflict(BaseModel):
    """The corpus uses `seed_term` in a way its definition does not allow."""

    seed_term: str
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


__all__ = ["ARCADEDB_PROPERTY_TYPES", "CandidateTerm", "Conflict", "ConsolidatedTerm", "CoveredTerm", "DroppedCandidate", "Evidence", "OntologyProposal", "ProposedTerm",
           "SchemaProperty", "SchemaProposal", "TermKind", "TermRef"]
