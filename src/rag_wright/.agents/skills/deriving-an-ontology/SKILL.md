---
name: deriving-an-ontology
description: How to derive or augment a domain's ontology pack from its documents (and from a database schema) with the engine's `ontology_registry_derivation` capability - when to use it, the request (units, seed `.ttl`, DDL, an OKF bundle, namespace), what each stage decides and why it decides that way, reviewing the proposal and using the additions, measuring it on your own domain (hold-out, the gate metrics, the placement benchmark, a termhood sample), and the measured dead ends and known limits. Load before deriving a pack, augmenting one from new documents, importing a schema into one, tuning or evaluating the derivation, or building the review loop around it.
---

# Deriving and augmenting an ontology

No pack reaches full recall. `ontology_registry_derivation` reads a corpus (and optionally a SQL schema) and
**proposes** additions to a read-only seed pack: new classes, properties and values, each with the verbatim quote it
rests on, the seed terms they are synonyms of, and a store vertex type per new class. It never edits the pack
(ADR-0163): a person reviews, then the reviewed additions are merged.

**Every number here is from one domain** (public procurement: the ePO ontology, CPV division 45, 60 TED notices) and
is a direction, never a target. Re-measure on your own data. The measurements and dead ends are in
[resources/measurements.md](resources/measurements.md). These paths are in the engine repository: the design,
plan and results (ADR-0163, `docs/specs/ontology-registry-derivation/plan.md`), the gold set
(`tests/ontology_derivation/gold/`) and the user guide (`docs/domain-adaptation/ontology-derivation.md`).

## 1. When to use it

| Case | Request |
|---|---|
| Derive a pack from nothing | `seed=[]` (every term is new) |
| Augment your pack from documents | `seed=[your pack .ttl files]` |
| Bring in a database schema | `ddl=...` (no model: tables, typed columns, foreign keys, closed lists; a `pg_dump --schema-only` script reads as written); with or without units |
| Bring in an OKF bundle (curated markdown concepts with YAML frontmatter) | `okf="path/to/bundle"`: each concept read as a unit (a large one split at paragraphs, a paragraph over the budget at its lines, at most 2,000 characters a unit, each part led by the title), cited as `okf:<concept path>#c<part>#<paragraph>`; each concept's `type` a class without a model, kept unjudged as a schema's terms are, citing the concepts carrying it by the quote `type: <type>`; each `# Schema` table (or list of `` `column`: `` items) a class with a property per column through the DDL import (its XSD type map; a column linking another concept an object property; a nested record, a `RECORD` row or the prefix of a dotted field, a class of its own named by its table and path (`Events privacy info`), its fields its properties and its own field a relation to it), each cited to its row; what the bundle leaves out (a record with no fields, a column with no known type, a link to a missing concept, broken frontmatter) a source issue in `proposal.source_issues` and a `source_issue` review item for its owner; a declared term keeps its label and kind when the text's wordings merge into it; `index.md` and `log.md` skipped; with or without other units |
| Bring in a live PostgreSQL database | `ddl=postgres_ddl(conninfo)` (`rag-wright[postgres]`), plus, once you have reviewed them, the statements `infer_postgres(conninfo)` returns for the foreign keys and closed lists only the data shows (section 3); the connection stays with you |
| Improve the pack while the product runs | `build_ingestion(units_hook=ontology_flagger(seed))` flags new and uncertain terms into the workspace's review queue; `update_term` applies a reviewer's decision as a numbered delta; both are agent tools (section 6) |

Use it to find what the pack misses, not to author the pack's constraints: it proposes no SHACL.

## 2. Run it

Register it with the decision model it uses, then invoke it by name (a `subgraph`):

```python
from rag_wright.api import OntologyProposal, ainvoke_subgraph, engine_capabilities, register_capability

for slug in ("jev_decision", "ontology_registry_derivation"):
    register_capability(next(c for c in engine_capabilities() if c.slug == slug))
out = await ainvoke_subgraph("ontology_registry_derivation", {
    "namespace": "https://example.org/my-domain/derived#",  # never your pack's namespace
    "seed": ["my_pack.ttl"], "units": [u.model_dump() for u in units], "documents": document_ids,
    "ddl": schema_sql, "dialect": "postgres"}, resources=ws)
proposal = OntologyProposal.model_validate(out["proposal"])   # out also has "additions" (.ttl) and "review"
```

