"""RX-2 (ADR-0150): the reference pack's conformance to the generic ingestion hook contracts (moved verbatim from
tests/contracts/test_ingestion_hooks.py). Leaves with the pack."""
from __future__ import annotations

from rag_wright.api import Span, check_tiling

CHUNK = "doc-1:0:abc"


def test_the_reference_segmenter_meets_the_contract():
    """The reference pack's legal segmenter is one implementation of the hook; its output passes the same check."""
    from rag_wright.packs.contracts.spans.segment import OperativeSpan, segment_clause

    assert OperativeSpan is Span  # one span contract, not a legal-only twin
    body = '12.1 Limitation. (a) Neither party [except "Licensor"] shall; (b) the cap is $1.5M.\n13. Term.'
    check_tiling(CHUNK, body, segment_clause(CHUNK, body))


def test_the_boundary_decider_contract_is_shared():
    from rag_wright.api import BoundaryDecider
    from rag_wright.packs.contracts.spans import boundary

    assert boundary.BoundaryDecider is BoundaryDecider
