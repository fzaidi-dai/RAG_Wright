"""Graph extraction (FR-C.6/FR-I.4): the extractor seam merges every extractor's facts for one chunk.

Hermetic: a stub `Extractor` (no docling-graph, no network) stands in for a domain's extractor; the seam under test is
the engine's `run_extractors`. A domain's own extractors are tested with their pack.
"""

from __future__ import annotations

from rag_wright.contracts.extraction import EntityMention, ExtractionResult, run_extractors
from rag_wright.contracts.graph import RelationshipFact
from rag_wright.contracts.identifiers import ChunkId
from rag_wright.contracts.provenance import ConfidenceTag, Provenance

_CID = ChunkId.of("docA", 0, "chunk text")


class _StubExtractor:
    """Names -> System mentions + one `Depends On` fact between the first two (a domain's extractor, stubbed)."""

    name = "stub"

    def __init__(self, names: list[str]) -> None:
        self._names = names

    def extract(self, chunk_id: ChunkId, text: str) -> ExtractionResult:
        mentions = [EntityMention(text=n, entity_type="System", confidence=ConfidenceTag.EXTRACTED)
                    for n in self._names]
        facts = [RelationshipFact(provenance=Provenance.of(chunk_id), confidence=ConfidenceTag.EXTRACTED,
                                  source_ref=self._names[0], relationship_type="Depends On",
                                  target_ref=self._names[1])] if len(self._names) >= 2 else []
        return ExtractionResult(chunk_id=chunk_id, entity_mentions=mentions, relationship_facts=facts)


# --- the seam merges results ---------------------------------------------------------------------


def test_run_extractors_merges_multiple_extractors():
    a = _StubExtractor(["billing", "auth"])
    b = _StubExtractor(["storage"])
    merged = run_extractors([a, b], _CID, "text")
    assert merged.chunk_id == _CID
    assert {m.text for m in merged.entity_mentions} == {"billing", "auth", "storage"}
    assert len(merged.relationship_facts) == 1  # the DEPENDS_ON from extractor a's two systems