- **Units** are your ingestion units (`Unit`, from `build_ingestion`'s grouping or your own): one coherent passage
  each, its spans tiling its text. `documents` gives each unit's document (support counts documents, not units).
- **Models:** Propose uses the workspace's structured-reasoning model (`EngineConfig.models`) unless the request
  names `model`; Consolidate, Judge, Link and placement use the decision model (`jev_decision`, reached with
  `OPENROUTER_API_KEY`). The matcher's embedder is the workspace's.
- **Cost:** about one Propose call per unit and three or four decision-model calls per consolidated term (cents per
  hundred units on hosted models). Count before a large run: units x 1, plus terms x 4.
- **The seed** is every labelled OWL class and property and SKOS concept in the files you pass. A pack that declares
  only `eng:` store types has no seed terms, so everything is derived.

## 3. What each stage decides, and why

| Stage | Decides | How, and why that way |
|---|---|---|
| Propose | the terms a unit names | a model, each term with a verbatim quote; it is shown a **term sheet** of the seed terms nearest the unit (with parents and siblings), so it reuses seed labels and names new terms the way their siblings are named. Without the sheet most misses were naming conventions. |
| Ground | the evidence | **no model**: the quote must be in its unit (case and whitespace ignored); the span it starts in is the evidence; otherwise the candidate is dropped (`quote_not_in_unit`). A second model judging quotes was inconsistent between runs. |
| Consolidate | one term per concept | equal lemma keys first, then embeddings find candidates and the decision model says `same`; a schema's terms merge here with the same terms read from text. Classes and values are one family (a proposer's class-or-value choice is unreliable). |
| Judge | keep, demote to a value, or reject (kept for review) | model-free flags (a digit, four or more words, a seed label with a word more) are **shown** to the decision model, never a verdict; three literal yes/no questions (a generic word? a sentence fragment? a value of an attribute?) are combined in code: demote first, then reject. A schema's terms are not judged. |
| Link | covered, uncertain or new | the matcher against the seed (each seed term described with its parent); `same` above the cut is covered (a synonym), `same` below it is uncertain. |
| Place | a new class's or value's seed parent | a decision-model **choice among seed candidates** (the nearest, the judge's broader, the votes, each one's parent), each shown with its parent chain and children, a candidate under another candidate marked as its narrower kind, and "a peer is not a parent". A candidate whose label is the term's words and more (and joins no kinds with "and", "or" or a comma) is a narrower kind and never offered. The ranked candidates are kept. |
| Emit | the additions and the store schema | OWL and SKOS under your namespace with evidence and confidence; covered wordings as `skos:altLabel` on seed terms; a vertex type per new class (`<name>_id` key, an edge per relation from it, each attribute typed as the schema declares it: its XSD datatype in `rdfs:range` and the store type it maps to; STRING where nothing is declared or tables declare different types). |
| Infer (`infer_postgres`) | the keys and closed lists a database does not declare | a bounded sample (1,000 rows a column, read-only, a statement timeout). A reference: a column whose sampled distinct values a table's key holds (at least 0.9), confirmed by a join returning a row. **No model** where its name settles it: its head word names the table (`manager_staff_id` names `staff`, `rental_duration` does not name `rental`), the one named of several; values all under three characters (small numbers, flags) or a label column's text are in any key, so for them only the name counts. Where several keys hold its values and its name names none (a role: `support_rep_id`, `reports_to`), the **decision model chooses** among those tables or none, shown the column, its table's other columns, its values and, for each table, the row its first value names there; kept at 0.7 or above. A closed list: a text column with at most 25 distinct values over ten times as many rows (so a small table's columns are not lists). Each comes back as an `ALTER TABLE` statement with its evidence as a comment, for review before it goes into `ddl`. |

## 4. Review, then use the additions

