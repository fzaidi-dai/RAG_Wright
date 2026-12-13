# Deriving and augmenting a pack from your documents

No pack covers everything your documents say. The `ontology_registry_derivation` capability reads a corpus (and,
optionally, a database schema) and **proposes** the classes, properties and values your pack does not have yet, each
with the verbatim quote it rests on. It never edits your pack: it returns a proposal, the review items a person
decides, and an additions `.ttl` that loads as a pack of its own (ADR-0163).

The worked example is `examples/ontology_derivation.py`; it runs on the quickstart's pack and reports. For a coding
agent, the `deriving-an-ontology` skill holds the how-to, how to measure it on your domain and the measured dead ends.

## 1. Run it

Register the capability and the decision model it uses, then invoke it by name over a workspace:

```python
from rag_wright.api import (OntologyProposal, ainvoke_subgraph, engine_capabilities, open_workspace,
                            register_capability)

for slug in ("jev_decision", "ontology_registry_derivation"):
    register_capability(next(c for c in engine_capabilities() if c.slug == slug))
ws = open_workspace(config, corpus="my_corpus")
out = await ainvoke_subgraph("ontology_registry_derivation", {
    "namespace": "https://example.org/my-domain/derived#",   # where new terms are minted; never your pack's
    "seed": ["my_pack.ttl"],                                  # read, never written; empty derives from nothing
    "units": [u.model_dump() for u in units],                 # your documents' extraction units
    "documents": document_ids,                                # the document each unit is from
    "ddl": schema_sql, "dialect": "postgres",                 # optional: a schema, imported without a model
    "okf": "path/to/bundle",                                  # optional: an OKF bundle, its concepts read as units
}, resources=ws)
proposal = OntologyProposal.model_validate(out["proposal"])
```

The input is a `DerivationRequest` (published as the capability's input contract, so an MCP call is checked against
it). The stages, in order:

| Stage | What it does |
|---|---|
| Propose | a model reads each unit (with the seed terms nearest to it) and names the terms it uses, each with a verbatim quote |
| Ground | a term whose quote is not in its unit is dropped; the span the quote is in is its evidence |
| Consolidate | one term per concept across the corpus, with its support |
| Judge | the decision model keeps a term, demotes it to a value, or rejects it (kept for review, never dropped) |
| Link | each term against the seed: covered (a synonym of a seed term), uncertain (for review), or new, placed under its seed parent |
| Emit | the proposal, its review items and the additions `.ttl` |

