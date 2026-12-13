"""OD-19a (FR-C.8, ADR-0163): an OKF bundle (Open Knowledge Format: a directory of markdown concepts, each with YAML
frontmatter) read into the derivation's units: one unit per concept, its document the concept's id, so every
proposed term's evidence cites the concept file and paragraph it is quoted from. Hermetic: a bundle written under `tmp_path` and
the capability tests' fake proposer, embedder, judge and decision model."""

from __future__ import annotations

import pytest

from rag_wright.contracts.ontology_derivation import DerivationRequest, OntologyProposal
from rag_wright.ontology.okf_import import bundle_units, read_bundle, schema_terms, type_terms
from rag_wright.subgraphs.ontology_registry_derivation import production_ontology_registry_derivation
from tests.ontology_derivation.test_derivation_capability import NS, _decide, _embed, _judge, _structured, _unit

SURVEY = """---
type: Procedure
title: Site survey
description: How a site is surveyed before work starts.
tags: [survey]
timestamp: 2026-05-28T14:30:00Z
extra_key: kept
---

# Steps

The survey logs each borehole.

See the [missing page](/nowhere.md).
"""


def _bundle(tmp_path):
    root = tmp_path / "bundle"
    (root / "procedures").mkdir(parents=True)
    (root / "procedures" / "site_survey.md").write_text(SURVEY)
    (root / "index.md").write_text("# Procedures\n\n* [Site survey](procedures/site_survey.md) - surveying\n")
    (root / "procedures" / "index.md").write_text("* [Site survey](site_survey.md)\n")
    (root / "log.md").write_text("2026-05-28: each trial pit added\n")
    (root / "notes.md").write_text("No frontmatter here: the crew logs each trial pit.\n")
    return root


def test_EACH_CONCEPT_IS_READ_AND_INDEX_AND_LOG_FILES_ARE_NOT(tmp_path) -> None:
    concepts = {c.id: c for c in read_bundle(_bundle(tmp_path))}
    assert set(concepts) == {"procedures/site_survey", "notes"}
    survey = concepts["procedures/site_survey"]
    assert (survey.type, survey.title, survey.description) == (
        "Procedure", "Site survey", "How a site is surveyed before work starts.")
    assert survey.frontmatter["extra_key"] == "kept" and survey.body.startswith("# Steps")
    assert concepts["notes"].type is None and concepts["notes"].title == "notes", "no frontmatter: best effort"


def test_A_CONCEPT_IS_ONE_UNIT_WHOSE_SPANS_TILE_ITS_TEXT_AND_WHOSE_DOCUMENT_IS_ITS_ID(tmp_path) -> None:
    units, documents = bundle_units(read_bundle(_bundle(tmp_path)), start=5)
    assert [u.index for u in units] == [5, 6] and documents == ["okf:notes", "okf:procedures/site_survey"]
    survey = units[1]
    assert survey.text.startswith("Site survey\n\nHow a site is surveyed") and "each borehole" in survey.text
    assert "".join(s.text for s in survey.spans) == survey.text
    assert all(survey.text[s.start:s.end] == s.text for s in survey.spans)
    assert survey.spans[0].span_id == "okf:procedures/site_survey#c0#0"


def test_A_BUNDLE_THAT_IS_NOT_A_DIRECTORY_IS_REFUSED(tmp_path) -> None:
    with pytest.raises(ValueError, match="not a directory"):
        read_bundle(tmp_path / "missing")


def test_MALFORMED_FRONTMATTER_IS_READ_AS_BODY_NOT_DROPPED(tmp_path) -> None:
    root = tmp_path / "b"
    root.mkdir()
    (root / "bad.md").write_text("---\ntype: [unclosed\n---\nThe crew logs each trial pit.\n")
    (concept,) = read_bundle(root)
    assert concept.type is None and "each trial pit" in concept.body


async def test_THE_PIPELINE_DERIVES_FROM_A_BUNDLE_WITH_ITS_CONCEPTS_AS_EVIDENCE(tmp_path) -> None:
    graph = production_ontology_registry_derivation(embed=_embed, judge=_judge, decide=_decide,
                                                     structured=_structured, model="m")
    out = await graph.ainvoke({"request": DerivationRequest(
        namespace=NS, okf=str(_bundle(tmp_path)), units=[_unit(0, "Nothing here.")])})
    new = {t.label: t for t in OntologyProposal.model_validate(out["proposal"]).new_terms}
    (borehole,) = new["Borehole"].evidence
    assert borehole.span_id == "okf:procedures/site_survey#c0#3" and borehole.quote == "each borehole"
    assert [e.span_id for t in new.values() for e in t.evidence if "trial pit" in e.quote] == ["okf:notes#c0#1"], \
        "the paragraph in notes.md, never log.md"