`out["review"]` (or `review_items(proposal)`) is what a person decides: every new term (until a run sets
confidence), each uncertain, rejected and conflicting term, every store property name and type, and each source
issue (what an OKF bundle leaves out, for its owner: accept keeps it, reject dismisses it). Record each as a
`ReviewDecision` (accept, optionally with a new parent, kind, store name or type; reject; synonym of a seed term; a
free-text direction) and apply them:

```python
from rag_wright.api import apply_decisions, emit_additions

reviewed = apply_decisions(proposal, decisions)   # a copy; decisions kept on it as labelled data
additions_ttl = emit_additions(reviewed)          # loads as a pack: rag_wright.pack_sdk.load_kg_schema
```

- `EngineConfig(pack=...)` takes one file: merge the accepted additions into your pack (both graphs' triples in one
  file), then open the workspace with it.
- Keep the decisions: they are your gold for the next measurement and for tuning thresholds.
- Store types are STRING until a reviewer sets them; nothing in a corpus says a column's type reliably.

## 5. Measure it on your domain

Measure before you trust it, and again after any change (the evaluation is in `rag_wright.evals.ontology`):

1. **Hold out part of your pack** (`build_ontology_gold(graph, corpus_texts, hold_out=1/3)`): only terms your text
   names count; a third of each kind is held out by a salted hash, and the rest is the seed.
2. **Run against that seed** and score with `score_ontology_proposal(gold, proposal, matches=...)`, matching with a
   ruler matcher (`match_proposal`). The gate: recall of held-out terms (exact or factored), not-a-duplicate rate,
   attachment (parents, domains and ranges), seed untouched, schema valid. Read the diagnostics too: misses by kind,
   `parent_misses` (too general, too specific, sibling, elsewhere), graded attachment, top-3.
3. **Placement alone** at a steady n: leave seed terms out one at a time and place them back (no Propose); report
   exact, top-3 and graded. A gate run scores only a handful of parents, so one parent is a large swing.
4. **Termhood alone**: label a sample of proposed terms keep, reject, demote or generalise, and score Judge's actions
   on it.
5. **Confirm on fresh data with the code frozen**: a new sample, a second hold-out salt, a repeat run for the noise
   floor (the decision model flips about 3% of answers). Bars tuned on one sample are optimistic.

## 6. Building the review loop

A product improves its pack in use (ADR-0163 decision 6): flag uncovered terms during ingestion into a queue (merged
across documents, rejections remembered), let a reviewer decide them, apply each decision as a versioned additions
delta, and re-tag the chunks that cite the term. The review screen and the agent's policy are the product's.

The flag hook and the queue (in `rag_wright.api`):

```python
from rag_wright.api import build_ingestion, ontology_flagger, set_flag_status, term_flags

pipeline = build_ingestion(extract_unit, units_hook=ontology_flagger(["my_pack.ttl"]))
report = await pipeline.aingest(ws, paths)
for flag in term_flags(ws):                      # pending entries, most documents first
    print(flag.kind, flag.label, flag.documents, flag.parent_candidates, flag.evidence[0].chunk_id)
set_flag_status(ws, flag.key, "rejected")        # never flagged again
```

- **The hook** runs Propose, Ground, Consolidate and Link on each document's units against the pack (read, never
  written) and flags every new term and every uncertain one (`uncertain=True`), each with its quotes, the chunk each
  quote is in, and its ranked seed parents. About one Propose call per unit and a few decision-model calls per term.
  A hook error fails that document's ingest (dead-lettered, never silent).
