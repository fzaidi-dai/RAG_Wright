"""The contracts pack's EDGAR-CIK resolution test, moved out of test_entity_resolution.py (RX-2, ADR-0150): it injects
the pack's `build_edgar_registry` into the engine's resolver seam and leaves the engine with the pack."""
from __future__ import annotations

from rag_wright.capabilities.disambiguation import DisambiguationResult, MentionCluster
from rag_wright.capabilities.entity_resolution import resolve_entities
from rag_wright.contracts.provenance import ConfidenceTag

_ORG = "Organization"
_X = ConfidenceTag.EXTRACTED


def _cluster(key: str, representative: str, *variants: str, chunk_ids=("docA:0:h",)) -> MentionCluster:
    return MentionCluster(key=key, representative=representative, variants=list(variants or (representative,)),
                          entity_type=_ORG, confidence=_X, chunk_ids=list(chunk_ids))


def _disambig(*clusters: MentionCluster) -> DisambiguationResult:
    return DisambiguationResult(clusters=list(clusters), rejected=[])


def test_sec_corpus_resolves_via_the_injected_cik_resolver():
    # acceptance: the SEC pack's EDGAR-CIK resolver (build_edgar_registry) is injected unchanged
    from rag_wright.packs.contracts.corpus.edgar import build_edgar_registry

    sec = build_edgar_registry([{"cik_str": 320193, "title": "Apple Inc.", "ticker": "AAPL"}])
    clusters = _disambig(_cluster("apple inc", "Apple Inc."))

    result = resolve_entities(clusters, [], resolver=sec)

    assert result.entities[0].entity_id == "0000320193"  # the EDGAR CIK (format owned by the SEC pack)
