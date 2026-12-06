"""PS-R3: the reference contracts pack's `unit_representative` rules (`operative_span`, `provision_vote`), moved
verbatim from tests/ingestion/test_unit_representative.py by RX-2 (ADR-0150). Leaves with the pack."""
from __future__ import annotations

from rag_wright.api import Span, TaggedSpan


# Helpers copied from the engine's test_unit_representative.py so this file stands alone when it moves (RX-2).
def _ts(i, text, tag, kind=None):
    return TaggedSpan(span=Span(span_id=f"c#{i}", parent_chunk_id="c", span_index=i, text=text, start=0,
                                end=len(text), kind=kind), tags=[tag] if tag else [])


def _scored(i, text, scores, kind=None):
    ranked = sorted(scores, key=scores.get, reverse=True)
    return TaggedSpan(span=Span(span_id=f"c#{i}", parent_chunk_id="c", span_index=i, text=text, start=0,
                                end=len(text), kind=kind), tags=ranked, scores=scores)


# --- the reference contracts pack's rule: the operative span, not the heading ------------------------------------


def test_operative_span_skips_a_heading_label():
    from rag_wright.packs.contracts.subgraphs.contract_ingestion_pipeline import operative_span

    heading = _ts(0, "Section 9. Uncapped Liability.", "Cap On Liability")
    body = _ts(1, "Notwithstanding Section 8, there shall be no cap on liability for indemnification.",
               "Uncapped Liability")
    assert operative_span([heading, body]) is body


def test_operative_span_skips_heading_kinds_and_untagged_spans():
    from rag_wright.packs.contracts.subgraphs.contract_ingestion_pipeline import operative_span

    title = _ts(0, "Limitation of Liability and Indemnification Obligations of the Parties", "Cap On Liability",
                kind="heading")
    untagged = _ts(1, "As used in this Section, the following terms apply to the parties hereto.", "NONE")
    body = _ts(2, "Either party's aggregate liability shall not exceed the fees paid.", "Cap On Liability")
    assert operative_span([title, untagged, body]) is body


def test_operative_span_falls_back_to_a_tagged_heading_then_the_first_member():
    from rag_wright.packs.contracts.subgraphs.contract_ingestion_pipeline import operative_span

    heading = _ts(0, "Governing Law", "Governing Law")
    untagged = _ts(1, "See the schedule attached hereto for the details of this arrangement.", "NONE")
    assert operative_span([heading, untagged]) is heading  # no tagged operative span -> the tagged heading
    a, b = _ts(0, "Section 3.", "NONE"), _ts(1, "Text without a function at all, in a sentence.", "NONE")
    assert operative_span([a, b]) is a  # nothing tagged at all -> the first member (the grouper's own choice)


# --- the reference rule as measured (PS-R3, CUAD: rule D): vote over the operative (non-heading) members ---------


def test_provision_vote_labels_by_summed_operative_probabilities_and_cites_the_strongest_member():
    from rag_wright.packs.contracts.subgraphs.contract_ingestion_pipeline import provision_vote

    heading = _scored(0, "Section 8. Limitation of Liability.", {"Cap On Liability": 0.6, "Uncapped Liability": 0.3})
    carve = _scored(1, "Except for breaches of confidentiality, in no event shall liability exceed the fees paid.",
                    {"Uncapped Liability": 0.55, "Cap On Liability": 0.40})
    cap = _scored(2, "In no event shall either party be liable for any indirect or consequential damages.",
                  {"Cap On Liability": 0.70, "Uncapped Liability": 0.20})
    rep = provision_vote([heading, carve, cap])
    assert rep.primary_tag == "Cap On Liability"  # 0.40 + 0.70 beats 0.55 + 0.20 (the heading does not vote)
    assert rep.span.span_id == "c#2"  # cited by the operative member most confident in that label


def test_provision_vote_keeps_a_carve_out_section_uncapped():
    from rag_wright.packs.contracts.subgraphs.contract_ingestion_pipeline import provision_vote

    heading = _scored(0, "Section 9. Uncapped Liability.", {"Cap On Liability": 0.6, "Uncapped Liability": 0.35})
    body = _scored(1, "Notwithstanding Section 8, there shall be no cap on liability for indemnification.",
                   {"Uncapped Liability": 0.6, "Cap On Liability": 0.3})
    rep = provision_vote([heading, body])
    assert (rep.primary_tag, rep.span.span_id) == ("Uncapped Liability", "c#1")


def test_provision_vote_without_probabilities_falls_back_to_the_operative_span():
    from rag_wright.packs.contracts.subgraphs.contract_ingestion_pipeline import (
        operative_span,
        provision_vote,
    )

    heading = _ts(0, "Section 9. Uncapped Liability.", "Cap On Liability")
    body = _ts(1, "Notwithstanding Section 8, there shall be no cap on liability for indemnification.",
               "Uncapped Liability")
    assert provision_vote([heading, body]) is operative_span([heading, body])