- **The queue** is one `OntologyFlag` vertex per term in the workspace's store, keyed by family and lemma key. A new
  flag joins its pending entry (equal key, or the matcher's `same`), adding documents, quotes (ten kept) and
  wordings; support is the number of documents. A rejected or accepted entry takes no more flags.
- **Other sources:** a mention your resolver cannot place, or a term an agent notices, goes in with
  `flag_terms(ws, [TermFlag(..., source="unresolved")])` (or `"agent"`).
- Measured on 3 procurement notices outside the gold: 21 entries, all cited, none a seed label; see the plan's OD-13 row.

Deciding an entry (`update_term`, one term at a time):

```python
from rag_wright.api import ReviewDecision, term_additions, update_term

delta = await update_term(ws, ReviewDecision(id=flag.key, action="accept", direction="a kind of cable work"),
                          seed=["my_pack.ttl"], namespace="https://example.org/my-domain/derived#")
Path("additions.ttl").write_text(term_additions(ws, seed=["my_pack.ttl"]))  # every delta still valid
```

- **accept** mints the term in your namespace with the decision's parent and kind; given no parent, a class or value
  is placed by the decision model (one call), shown the reviewer's `direction`. A label the pack (or an earlier
  delta) already has is refused: decide it as a synonym.
- **synonym** (`seed_term`) adds the entry's wordings as `skos:altLabel`s of that term; **reject** adds nothing.
- The pack is your seed files plus every earlier delta; the additions must load with it as a pack before anything is
  written. Each decision is then an `OntologyDelta` (numbered; `term_deltas` lists them), the spans citing the term
  carry its id in `Span.terms` (the entry's quotes and every span naming one of its wordings as whole words), and the
  entry keeps the decision: your labelled data.
- **Drift.** A delta relies on pack terms (parent, value set, domain, range, a synonym's term: `TermDelta.relies_on`,
  read from its additions). When the pack drops one, `term_deltas(ws, seed=...)` marks it `incompatible`, and every
  delta built on its term too; `term_additions` and `update_term` leave them out (with a warning) until decided again.

**Agent tools.** The loop is three capabilities an agent calls by name (`ainvoke_subgraph`) or over MCP
(`build_catalog_mcp`), each with a checked input contract: `ontology_flags` (`FlagsRequest`: the queue by status),
`ontology_flag` (`FlagRequest`: terms a resolver could not place or an agent noticed) and `ontology_term_update`
(`TermUpdateRequest`: one decision, applied as above). Register them from `engine_capabilities()`. Apply decisions one
at a time (each delta is numbered after the last). The review screen and what the agent may accept are yours.

**Questions into the queue.** `question_coverage(ws, question, seed=...)` (capability `ontology_question_coverage`,
`CoverageRequest`) flags the terms a user's question names that the pack lacks and returns the share covered: what
users ask about and the pack does not name. A question is read differently from a document: its own Propose
instruction (whole phrases, no bare verbs), no term sheet (it renamed question terms to near pack labels), and only an
exact key match covers (the judge, given a bare wording, called siblings the same); a judged match is queued as
uncertain with its pack term as first candidate.

- A queue entry is labelled by its most often flagged wording; a reviewer should read all its wordings.
- Measured (60 procurement notices, a reviewer simulated from the gold): the queue held 0.61 of the held-out terms by
  the batch gate's rule, against 0.58 for one batch derivation; both miss the same terms.

## 7. Known limits

- Recall is partial: in the measured domain about half the held-out terms were found; most misses are values whose
  names compose seed parts ("<object> construction work").
- Rejection catches generic words and sentence fragments only; out-of-scope terms that look like real terms ("Human
  Remains", "Prepared Site") need the domain's scope (competency questions, or review).
- Generalising a term ("Heritage Glasshouse" to "Glasshouse") is left to review.
- The matcher sometimes merges wrongly across kinds (a schema's `has tender` with the seed's `specifies Tenderer`);
  review the covered list.
- A merged term takes its kind and label from its most frequent wording.
- No SHACL, no confidence yet; attributes read from text are stored as STRING (a schema's are typed as declared).
- A unit is bounded by Propose's reply (2,048 output tokens): a term-dense text of about 9.5 KB (an OKF table's
  full schema) overran it, and a reply that does not parse yields no term for that unit, with only a logged warning.
  OKF concepts are split for this (a markdown table is one paragraph, so it is split at its lines); size the units
  you pass yourself the same way.
- An OKF concept's links outside its `# Schema` rows are read as text only. What a bundle does not say cannot be
  derived: a column with no type the reader knows keeps an open range and a record with no fields listed
  (`app_info` in `ga4`) is a class with no properties; each is a source issue for the bundle's owner to fix.
