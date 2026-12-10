"""OD-4: Propose (a model per unit, candidates with verbatim quotes) and Ground (the quote must be in the unit; the
span it starts in is the evidence). Hermetic: Propose's model factory is a fake; Ground uses no model."""

from __future__ import annotations

from rag_wright.contracts.ingestion import Span, Unit
from rag_wright.ontology.derivation import ground_terms, propose_terms


def _unit(index: int, *parts: str) -> Unit:
    spans, start, chunk = [], 0, f"doc{index}#c0"
    for i, text in enumerate(parts):
        spans.append(Span(span_id=f"{chunk}#{i}", parent_chunk_id=chunk, span_index=i, start=start,
                          end=start + len(text), text=text))
        start += len(text)
    return Unit(index=index, anchor=spans[0], spans=spans, text="".join(parts))


UNITS = [_unit(0, "Lot 1: road resurfacing works. ", "Award criterion: lowest price."),
         _unit(1, "The framework agreement runs for four years.")]


class FakeStructured:
    """Stands in for `build_tag_structured`: records each prompt, answers from `replies` by the schema's name."""

    def __init__(self, replies):
        self.replies, self.prompts = replies, []

    def __call__(self, model_id, schema, **kwargs):
        outer = self

        class Runnable:
            async def ainvoke(self, prompt):
                outer.prompts.append((model_id, schema.__name__, prompt))
                reply = outer.replies[schema.__name__].pop(0)
                if isinstance(reply, Exception):
                    raise reply
                return schema.model_validate(reply)
        return Runnable()


def _candidate(kind, label, quote, **kw):
    return {"kind": kind, "label": label, "definition": f"what {label} is", "quote": quote, **kw}


async def test_PROPOSE_READS_EVERY_UNIT_AND_KEEPS_EACH_CANDIDATES_UNIT() -> None:
    fake = FakeStructured({"Proposals": [
        {"candidates": [_candidate("class", "Lot", "Lot 1"),
                        _candidate("datatype_property", "award criterion", "Award criterion", domain="Lot")]},
        {"candidates": [_candidate("class", "Framework agreement", "framework agreement")]}]})
    found = await propose_terms(UNITS, model="m-propose", structured=fake)
    assert [(c.unit_index, c.label) for c in found] == [(0, "Lot"), (0, "award criterion"), (1, "Framework agreement")]
    assert found[1].domain == "Lot" and {m for m, _, _ in fake.prompts} == {"m-propose"}
    assert "road resurfacing works" in fake.prompts[0][2], "the unit's text is in its prompt"


async def test_A_UNIT_WHOSE_PROPOSAL_FAILS_YIELDS_NOTHING_AND_THE_OTHERS_STILL_COUNT() -> None:
    fake = FakeStructured({"Proposals": [RuntimeError("model down"),
                                         {"candidates": [_candidate("class", "Framework agreement", "framework")]}]})
    found = await propose_terms(UNITS, model="m", structured=fake)
    assert [c.label for c in found] == ["Framework agreement"]


def _proposed(*candidates):
    from rag_wright.contracts.ontology_derivation import CandidateTerm

    return [CandidateTerm(unit_index=0, **c) for c in candidates]


def test_GROUND_KEEPS_A_QUOTED_CANDIDATE_WITH_ITS_SPAN_AND_DROPS_AN_UNQUOTED_ONE() -> None:
    kept, dropped = ground_terms(_proposed(_candidate("class", "Lot", "lot 1"),                # case differs
                                           _candidate("class", "Bid bond", "a bid bond of 5%"),  # not in the text
                                           _candidate("class", "Price", "lowest   price")),       # spacing differs
                                 UNITS)
    assert [(c.label, c.evidence.span_id) for c in kept] == [("Lot", "doc0#c0#0"), ("Price", "doc0#c0#1")]
    assert kept[0].evidence.unit_id == "0" and kept[0].evidence.quote == "lot 1"
    assert [(d.candidate.label, d.reason) for d in dropped] == [("Bid bond", "quote_not_in_unit")]


def test_A_QUOTE_ACROSS_TWO_SPANS_CITES_THE_SPAN_IT_STARTS_IN() -> None:
    kept, _ = ground_terms(_proposed(_candidate("class", "Works", "resurfacing works. Award")), UNITS)
    assert kept[0].evidence.span_id == "doc0#c0#0"


def test_AN_EMPTY_QUOTE_IS_NOT_A_QUOTE() -> None:
    kept, dropped = ground_terms(_proposed(_candidate("class", "Lot", "   ")), UNITS)
    assert kept == [] and dropped[0].reason == "quote_not_in_unit"


def test_A_MISSING_CANDIDATES_BLOCK_IS_RE_ASKED_BUT_AN_EMPTY_ONE_MEANS_NO_TERMS() -> None:
    import pytest
    from pydantic import ValidationError

    from rag_wright.models.tag_structured import parse_tagged
    from rag_wright.ontology.derivation import Proposals

    with pytest.raises(ValidationError):
        parse_tagged("", Proposals)
    assert parse_tagged("<candidates>\n</candidates>", Proposals).candidates == []


def test_A_QUOTE_STARTING_ON_A_SPANS_FIRST_CHARACTER_CITES_THAT_SPAN() -> None:
    kept, _ = ground_terms(_proposed(_candidate("class", "Award criterion", "Award criterion")), UNITS)
    assert kept[0].evidence.span_id == "doc0#c0#1"