An OKF bundle (the Open Knowledge Format: a directory of markdown concepts, each with YAML frontmatter) is read as
further units: one per concept (a concept over 2,000 characters, one per part of its paragraphs, each led by its
title; a paragraph over that, such as a markdown table, split at its lines), its document `okf:<concept path>`, so each
term's evidence cites the concept and paragraph it is quoted from. Each concept's `type` is a class, declared without a
model and kept unjudged as a schema's terms are; its evidence is the quote `type: <type>` in each concept carrying it.
A concept's `# Schema` table (columns named with their type, or a list of `` `column`: description `` items) is read
through the DDL import, also without a model: the concept a class named after its file, under its `type`, and each
column a property with its type's XSD range, a column whose row links another concept an object property. A nested
record (a `RECORD` row, or the prefix of a dotted field such as `device.web_info.browser`) is a class named by its table
and path (`Events device web info`; two tables' records of one name are one class only if Consolidate's judge says
so), its fields its properties, and its own field an object property ranging over it. Each term cites
its row. A declared term (a type, a schema's) keeps its label and kind when wordings read from the text merge into it;
those stay its alternative labels. What the bundle leaves out is a source issue for its owner, cited where it is:
a record with no fields listed, a column with no type the reader knows, a schema row linking a concept not in the
bundle, frontmatter that does not parse.
`index.md` and `log.md` are listings, not concepts, and are not read; code blocks are read as text.

A schema's tables become classes, its columns attributes (typed as declared), its foreign keys relations and its
closed lists (`CHECK ... IN`, `ENUM`) value sets; they join at Link. A `pg_dump --schema-only` script imports as
written. For a live PostgreSQL database (`rag-wright[postgres]`), `postgres_ddl(conninfo)` reads its catalog as that
script, and `infer_postgres(conninfo)` returns, as `ALTER TABLE` statements with their evidence, the foreign keys and
closed lists its data shows but it does not declare (the decision model chooses only where a column's name does not
say which table it points to: a few calls a database); review them, then pass both as `ddl`:

```python
from rag_wright.api import infer_postgres, postgres_ddl

inferred = await infer_postgres(conninfo)  # read-only, 1,000 rows a column; review each statement and its evidence
schema_sql = postgres_ddl(conninfo) + "\n" + "\n".join(inferred)
```

Propose uses the workspace's structured-reasoning model unless the request names `model`; the matcher, Judge and
placement use the decision model (`jev_decision`), so set its key as the decision-model guide says.

## 2. Review it

`out["review"]` lists what a person decides (`review_items(proposal)` gives the same): every new term (until a run
sets confidence), each uncertain, rejected and conflicting term, every proposed store property, and each source issue
(accept keeps it, reject dismisses it). Record each
decision as a `ReviewDecision` (accept, optionally with a new parent, kind, or store name and type; reject; or
synonym of a seed term, with free-text directions) and apply them:

```python
from rag_wright.api import ReviewDecision, apply_decisions, emit_additions

reviewed = apply_decisions(proposal, decisions)   # a copy; the decisions are kept on it as labelled data
Path("additions.ttl").write_text(emit_additions(reviewed))
```

The review screen is yours; the engine gives the items and applies the decisions.

## 3. Use the additions

The additions file holds OWL classes and properties and SKOS values under your namespace, each with its evidence
and confidence (`eng:evidence`, `eng:confidence`); each covered wording as a `skos:altLabel` on its seed term; and a
store vertex type (`eng:KgVertexType`) for each new class, with a key, its attributes and its edges. It loads as a
pack (`rag_wright.pack_sdk.load_kg_schema`). `EngineConfig(pack=...)` takes one file, so merge the additions you accept
into your pack (a Turtle merge: both files' triples in one graph), then open the workspace with it. Store property types are `STRING` until a reviewer sets them.

Measured quality, on a procurement ontology with a third of it held out, is in the workstream's plan
(`docs/specs/ontology-registry-derivation/plan.md`).

## 4. Flag new terms while you ingest

A pack keeps falling behind the documents a product ingests. Pass a flagger to `build_ingestion` and each document's
units are checked against your pack as they are ingested; every new or uncertain term goes into a review queue in the
workspace's store, with its quotes and the chunks they are in:

```python
from rag_wright.api import build_ingestion, ontology_flagger, set_flag_status, term_flags

pipeline = build_ingestion(extract_unit, units_hook=ontology_flagger(["my_pack.ttl"]))
await pipeline.aingest(ws, paths)
queue = term_flags(ws)                         # pending entries, the most documents first
set_flag_status(ws, queue[0].key, "rejected")  # a rejected term is never flagged again
```

A term seen in several documents is one entry, with each document and quote added. A term your product's resolver
cannot place, or one an agent notices, joins the same queue through `flag_terms` (`source="unresolved"` or
`"agent"`). The flagger uses the same models as the capability. If it fails on a document, that document is
dead-lettered, so a missed flag is never silent.

Decide each entry with `update_term`: accept it (with a parent, or placed by the decision model with your reviewer's
direction), make it a synonym of a term your pack has, or reject it. Each decision is stored as a numbered delta in
the workspace, checked to load with your pack first; the spans citing the term are tagged with it (`Span.terms`);
`term_additions(ws, seed=...)` gives every delta as one `.ttl` to merge into your pack:

```python
from rag_wright.api import ReviewDecision, term_additions, update_term

await update_term(ws, ReviewDecision(id=queue[0].key, action="accept", direction="a kind of cable work"),
                  seed=["my_pack.ttl"], namespace="https://example.org/my-domain/derived#")
Path("additions.ttl").write_text(term_additions(ws, seed=["my_pack.ttl"]))
```

When your pack changes, a decision can lose a term it relied on (its parent, value set, domain or range, or the term a
synonym joined). `term_deltas(ws, seed=...)` lists each decision's `relies_on` and, against the pack you pass, the
ones it no longer has (`incompatible`); a decision built on an incompatible one's term is incompatible too.
`term_additions` leaves those out with a warning, and `update_term` never builds on them, so nothing points at a term
the pack dropped; decide those entries again.

An agent works the same queue through three capabilities, by name or over MCP: `ontology_flags` lists it,
`ontology_flag` adds a term your resolver could not place, and `ontology_term_update` applies one decision. Register
them from `engine_capabilities()`; what the agent may decide on its own is your product's policy.

Your users' questions feed the same queue. `question_coverage` reads a question's terms (one structured call), matches
them against the pack and the decisions applied so far, flags each the pack lacks (`source="unresolved"`, the question
as its quote) and returns the share covered; the capability `ontology_question_coverage` does the same by name.

```python
from rag_wright.api import question_coverage

out = await question_coverage(ws, "Which lots include culverts?", seed=["my_pack.ttl"])
out.coverage, out.uncovered   # e.g. 0.5, ['Culvert construction work']
```

Only an exact match (the same words, lemmatised) counts as covered: a question has no definitions to judge a
paraphrase by, so a term the judge alone matched to a pack term is queued as uncertain with that term as its first
candidate, for the reviewer to make a synonym or a new term.