def test_A_LARGE_CONCEPT_IS_SPLIT_AT_PARAGRAPHS_INTO_UNITS_OF_ONE_DOCUMENT(tmp_path) -> None:
    """OD-19a live: the 9.5 KB `events_` schema of the ga4 sample, as one unit, overran Propose's output and yielded
    no term at all."""
    root = tmp_path / "b"
    root.mkdir()
    paragraphs = [f"Field number {i} records the {i}th value of an event." + " Detail." * 20 for i in range(12)]
    (root / "events.md").write_text("---\ntype: Table\ntitle: Events\n---\n\n" + "\n\n".join(paragraphs) + "\n")
    units, documents = bundle_units(read_bundle(root), budget=600)
    assert len(units) > 1 and set(documents) == {"okf:events"} and [u.index for u in units] == list(range(len(units)))
    assert all(u.spans[0].text.startswith("Events") for u in units), "each part keeps the concept's title"
    assert all(len(u.text) <= 600 + len(paragraphs[0]) for u in units)
    assert [u.spans[0].parent_chunk_id for u in units] == [f"okf:events#c{k}" for k in range(len(units))]
    body = [s.text.strip() for u in units for s in u.spans[1:]]
    assert body == paragraphs, "every paragraph once, in order"


def _typed_bundle(tmp_path):
    root = _bundle(tmp_path)
    (root / "procedures" / "backfill.md").write_text("---\ntype: Procedure\ntitle: Backfill\n---\n\nPits are backfilled.\n")
    (root / "rig.md").write_text("---\ntype: Equipment\n---\n\nThe rig drills.\n")
    return root


def test_EACH_CONCEPTS_TYPE_IS_A_CLASS_CANDIDATE_CITED_TO_THAT_CONCEPT(tmp_path) -> None:
    """OD-19b: no model; a concept with no `type` gives none."""
    concepts = read_bundle(_typed_bundle(tmp_path))
    units, documents = bundle_units(concepts)
    first = {d: u.index for u, d in reversed(list(zip(units, documents)))}
    candidates = type_terms(concepts, units, documents)
    assert sorted((c.kind, c.label, documents[c.unit_index]) for c in candidates) == [
        ("class", "Equipment", "okf:rig"), ("class", "Procedure", "okf:procedures/backfill"),
        ("class", "Procedure", "okf:procedures/site_survey")]
    for c in candidates:
        assert c.unit_index == first[documents[c.unit_index]], "the concept's first unit"
        assert c.evidence.unit_id == str(c.unit_index) and c.evidence.quote == c.quote == f"type: {c.label}"


async def test_A_TYPE_IS_KEPT_UNJUDGED_AS_A_CLASS_SUPPORTED_BY_THE_CONCEPTS_CARRYING_IT(tmp_path) -> None:
    asked: list[str] = []

    async def decide(state, questions):
        asked.append(str(state))
        return await _decide(state, questions)

    graph = production_ontology_registry_derivation(embed=_embed, judge=_judge, decide=decide,
                                                     structured=_structured, model="m")
    out = await graph.ainvoke({"request": DerivationRequest(namespace=NS, okf=str(_typed_bundle(tmp_path)))})
    new = {t.label: t for t in OntologyProposal.model_validate(out["proposal"]).new_terms}
    procedure = new["Procedure"]
    assert procedure.kind == "class" and len({e.unit_id for e in procedure.evidence}) == 2, "two concepts carry it"
    assert {e.quote for e in procedure.evidence} == {"type: Procedure"} and len(new["Equipment"].evidence) == 1
    assert not any("Procedure" in s or "Equipment" in s for s in asked), "a declared type is never judged"


def test_A_PARAGRAPH_OVER_THE_BUDGET_IS_SPLIT_AT_ITS_LINES(tmp_path) -> None:
    """OD-19b live: the ga4 `events_` schema is one 5.4 KB markdown table, a single paragraph, and its unit's Propose
    reply came back without its candidates on every attempt."""
    root = tmp_path / "b"
    root.mkdir()
    rows = [f"| field_{i} | STRING | The {i}th field of an event, recorded as it was sent. |" for i in range(40)]
    (root / "events.md").write_text("---\ntype: Table\ntitle: Events\n---\n\n" + "\n".join(rows) + "\n")
    units, _ = bundle_units(read_bundle(root), budget=600)
    assert len(units) > 1 and all(len(u.text) <= 600 + len("Events\n\n\n") for u in units)
    assert [line for u in units for s in u.spans[1:] for line in s.text.strip().split("\n")] == rows, \
        "every row once, in order"


ORDERS = """---
type: BigQuery Table
title: Customer Orders
description: One row per completed customer order.
---

# Schema

| Column        | Type      | Description                              |
|---------------|-----------|------------------------------------------|
| `order_id`    | STRING    | Globally unique order identifier.        |
| `customer_id` | STRING    | Foreign key into [customers](/tables/customers.md). |
| **total_usd** | NUMERIC(18,4) | Order total in US dollars.           |
| *items.sku*   | STRING    | A nested field.                          |
| `placed_at`   | TIMESTAMP | When the customer submitted the order.   |

# Joins

| Table | Key |
|---|---|
| customers | customer_id |
"""


def _orders(tmp_path):
    root = tmp_path / "b"
    (root / "tables").mkdir(parents=True)
    (root / "tables" / "orders.md").write_text(ORDERS)
    (root / "datasets.md").write_text("---\ntype: Dataset\n---\n\n# Schema\n\n| Table ID | Description |\n|---|---|\n"
                                      "| **[orders](tables/orders.md)** | Orders. |\n")
    return read_bundle(root)


def test_A_SCHEMA_TABLE_IS_A_CLASS_WITH_TYPED_PROPERTIES_EACH_CITED_TO_ITS_ROW(tmp_path) -> None:
    """OD-19c: through the DDL import (its type map), no model; a table without a type column (a dataset's listing)
    and a nested (dotted) field give none; a column linking another concept is an object property."""
    concepts = _orders(tmp_path)
    units, documents = bundle_units(concepts)
    candidates = schema_terms(concepts, units, documents)
    by = {c.label: c for c in candidates}
    assert set(by) == {"Orders", "has order id", "has customer", "has total usd", "has placed at"}
    assert by["Orders"].kind == "class" and by["Orders"].parent == "BigQuery Table"
    assert by["Orders"].definition == "One row per completed customer order."
    assert (by["has total usd"].kind, by["has total usd"].domain, by["has total usd"].range) == (
        "datatype_property", "Orders", "http://www.w3.org/2001/XMLSchema#decimal")
    assert by["has placed at"].range.endswith("#dateTime")
    assert (by["has customer"].kind, by["has customer"].range) == ("object_property", "Customers")
    spans = {s.span_id: s.text for u in units for s in u.spans}
    for c in candidates:
        assert documents[c.unit_index] == "okf:tables/orders" and c.evidence.unit_id == str(c.unit_index)
        assert c.evidence.quote in spans[c.evidence.span_id] and c.quote == c.evidence.quote
    assert by["has total usd"].quote == "| **total_usd** | NUMERIC(18,4) | Order total in US dollars.           |"
    assert by["Orders"].quote == "Customer Orders", "the table's class cites the concept's title"


async def test_SCHEMA_PROPERTIES_ARE_KEPT_UNJUDGED_IN_THE_PIPELINE(tmp_path) -> None:
    asked: list[str] = []

    async def decide(state, questions):
        asked.append(str(state))
        return await _decide(state, questions)

    _orders(tmp_path)
    graph = production_ontology_registry_derivation(embed=_embed, judge=_judge, decide=decide,
                                                     structured=_structured, model="m")
    out = await graph.ainvoke({"request": DerivationRequest(namespace=NS, okf=str(tmp_path / "b"))})
    new = {t.label: t for t in OntologyProposal.model_validate(out["proposal"]).new_terms}
    assert {"Orders", "has total usd", "has customer"} <= set(new)
    assert not any("total usd" in s for s in asked), "a declared property is never judged"


def test_A_SCHEMA_WRITTEN_AS_A_LIST_IS_READ_AS_A_TABLE_IS(tmp_path) -> None:
    """The `stackoverflow` sample writes its schemas as `- `column`: description. (TYPE)`."""
    root = tmp_path / "b"
    root.mkdir()
    (root / "tags.md").write_text("---\ntype: BigQuery Table\n---\n\n# Schema\n\n"
                                  "- `tag_name`: The name of the tag (e.g., 'python'). (STRING)\n"
                                  "- `wiki_post_id`: Joined with [posts](posts.md) table. (INTEGER)\n"
                                  "*   `count`: `INTEGER` (REQUIRED) - How often it is used.\n"
                                  "- `note`: no type given here. (NULLABLE)\n")
    concepts = read_bundle(root)
    units, documents = bundle_units(concepts)
    by = {c.label: c for c in schema_terms(concepts, units, documents)}
    assert set(by) == {"Tags", "has tag name", "has wiki post", "has count", "has note"}
    assert by["has tag name"].range.endswith("#string") and by["has wiki post"].range == "Posts"
    assert by["has count"].range.endswith("#long") and by["has note"].range is None, "no type: the range open"
    assert by["has tag name"].quote == "- `tag_name`: The name of the tag (e.g., 'python'). (STRING)"
