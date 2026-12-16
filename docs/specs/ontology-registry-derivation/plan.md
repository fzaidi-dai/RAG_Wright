# Ontology and registry derivation (`ontology_registry_derivation`)

**Status:** APPROVED 2026-12-10 · **Implements:** SPEC.md FR-C.8 and open question 7 · **Builds on:**
ADR-0045 (tag-parse), ADR-0066 (the ontology is the single source of truth), ADR-0067 (the registry), ADR-0119 (Jev),
ADR-0150 (the engine carries no domain), ADR-0161 (the `agent` kind) · **Decided in:** ADR-0163 (proposed) · **Seed:**
`docs/proposals/ontology-induction.md` (the 2026-10-08 design and the OntoCast desk review)

## Why

A domain's knowledge lives in its pack `.ttl` (ADR-0066), and writing that pack by hand is the slowest step of adapting
the engine to a new domain. Two cases need help:

- **Derive:** a domain with no ready-made ontology (the first target: civil engineering, for answering RFPs).
- **Augment:** a domain that has a pack, and a new corpus holding entities the pack does not cover. Each new entity must
  be judged genuinely new (not a new spelling of a covered term) and attached to the existing ontology correctly.

Deriving is augmenting an empty seed, so there is one pipeline.

## The pipeline

Every stage runs through the capability layer; every term keeps the span it came from.

1. **Propose** (a model, per unit, tag-parse): candidate classes, properties, value sets and relations, each with a
   verbatim quote.
2. **Ground** (deterministic): a proposal whose quote is not in the unit is dropped; the span the quote starts in
   is its provenance. Whether a proposal is a real domain term is Judge's decision (step 5).
3. **Consolidate** (deterministic + embeddings): candidates are clustered across the corpus, resolved and
   disambiguated; support is counted (documents and units).
4. **Link** (new; the augment case): each cluster is matched against the seed pack's labels, alternative labels,
   definitions and property domains, then a typed decision places it:

   | Outcome | Emitted |
   |---|---|
   | already covered | a proposed `skos:altLabel` (or overlay spelling) on the existing term, with evidence; no new term |
   | new, attached | a new term plus each relation to the seed (parent, `rdfs:domain`/`rdfs:range` on existing classes, membership of an existing value set), each relation its own decision with evidence |
   | conflicts with a seed term | a review finding only |
   | uncertain | the review queue |

5. **Judge** (a decision model, batched per cluster): concept or not; class, property or value; closed value set or
   open text; merge near-duplicates or not.
6. **Critique**: deterministic checks first (cycles, label collisions, orphans, missing domain/range), then a critic
   proposing patches, each applied alone and rolled back if it makes the result worse.
7. **Emit** a proposal, never an edit:
   - additions as a `.ttl` under the derivation's own namespace (OWL with domain/range, SKOS schemes, SHACL shapes),
     each term annotated with its evidence spans and confidence; the seed is read-only;
   - **schema proposals** for each accepted term the store must hold: the vertex name, each property's store name and
     ArcadeDB type, a unique index, the edges, each with its reason, in a neutral structure that maps one-to-one onto
     the `eng:` bridge vocabulary (`eng:KgVertexType`, `eng:kgProperty`, `eng:uniqueIndexOn`, `eng:KgStructuralEdge`).
     A product writes these into its own decision documents (for TexWright, new `bridge-mapping.toml` and
     `shape-decisions.toml` entries marked awaiting review); the engine never writes a product's files.
8. **Review**: an export of what needs a person (low confidence, conflicts, every store property name) and an import
   of the decisions, applied to the proposal. The review screen is product work. Decisions are kept as labelled data.

**Without a model:** a deterministic importer turns a database schema (SQL DDL; JSON Schema later) into the same
proposal shape: tables to classes, columns to properties, foreign keys to relations, enumerations and check
constraints to value sets. It feeds the Link stage like any other source.

**The registry half** of FR-C.8 (canonical entities) follows from the ontology through entity resolution (ADR-0067);
it is a later slice, not the first.

## Models (decided 2026-12-10)

- **Propose, Critique (the main model): Qwen.** Either OpenRouter or our own Modal deployment (free credits there; the
  deploy scripts and the `qwen-vllm-modal` skill are the recipe, ADR-0110). Chosen per task, on the spot, with
  discussion: OpenRouter when the pre-flight count and cost are modest, Modal when they are significant.
- **Every decision-model step (Link, Judge): Jev over OpenRouter.**
- **Ground (step 2): no model (decided 2026-12-10, OD-4).** A second model asked whether each verbatim quote supports
  its candidate (DeepSeek V4 Pro and V4.1 Flash, reasoning on and off, 10 notices, about 150 candidates) rejected 0 to
  11, inconsistently between runs; with reasoning off it approved everything. The deterministic quote check stays;
  "is this a real domain term" is Judge's (Jev), where it is labelled and measured. Measuring it also showed a
  reasoning model on the free-text path needs its reasoning set explicitly (issue 0020), so a
  `deepseek/deepseek-v4.1-flash` profile is registered with free-text reasoning off (TexWright runs workers on it).
- All through the model-profile seam; no Gemma default.

## Evaluation (eval first)

**Gold domain: civil engineering procurement**, openly licensed, so the gold set ships in the engine's tests:

| Piece | Role | Licence |
|---|---|---|---|
| eProcurement Ontology (ePO), EU Publications Office | the tender: procedures, lots, award and selection criteria, requirements | EUPL 1.2 (the OP-TED/ePO repository); pinned at v5.2.0: `ePO_core`, `eNotice`, `eAccess` |
| CPV (Common Procurement Vocabulary), division 45 (construction work) | the value sets (work types) | Regulation (EC) No 213/2008, reuse under Commission Decision 2011/833/EU (the SKOS data states no licence of its own); 822 concepts |
| TED (Tenders Electronic Daily) notices under CPV 45 | the corpus, already published as RDF in ePO terms | Commission Decision 2011/833/EU (the EU data portal entry `ted-1`); 60 English notices, Ireland and Malta, 2024 to 2025, 12 per CPV group 451 to 455 |

ifcOWL and BOT (the built asset) are candidates for a second, structural slice; their licences are not checked yet.

**Experiments:**
- **Derive:** an empty seed; recall of the gold terms, precision from a reviewed sample, structure (labels,
  domain/range coverage, hierarchy), fragmentation.
- **Augment:** the seed is the gold with about a third of its classes, properties and CPV branches held out. Scored:
  recall of the held-out terms; the **duplicate rate** (covered terms minted as new); **attachment accuracy** (new
  terms linked to the right parent, domain or range); deletions (must be zero).
- **Schema import:** a public procurement schema (or the TED RDF's shape) into the proposal; exact-match metrics.
- Across all: repeatability across runs, calls, tokens and cost per document.

**The gold as built (OD-2):** the 60 notices support 135 of the 1,707 labelled gold terms (20 classes, 24 properties,
91 CPV work types: a label in the text, or a code a notice is classified under); a third of each kind is held out (45
terms) by a salted hash, and the derivation run is given the rest as its seed. ePO's `_restrictions` modules are in
the gold for their domains and ranges. Proposals are matched to gold terms by the three-step matcher below.

**The matcher (OD-2, `rag_wright.ontology.matching`).** One matcher serves the eval as its ruler and the
Consolidate and Link stages. A single embedding cut was tried first and rejected: BGE-M3 scored true paraphrases 0.63
to 0.93 and wrong pairs up to 0.74, so no cut separates them. Three steps instead, a fuzzy score never deciding alone
(ADR-0013):
1. a lemma key (simplemma, chosen over spaCy for having no language-pack download; a key two terms share decides
   nothing, e.g. "defines Reviewer" / "specifies Reviewer");
2. BGE-M3 ranks candidates by label + definition against the wording's label + description (top 5);
3. Jev judges each candidate's relation (same, broader, narrower, related, unrelated); one `same` at 0.8 or above
   merges, two are ambiguous and merge with neither, everything else goes to review (a `broader` one is a parent).

Measured on the matcher gold: the official eForms-to-ePO mapping's one-hop pairs with the eForms SDK's descriptions,
labelled (a first pass by the model, reviewed by the user) and grown by every probe below into 190 business-term /
ePO-term relations (`tests/ontology_derivation/gold/matcher/`):

| Step / variant | Result |
|---|---|
| key | 13 of 62 `same` pairs (business terms rarely differ from ePO labels by plurals only) |
| BGE-M3 top 5, label only / label + definition / + the wording's description | 0.76 / 0.85 / 0.94 |
| Jev, choose one or none | picks 43 of 53; with the right term removed, a wrong choice 35 of 62 (31 not the same concept) |
| Jev, five relations | merges at 0.8: 30 right, 0 wrong of 78 |
| ... with "a wording naming an attribute is the property recording it" | at 0.8: 48 right, 2 wrong of 78; at 0.7: 58, 3 |
| ... outcomes in reverse order | 86% of answers agree; merges about the same |
| DeepSeek V4 Pro, five relations, same questions (before the attribute rule) | 31 right, 0 wrong; 4 failed parses; 304 s and about $0.30 against Jev's 10 s and $0.01 |
| live gate (`test_ontology_eval_live.py`) | 45 right, 2 wrong of 83 |

Jev is the judge (fast, calibrated, cheap); the cut is 0.8. Measured by `scripts/measure_ontology_matcher.py`.

**Second domain:** TexWright, in its own repo, as real augmentation of its pack (no gold, reviewed by people).

**Baseline (OD-3, decided 2026-12-10): build, not adopt; no full baseline run.** A baseline answers only whether to
build our own or adopt OntoCast, never whether ours is good enough; grounding OntoCast 0.9.3 (Apache-2.0, read from
its source and docs, then a smoke run on 3 notices) answered the first without a score, so the full runs were
dropped. What it showed:

- **It cannot scale out.** It grows one shared ontology document by document: each document extends the head it read
  when it started and saves without re-reading or merging, so documents in parallel fork the ontology ("diverged",
  which no run may extend until a person merges it). Its batch command is sequential for that reason: about one
  notice a minute here (about 5 dependent calls a notice), so 500 documents would take 8 to 9 hours.
- **What we need is not there:** no confidence on terms, provenance at chunk level, corpus induction only (no schema
  import, no relation outcomes, no proposals in the engine's `eng:` vocabulary), eight releases in two months, several
  breaking.
- **What it does well, worth keeping:** a seed is external and never edited (new terms go to an extension ontology
  under the run's own domain, extend-only by construction), each version is the whole ontology with its lineage, and
  a document picks its home ontology from each catalog ontology's `dcterms:description`.
- **Running it against Qwen** needed a local proxy: OntoCast cannot turn Qwen's thinking off (it sends only
  `reasoning_effort`), and thinking on its prompts filled the 16K context and left the answer empty; at temperature 0
  Qwen also sometimes repeated itself to the cap (answers capped at 4,096 tokens). A seed for it needs one ontology
  per file with a fragment-free IRI and a `dcterms:description`; it states domains and ranges as
  `schema:domainIncludes` / `schema:rangeIncludes`.

`scripts/run_ontocast_baseline.py` (inputs, the proxy, the runs, the adapter to an `OntologyProposal`, scoring) stays
for a comparison later. Our design avoids the ceiling: Propose runs per unit concurrently and Consolidate runs once
over the corpus; throughput per document is a diagnostic of every run.

## Tasks

One at a time, each with its approval gate and a live test.

| Id | Task | Verify | Status |
|---|---|---|---|
| OD-1 | Confirm the licences and pin the releases of ePO, CPV and TED; fetch a small, fixed TED notice set (X/N progress) | licences recorded in this plan; the fetch is repeatable | done: `scripts/fetch_ontology_derivation_gold.py`, `tests/ontology_derivation/` |
| OD-2 | The gold set and the eval: the proposal contract, `score_*` for terms, duplicates, attachment and schema proposals; the hold-out split | the eval runs on a hand-made proposal and scores it as expected | done: `rag_wright.contracts.ontology_derivation`, `rag_wright.evals.ontology`, `rag_wright.ontology.matching` |
| OD-3 | OntoCast baseline (pre-flight, approval, then run) | baseline numbers on the OD-2 eval | done: build, not adopt; grounded and smoke-run, full runs dropped (see Baseline) |
| OD-4 | Propose + Ground | hermetic tests; live on 10 notices | done: `rag_wright.ontology.derivation` (Propose; Ground deterministic) |
| OD-5 | Consolidate | hermetic tests; live cluster report | done: `consolidate_terms` (key groups, then the matcher with Jev at 0.8) |
| OD-6 | Link (the augment case) | duplicate rate and attachment accuracy on the hold-out split, live | done: `link_terms`; see "OD-6 results" |
| OD-7 | Judge + Critique; and the gaps OD-6 carried (see "OD-6 results") | live, against the go/no-go bars |
| OD-8 | Emit: additions `.ttl` and schema proposals | the emitted pack loads with `load_kg_schema`; proposals map onto `eng:` declarations |
| OD-8 result | done 2026-12-11: `schema_proposals` (each new class a vertex: a `<name>_id` key with a unique index, a STRING property per new datatype property on it, an edge per new object property from it, each with its reason; values and properties of seed classes get no vertex) and `emit_additions` (OWL and SKOS under the run's namespace with labels, definitions, parents, domain, range, scheme, confidence and evidence; covered wordings as `skos:altLabel` on the seed term; the schema proposals as `eng:` declarations). Live: the 60-notice proposal (235 new terms) emitted 50 vertex types, 2 edge types and 55 properties; a live ArcadeDB workspace opened it as its pack and a record round-tripped. Annotations stay in `eng:` (engine ids and scores; a product may map them to PROV at export). No SHACL yet: no step derives a constraint. | |
| OD-9 | The deterministic schema importer | exact-match eval, no model |
| OD-9 result | done 2026-12-11: `rag_wright.ontology.schema_import.import_ddl` (sqlglot, added to the grounding index): tables to classes (comments as definitions), columns to `has <column>` attributes, foreign keys and join tables to relations, `CHECK ... IN` and `ENUM` types to value sets with their members; single-column primary keys are no term; each term cites its statement. Exact match on a hand-labelled OCDS 1.1 layout (`gold/schema/`, 42 terms): precision and recall 1.00. Live, through Link against the whole ePO + CPV seed (64 Jev calls): 4 covered (Lot, Contract, has legal name right; has tender -> specifies Tenderer wrong), 36 new (Award under Award Decision, Organization under Agent In Role, values under their lists), 2 uncertain. It showed Link keeping only the seed classes of a domain or range that also named new ones; fixed (both kept). | |
| OD-10a | Review export and import (split from OD-10 on 2026-12-11) | a round trip: export, decide, apply, emit, load |
| OD-10a result | done 2026-12-11: `rag_wright.ontology.review`: `review_items` (new terms below `sure` confidence, which is every new term until Link sets one; uncertain, rejected and conflicting terms; every proposed store property) and `apply_decisions` (accept with a parent, kind, store name or type; reject; synonym of a seed term; free-text direction for OD-14), on a copy, the decisions kept on the proposal (`OntologyProposal.decisions`) as labelled data; `emit_additions` follows the reviewed store schema. Live on the 60-notice proposal: 314 items (235 new terms, 23 uncertain, 1 rejected, 55 store properties); decisions applied, saved as JSON, read back, emitted and opened as a pack in ArcadeDB with the retyped key. | |
| OD-10b | The pipeline as a subgraph (seed pack `.ttl` or DDL in, proposal and additions out); registration as `ontology_registry_derivation` (manifest, ARD) | invoked by name through the capability layer; the authoring conformance suite |
| OD-10b result | done 2026-12-11: `rag_wright.subgraphs.ontology_registry_derivation`, a LangGraph subgraph (propose and ground, consolidate, judge, link, emit; DDL terms join at Link), registered as `ontology_registry_derivation` (kind `subgraph`, `impl_ref` to its `ainvoke`, input contract `DerivationRequest`: units, documents, seed `.ttl` paths, DDL, model, place) in `engine_capabilities()`; it returns the proposal, the additions `.ttl` and the review items. The seed is read with `evals.ontology.ontology_terms`, never written. Live by name (`ainvoke_subgraph`, a live ArcadeDB workspace, one TED notice, the whole ePO + CPV seed): 1 Qwen and 12 Jev calls, 40 s; the notice's 3 terms new, each under its CPV parent, as in the 60-notice run; the additions load as a pack. | |
| OD-11 | Docs (`docs/domain-adaptation/`, a skill section) and a worked example | doc-reference test; the example runs |
| OD-11 result | done 2026-12-11: `docs/domain-adaptation/ontology-derivation.md` (run, review, use the additions; linked from the guide's step 3), a shipped skill, `deriving-an-ontology` (when to use it, the request, what each stage decides and why, review, measuring on your domain; the measurements and dead ends in its `resources/measurements.md`; `using-the-rag-wright-engine` points to it), and `examples/ontology_derivation.py` (the quickstart's pack and reports plus a small DDL, through `rag_wright.api` only); `rag_wright.api` now exports `DerivationRequest`, `OntologyProposal`, `ProposedTerm`, `SchemaProposal`, `ReviewItem`, `ReviewDecision` and, on first use, `review_items`, `apply_decisions`, `emit_additions`. The first live run found a schema's terms not merging with the same terms read from text (`batch` and `Batch`, `pass` and `Pass` both new: imported terms joined at Link, which matches only the seed); fixed: imported terms now go through Consolidate with the text's candidates and skip Judge. Live after the fix: 8 units, 59 model calls, $0.007: 22 new terms (one `batch`, one `pass`, one `fail`), 6 rejected, 40 review items; 19 accepted and written. A merged term takes its kind and label from its most frequent wording (the schema's relation `has verdict` merged into the text's attribute `verdict`); the reviewer settles it. | |
| OD-12 | Follow the seed's conventions: compose new values in a seed value set's naming pattern ("<object> construction work") from the parts the corpus names (option A, deferred 2026-12-10) | factored recall turns exact |
| OD-12 result | closed 2026-12-16, no code: the naming lever is not built. OD-7f A1's 13 misses traced to their nearest candidates: one naming miss ("Houses construction work" for "Construction work for houses"); four terms never proposed (three ePO properties and Purpose), where the seed's naming pattern does not apply; nine cited CPV codes more specific than their notice's text (the text names "Pumping Stations", "electrical lighting", "Airfield Drainage Works - Dublin Airport"; "hospital", "medical", "completion" and "coating" are not in their notices), where the derivation proposed or matched the broader term. Of the six factored matches, most are word-overlap credit ("Contractor" from "Contractor mobilisation"), not a compound found in two parts, so turning them exact would not be a real gain. The recall gap is mostly in the gold: its supported set counts cited codes whose specificity the text does not carry (a free lexical check: 12 of 93 supported terms have no content word in their notice; noisy, since some are named by a synonym). The gold is kept as it is (user decision). No paid call. | |
| OD-13 | **The loop: flag and queue** (ADR-0163 decision 6). A hook in `build_ingestion` runs Propose, Ground and Link on each ingested document's units against the current pack and flags new or uncertain terms (and mentions the extractor finds that resolve to no ontology entity; an agent may flag one too) into one store-backed review queue per workspace: the term, its kind, quotes with chunk ids, ranked parents. A new flag merges with pending ones (as Consolidate does), adding support; a rejected term is never flagged again | hermetic tests; live: ingest TED notices outside the 60 and inspect the queue |
| OD-14 | **The loop: decide and update.** A reviewer's decision per entry (accept with parent and kind, synonym of a term, reject, or a free-text direction) is applied by a one-term update: Link and placement re-run with the direction as a hint, a versioned additions delta (OD-8's emit), the pack checked to load, and the chunks citing the term re-tagged. Every decision is kept as labelled data (eval gold, threshold tuning) | hermetic tests; a round trip on one term |
| OD-15 | **The loop as agent tools**: list pending, decide, apply, update one term, as capabilities and MCP tools (ARD). The review screen and the update agent's harness and policy are product work (ADR-0052) | live end to end: ingest new notices, flag, decisions simulated from the gold, apply; recall the loop recovers |
| OD-9b | **Declared types, then a live PostgreSQL database, into the proposal** (from the review of NVIDIA Auto Ontology, 2026-12-12, re-grounded against both codebases the same day: its compiler profiles data and confirms every inferred join against it; Apache-2.0, ideas borrowed, no code copied). Three parts, in order. (a) **Types from what is declared**: OD-9 drops every column's type (a `ConsolidatedTerm` has none, `schema_proposals` writes STRING), though DDL declares it; carry each attribute's declared SQL type through to the store property (a PostgreSQL-to-ArcadeDB type map), for DDL and live alike; no database needed. (b) **The catalog from a live connection**: tables, columns, types, declared keys and foreign keys and comments read from `information_schema` / `pg_catalog`, giving the same terms as the DDL path. (c) **What only the data shows**, in a bounded sample (1,000 rows per table, read-only, a statement timeout, nothing written): undeclared relations, a candidate (a non-key column named like a reference) kept when a unique target column holds >= 0.9 of its distinct values and a join returns a row (Auto Ontology's rule; below 0.9 it rescues only a model pick whose names share a word and that beats a chance baseline 3x); columns of small integers or very short values are contained in any surrogate key, so for them containment alone never confirms, only with name evidence; each kept relation carries its evidence (method, containment, the join). And value sets: a text column with <= 25 distinct values over a table of enough rows (the distinct share small) proposed as a value set for review; Auto Ontology uses such columns only to enrich descriptions and checks no row count, so without that guard every column of a small table would be one. PostgreSQL only, through `psycopg` 3 (`psycopg[binary]`, as TexWright and RuleWright use) as an optional engine extra; statements built with sqlglot. Neither product holds its domain data in PostgreSQL today (both use it for app state), so the gain is for a product whose customer's domain data is in a database without declared foreign keys; the DDL path (a `pg_dump --schema-only`) already covers what is declared | (a) hermetic, and the OD-9 OCDS gold with types; (b) and (c) live on a public sample database with declared foreign keys and enums (pagila or chinook) in its own `postgres:17` container: the keys dropped and recovered (relation precision and recall), its enums and closed columns as value-set gold, types exact; plus a small table whose text columns must not become value sets |
| OD-9b result | done 2026-12-12: (a) each attribute carries its declared type as an XSD range (`rdfs:range`) and the matching store type in `schema_proposals`; a column typed differently across tables stays STRING. A real `pg_dump --schema-only` now imports (psql meta lines, `ALTER TABLE` keys and checks, `= ANY (ARRAY[...])` checks, partitions folded into their parent with their keys, domains typed by their base, enum case kept): pagila's dump and its live catalog give the same 72 terms, types exact (`gold/schema/pagila_terms.csv`). (b) `postgres_ddl(conninfo)` reads the catalog as DDL, read-only (`rag-wright[postgres]`, psycopg 3.3.10, in the grounding index). (c) `infer_postgres(conninfo)` returns undeclared keys and value sets as `ALTER TABLE` statements citing their evidence, for review and then `ddl`: 1,000 rows a column, containment >= 0.9 plus a join returning a row; name evidence from the column's head word; a table's own key references another only by name; Jev picks among the tables only where the name names none, shown the row the value names in each (kept at >= 0.7). Live, every foreign key dropped (two runs, the same keys): pagila 22 inferred, precision 1.00 (`store.manager_staff_id`, undeclared by pagila, a true find), recall 1.00 of the 21 keys with values (`film.original_language_id` is all NULL), the rating's five values as a value set, none from an 8-row table, 4 Jev calls each none; Chinook held out 11 of 11, precision 1.00, Jev choosing `employee` for `support_rep_id` (0.83, 0.85) and `reports_to` (0.99, 1.00), `invoice.billing_country` proposed for review. Ran on `pgvector/pgvector:pg18` (pagila now needs pgvector and uuidv7), not `postgres:17`. | |
| OD-16 | **Question coverage into the review queue** (from the Auto Ontology review: its `check_answerable` grades how much of a question the ontology covers). A capability that takes a user's question, extracts the terms it names (one structured call), matches each against the pack and its accepted deltas with the matcher, and flags each uncovered one into the workspace's queue (`source="unresolved"`, the question as its evidence), with a coverage score returned to the caller. The query-side signal the loop lacks: what users ask about and the pack does not name | hermetic tests; live: questions over the procurement gold whose held-out terms are known, coverage and flags scored |
| OD-16 result | done 2026-12-12: `question_coverage(ws, question, seed=...)` and the capability `ontology_question_coverage` (`CoverageRequest`, `QuestionCoverage`): a question read as a one-unit document through the flagger's own Propose, Ground, Consolidate and Link (now shared as `flags._link`) against the pack plus its accepted deltas; each term it lacks flagged (`source="unresolved"`, the question its quote, `question:<hash>` its document) and the share covered returned. Three choices differ from a document's, each from a live run: Propose has its own instruction (whole phrases, no bare relations; the document's split "hire of cranes with operator"), no term sheet (it renamed "substation construction work" to the pack's "Transformer substation"), and only a key match covers (the judge, on a bare wording, called "Road-repair works" the same as "Road-maintenance works"; a judged match is flagged uncertain with that pack term first); an object property of one word or ending in a preposition is no term. Fixed in the matcher on the way: a key two terms share (simplemma takes "Tenderer" to "tender") goes to the term whose words are uniquely closest, so "tenders" is Tender. Live (24 labelled questions, `gold/questions/questions.csv`, 14 naming a held-out term; pack = gold without its held-out third): held-out terms flagged 0.47 -> **0.79**, pack terms covered 0.87 -> **0.97**, wrong covers 12 -> **0**, extra flags 5, coverage error 0.18 -> **0.06**; 25 Qwen + 109 Jev calls, $0.013. The rules were set on these questions. | |
| OD-17 | **Review drift on deltas** (from the Auto Ontology review: a certification keeps what it was bound to and turns incompatible when the source changes). Each OD-14 delta records the pack terms it relies on (its parent, a synonym's term, domain and range); `term_deltas` reports a delta whose references are no longer in the pack (`incompatible`), and `term_additions` leaves it out with a warning instead of emitting a dangling reference | hermetic tests: a seed that drops a term an accepted delta uses |
| OD-17 result | done 2026-12-12: `TermDelta.relies_on` (the pack terms a delta's additions point to and do not define: parent, value set, domain, range, a synonym's term; read from the additions, so older deltas have them) and `TermDelta.incompatible`: `term_deltas(ws, seed=...)` marks those the pack no longer has, in version order, so a delta built on an incompatible one's term is incompatible too; `term_additions(ws, seed=...)`, `update_term` and `question_coverage` leave them out with a warning naming each. Hermetic: a seed dropping a parent (its delta and the one built on it incompatible, the synonym kept), the additions and a new decision both refusing them. Live (`test_drift_live.py`, ArcadeDB and the ePO + CPV pack, no model call): two values accepted in a chain under a CPV code and a synonym of Tender, then the code dropped: the two incompatible, the synonym kept, the merged additions load as a pack. It found a term the pack only uses (CPV's value set is referenced, never declared) counted as missing, so every CPV-placed delta was incompatible on the unchanged pack; fixed: a term the pack mentions at all is in it. | |
| OD-18 | **A work-or-reading termhood flag** (from the Auto Ontology review: its extractor names a label ending in optimisation, reduction, migration or fix the work done, and one ending in coverage, rate, latency or count a reading of something, neither the thing itself). Tried as one more model-free flag shown to Judge, kept only if it moves action accuracy on the reviewed 50-term termhood sample without losing a kept term; the word lists are English function words of the method, checked against the domain-vocabulary ratchet | the termhood sample before and after; repeat runs for the noise floor |
| OD-18 result | closed 2026-12-12, no code: the flag is not kept. Auto Ontology's word lists (work done: optimisation, reduction, migration, fix; a reading: coverage, rate, latency, count) end no label of the reviewed 50-term sample, so the flag would change no prompt and the before/after measure could only show noise; of the 557 distinct labels the OD-6 proposal and the OD-15 queue hold, 3 end in one (`has Count`, `has Toilet Count`, `has Initial Contract Dwelling Count`), each rightly an attribute. Widening the lists would hurt here: labels naming work done are this domain's terms (CPV is built of them; 'Tree removal', 'Maintenance', 'Groundwater Monitoring' are reviewed keeps). No paid call. | |
| OD-19a | **An OKF bundle read into the derivation's units** (2026-12-13, for products that hold their knowledge as Open Knowledge Format bundles, e.g. course assets and curated sources): `DerivationRequest.okf`, a bundle path; each concept (every `.md` but `index.md` and `log.md`) one unit, its document `okf:<concept id>`, its title, description and paragraphs one span each; best effort as the format asks (unknown keys kept, no or unparsable frontmatter read as body, any OKF version); code blocks read as text (user decision) | hermetic tests; live by name on Google's `ga4` sample bundle | |
| OD-19a result | done 2026-12-13: `rag_wright.ontology.okf_import` (`read_bundle`, `bundle_units`), `pyyaml` declared. Live on `ga4` (9 concepts, no seed): the 9.5 KB `events_` schema in one unit overran Propose's 2,048-token reply on both attempts (cut mid-list), so that concept yielded no term with only a logged warning; fixed in-task by splitting a concept over 2,000 characters at paragraphs into units of one document (each its own chunk, led by the title). Re-run: 9/9 concepts cited, 82 new terms, 7 rejected; 15 Qwen + 185 Jev calls, $0.042. | |
| OD-19b | **OKF concept types as classes**: each distinct `type` a proposed class, without a model, its support the concepts carrying it, kept unjudged as a schema's terms are; Link and placement as for any term | hermetic tests; live on a sample bundle | |
| OD-19b result | done 2026-12-13: `okf_import.type_terms`; the derivation's declared candidates are the bundle's types and the DDL's terms, kept unjudged. Live on `ga4` (no seed): `Reference`, `BigQuery Dataset` and `BigQuery Table` each a class citing only the concepts carrying it. The first full run exposed the `events_` schema as one 5.4 KB paragraph (a markdown table) that OD-19a's split left whole; its Propose reply came back without candidates on every attempt. Fixed in-task: a paragraph over the budget is split at its lines. Re-run: 9/9 concepts cited, 134 new terms (82 before: the table is now read in full), 6 rejected; 16 Qwen + 288 Jev calls, $0.047. A type merged with a read term takes the more frequent wording (`Dataset` in the first run). | |
| OD-19c | **OKF `# Schema` tables as properties**: a table's column, type and description rows as datatype properties with an XSD range (the DDL import's type map), a column linking another concept as an object property; through the DDL import's checks | hermetic tests; live on a sample bundle | |
| OD-19c result | done 2026-12-13: `okf_import.schema_terms`: a `# Schema` table naming a column and its type, or a list of `` `column`: `` items (the `stackoverflow` sample's form, its type `` `TYPE` `` first or `(TYPE)` last, where given), written as a BigQuery `CREATE TABLE` and read by `import_ddl`; the class takes the concept's `type` as parent and its description as definition; each term cited to its row's span; nested (dotted) fields left out; a type the dialect does not know, or none, leaves the range open. Offline on the four samples: ga4 1 class + 23 properties (11 `RECORD`, open), crypto_bitcoin 4 + 55, acme_retail 1 + 11, stackoverflow 13 + 168 (11 object properties). Live on `ga4`: 24/24 schema terms found, 9/9 concepts cited, 145 new terms, 6 rejected; 15 Qwen + 292 Jev calls, $0.042. A declared `RECORD` column merged with the read relation `has privacy info` took its kind (object property), as any merge takes the more frequent wording. | |
| OD-19d | **OKF nested fields as classes, declared terms keep their form, and what a bundle leaves out reported to its owner** (2026-12-13; the product will hold much of its knowledge in OKF, where nested fields are common): each record (a `RECORD`/`STRUCT` row, or the prefix of a dotted field, written or not) a class named by its table and path, its fields its properties, its own field an object property ranging over it; a type or schema term merged with read wordings keeps its declared label, kind and definition (OD-19b/c: `BigQuery Dataset` became `Dataset`, a `RECORD` column took a read relation's kind); a record with no fields, an untyped column, a link to a missing concept and broken frontmatter each a `SourceIssue` on the proposal and a `source_issue` review item (accept keeps, reject dismisses) | hermetic tests; live on `ga4` | |
| OD-19d result | done 2026-12-13: `okf_import.schema_terms` writes one `CREATE TABLE` per record and makes each record's field a relation after the import (written as a reference, a record of two records read as a join table and lost its class); a record is named by its table and path, so two tables' records of one name merge only on the judge's word; `consolidate_terms(declared=...)`; `okf_import.bundle_issues`, `OntologyProposal.source_issues`. Offline: ga4 15 classes + 64 properties (1 + 23 before) and 2 issues (`app_info`, `user_properties.value` empty), crypto_bitcoin 6 + 72, stackoverflow 11 issues (its list form gives no types; a concept's untyped columns are one issue, 143 apart), acme_retail unchanged. The first live run kept the model's column names (`privacy_info`, `table_id`) apart from the schema's terms: `term_key` kept `_` inside a word; fixed in-task (underscores part words). Live on `ga4`: 77/77 schema terms found by exact kind, the judge merging read wordings into record classes (`Events privacy info` <- `Privacy Info`, `privacy_info`), 9/9 concepts cited, 159 new terms, 5 rejected, both issues in the proposal and the review; 16 Qwen + 260 Jev calls, $0.044. | |

**OD-6 results (approved 2026-12-10).** The augment pipeline end to end (Propose, Ground, Consolidate, Link) on all
60 notices, scored on the hold-out with the eval ruler, after five live runs and an error analysis
(`scripts/analyse_od6_misses.py` over the stage outputs the gate writes to `eval_outputs/od6/`):

| Measure | Result | Bar |
|---|---|---|
| Recall (exact or factored) | 0.484 (exact 0.258: classes 0.75, values 0.21, properties 0) | >= 0.75 |
| Not a duplicate of a seed term | 0.978 | >= 0.90 |
| Attachment | 0.273 (11 relations) | >= 0.70 |
| Seed untouched; schema valid | 1.0; 1.0 | 1.0 |

What the runs changed:
- **One concept family.** Classes and values are matched as one family; a proposer's choice between them hid every
  match against the seed's values (recall 0.044 to 0.222).
- **No key-based conflicts.** A class and a property sharing a key is normal ("Contractor", "specifies Contractor").
- **Seed parents first; value sets inherited.** A new term takes a seed parent (its vote, then the judge's
  `broader`) before another new term, and joins its parent's value set.
- **Text support (option a).** The gold asks only for terms the text Propose reads names in their sense
  (`gold/text_support.csv`, reviewed): cited CPV codes the text names (72 of 91), and lexically supported terms used in
  their sense (21 of 44; the rest occurred only in the notice record's field names, or in another sense, such as
  "Fund" in an organisation's name). The gold is 93 supported terms, 31 held out.
- **Factored matches (option B).** A compound value counts as found when two proposed terms cover its words
  ("Construction work" and "special school building" for "Construction work for school buildings"); `recall_exact`
  is reported beside it.
- **Undefined value-set terms** (CPV codes) are described by their broader term for matching.

Carried to OD-7: typing concepts against properties (the corpus's "Certification", "provides" against ePO's
`has Certification`, `provides Documentation`); choosing parents and value sets (attachment); the analysis script to
subtract factored matches. Carried to OD-12: composing values in the seed's naming pattern, most of the values still
missed (Earthmoving work against "Earthworks", Boiler installation work against "Boiler" + "Installation").

**Outside-in analysis (2026-12-10).** After OD-7a, three studies compared the method with others:
- OntoCast v0.9.3's source and prompts;
- about 30 papers from 2024 to 2026;
- about 20 open-source tools.

The reports are summarised here; the full ones were working notes.

Findings:
- **The proposer never saw the seed.** OntoCast, OntoExtend (2026, the closest published work), EDC, TrustGraph and
  OntoLearner's retrieval learner all give the generator the relevant part of the existing ontology:
  - OntoCast gives it a list of up to 400 seed terms, and the seed as Turtle cut to about 4000 triples;
  - OntoExtend retrieves the top 20 elements per competency question and adds a convention directive.

  This is the likeliest cause of most OD-6 misses: compound value names follow a convention the proposer never saw,
  and the seed models some things as properties.
- **Parent choice is not pushed to the most specific parent.** LORex asks for the most granular category, checks the
  path to the root and allows "not found". Dong et al. place a concept on a (parent, child) edge. FoodTaxo also
  decides which existing children move under the new term. Each of them shows the candidate parent's parents and
  children; enriching candidates this way gave more than 30 points.
- **Matching on definitions** (EDC, GenOM), not on labels.
- **One termhood test at every stage.** OntoCast uses it when planning, writing and merging terms: can one name its
  instances, would a second document use it, is a distinction a property value. OntoCast also flags terms without a
  model: labels with digits or four or more words, sibling classes differing by one word, a hierarchy too deep. Its
  merge step can generalise a term or demote it to a property value, not only keep or reject it.
- **Checking loops gated by deterministic findings,** with fixes applied one at a time and undone when they make
  things worse. OntoCast measured that regenerating a whole unit introduces new defects.
- **A plan pass over the whole document, and competency questions as a scope filter.**
- **The evaluation is the standard taxonomy-expansion protocol** (hide, rediscover, reattach). It is stricter than
  most papers', which hand the system the held-out term and score placement only. For comparison:
  - LLMs4OL 2025 corpus-to-ontology F1 ranged from 0.40 to 0.83 by domain;
  - published placement reaches about 0.30 even at top 10.

  The studies did not recommend reporting top-1 exact attachment alone.

**What the method keeps.** No other system checks a proposal against a verbatim span of the text; Ground is a
precision advantage. The read-only seed with corpus-level consolidation is what lets documents run in parallel;
OntoCast writes its catalog after each document and must run them one at a time.

**OD-7 re-sequenced (2026-12-10).** The five steps first proposed were reviewed against the findings once more. The
review added:
- **leakage and copying guards** in OD-7b;
- **generality:** conventions are shown, never hand-written;
- **measuring before changing parent choice:** the eval additions move ahead;
- **two findings first left out:** definitions and structure in Link's match prompt;
- **the derive case,** which no step measured;
- **overfitting to the 31 held-out terms,** and a noise floor;
- **the second-domain run,** first proposed and then dropped by mistake.

| Step | What | Verify |
|---|---|---|
| OD-7b | **Show the seed to Propose.** Embed each unit (BGE-M3) and retrieve its top-k seed terms. Add the siblings of each retrieved term (a few each), so the seed's naming conventions show by example. Write them as a compact term sheet (label, kind, parent chain, domain to range, one-line definition) under a generic instruction: reuse a term's exact label when the text names it in any words; name a new term the way its siblings are named; propose as a property what the ontology models as a property. No convention is written by hand, so no domain word enters the code and the step carries to another domain. A proposal whose label equals exactly one seed label is a reuse before any judge call. Guards: the sheet is built from the seed alone (the held-out terms never reach a prompt; the live gate asserts it); a reused label still needs its quote in the unit (Ground). | hermetic tests; live: recall and recall_exact against OD-7a. Diagnostics: the share of candidates that echo a seed label, and whether the factored matches turn exact (if they do, OD-12 is dropped). |
| OD-7b result | done 2026-12-10: `seed_sheets`, about 57 seed terms per notice, no held-out term in any prompt (asserted). Live, two runs (the second with "list every term the text names; a listed label only when it means exactly what the text says"): recall 0.516 then **0.581** (7 exact + 11 factored of 31), not a duplicate **0.981**, attachment 0.500 then **0.643**; $0.16 a run. A free dry check first fixed a sheet of only CPV values (classes, values and properties are now chosen apart, each by its best span). Left: 9 values proposed one level too broad (to OD-7d), 3 ePO properties (to OD-7e), one synonym. | |
| OD-7c | **Measure placement properly** (no model calls). Report alongside top-1 exact attachment: top-k, graded (Wu & Palmer over the seed's hierarchy), and leaf and inner terms apart. Check whether ePO has an earlier release, so a gold of the terms curators added between releases can be built (CPV is understood to have only its 2008 release; to verify). | hermetic tests; re-scored OD-7b output |
| OD-7c result | done 2026-12-10: `parent_misses`, `attachment_graded` (Wu & Palmer), `attachment_leaf`/`attachment_inner`, `attachment_by_relation`. Re-scoring OD-7b's run: the 0.643 averaged value-set membership in, which a value inherits from any parent in the right branch; parents alone were 2 of 7 exact (2 too general, 1 too specific, 2 elsewhere; graded 0.703). Decided: the attachment gate counts parent, domain and range only; value sets are reported apart. With 7 parents one is 0.14, so OD-7f confirms. ePO has a full release history (v1.0.0 to v5.2.0), so the terms curators added between releases can be a second gold (OD-7f). Top-k needs the ranked candidates OD-7d will keep. | |
| OD-7d | **Parent choice as ranking.** Show the candidate parent with its parents, siblings and children, and the term's definition. Ask for the most granular parent that fits, with "not found" allowed. Check the path up to the root. Show the same structure in Link's covered-or-new match prompt. This replaces "votes, then the judge's broader". | hermetic tests; live: attachment (all OD-7c views) and duplicates |
| OD-7d result | done 2026-12-11: `place_terms`, a Jev `choice` per new class or value among up to 12 seed candidates (the nearest five, the judge's broader, the votes, each one's parent), each shown with its parent chain and children, a candidate under another marked its narrower kind; `parent_candidates` kept ranked; the matcher shows each seed term's parent. Live run on 60 notices: parents 1 of 8 (4 gold parents not among that run's candidates; n=8 is noise). So a placement benchmark (`test_place_benchmark_live.py`: 150 seed classes and values with a seed parent, each left out, no Qwen, ~300 Jev calls): exact parent nearest 0.07, judge's broader 0.29, placement 0.57, then **0.70** once candidates under another candidate were marked (top-3 0.89, graded 0.87, gold parent among the candidates 0.94). Left: 25 of 45 misses still pick a sibling. | |
| OD-7e | **One termhood test.** The same literal questions in Propose and Judge. The model-free flags before Judge. Judge's actions grow to generalise, and demote to a property value. | the 50-term sample first (no Propose re-run), then live precision |
| OD-7e result | done 2026-12-11: `termhood` replaces Judge's questions. Model-free flags (a digit, four or more words, a seed label with a word more) are shown to Jev, never a verdict; three literal noul questions (a generic word? a fragment of a sentence? a value describing something?) plus the kind choice; code combines them: demote first (value_of >= 0.75), then reject (generic >= 0.6 or fragment >= 0.5), else keep. On the reviewed 50-term sample (`gold/termhood_sample.csv`, two runs): action accuracy 0.68 -> **0.80**, kept-term precision 0.68 -> 0.77 with recall 1.00, demote 4 of 4, reject 2 of 9. Probed and dropped: generalise (no question separated it; left to review), named, instances, reused. Left: 7 rejects look like real terms (domain scope, for competency questions or the OD-13 loop); the same block in Propose's prompt is measured in OD-7f's Qwen run; the bars were set on this sample, so OD-7f confirms. | |
| OD-13 result | done 2026-12-11: `ontology_flagger(seed)` as `build_ingestion(units_hook=...)` (new parameter: each document's extraction units after its records); the queue is one `OntologyFlag` vertex per term (`ensure_schema`, unique `flag_key` = family + lemma key) with `flag_terms`, `term_flags`, `set_flag_status`, `TermFlag` in `rag_wright.api`. Live (3 English TED notices outside the 60, ePO + CPV seed, Qwen on Modal via OpenRouter, Jev): 3 of 3 ingested, **21 pending entries** (15 values, 3 object and 3 datatype properties), every quote on a stored span with its chunk, no seed label flagged, 8 with a seed parent (e.g. 'Trenching and cable laying works' under CPV 45314310), 1 uncertain; a rejected entry ('132kV cable circuit') took nothing when its notice was flagged again. 16 Qwen + 90 Jev calls, $0.014. Fixed on the way: the matcher asked the judge with no candidates when a wording had no term of its family (a property against a queue of values), and the Decisions API refuses an empty question set (400, dead-lettering the document); such a wording is now new with no call. A hook error still fails its document's ingest. Seen: near-duplicates across wordings stay separate entries ('Trenching and cable laying works' vs 'Power cable circuit installation work'), and abbreviations (PSCS, PSDP) and generic phrases ('Environmentally friendly manner') reach the queue; review decides them. | |
| OD-14 result | done 2026-12-12: `update_term(ws, ReviewDecision, seed=..., namespace=...)` decides one pending queue entry (its key is the decision's id): accept mints the term (the decision's parent and kind; given no parent, a class or value is placed by `place_terms` with the reviewer's direction shown, one Jev call), synonym adds the entry's wordings as `skos:altLabel`s of `seed_term`, reject adds nothing. The pack is the seed plus every earlier delta: a label it already has is refused (decide it as a synonym), as is a parent it lacks; the additions must load with it as a pack before anything is written. Each decision is an `OntologyDelta` vertex (numbered, unique version, written by its entry's key, so two at one version fail loudly); the spans citing the term carry its id in a new `Span.terms` (the entry's quoted spans and every span naming a wording as whole words: a store-side `Contains` prefilter, then a whole-word check); the entry keeps the decision as labelled data. `term_deltas`, `term_additions`, `TermDelta` in `rag_wright.api`. Live (one fresh TED notice flagged, then three decisions): 'Cable laying work' accepted with no parent and placed by Jev under CPV 45314310 in the CPV scheme, 1 span tagged; a synonym tagging 4 spans; a rejection; deltas v1 to v3; seed plus additions load as a pack. 4 Qwen + 13 Jev calls, about $0.004. The live synonym target is the simulated reviewer's fallback (CPV 45000000), not a judgement; OD-15 simulates decisions from the gold. | |
| OD-15 result | done 2026-12-12: the loop as three subgraph capabilities, canonical slugs under FR-C.8 with ARD manifests and input contracts, each an MCP tool that refuses inputs outside its contract: `ontology_flags` (`FlagsRequest`: list the queue by status), `ontology_flag` (`FlagRequest`: a resolver's or an agent's terms) and `ontology_term_update` (`TermUpdateRequest`: OD-14's `update_term`). A queue entry is now labelled by its most often flagged wording (`TermFlag.wording_counts`, as Consolidate labels a term). Live, through the capabilities: the gold's 60 notices ingested with the flagger against the gold seed (a third held out), 467 entries, then a simulated reviewer matching every wording of an entry to the gold with the batch gate's ruler (first entry of a held-out term accepted with no parent, later ones made its synonym, the rest rejected): 11 accepts, 3 synonyms, 453 rejects. **Held-out recall over the queue by the batch gate's rule 0.613** (11 exact, 0.355, + 8 in parts) against the OD-6 batch run's 0.581 (0.290 + 0.290); the same 12 terms missed by both (hospitals, airports, highways, port and road lighting, painting, Purpose, has Certification, provides Documentation, provides Information On, ...). Attachment of the accepted 2 of 10 (0.20; that batch run 0.125). About $0.34 (the 60-notice run ~$0.30, a replay of the decisions on its stored queue $0.04). Fixed on the way: the scorer crashed on a rediscovered term with no parent; the first scoring gave the scorer only accepted terms (0.355), not the queue the batch gate's rule reads. Smoke (5 notices, $0.03) is the recorded live check, `OD15_NOTICES=60` the full run. Placement fixed in the same task: offered only its narrower kinds, 'Construction work' was put under 'Structures construction work' (0.47 against none 0.41); a candidate whose label has every content word of the term's and more, and joins no kinds ('and', 'or', a comma: a union is broader), is now never offered as its parent. 'Construction work' -> none (0.89; its gold parent is none). Placement benchmark (150 left-out seed terms): exact 0.70 -> 0.72, top-3 0.89 -> 0.89, graded 0.87, parents narrower than their term 2 -> 0; without the union exception five right parents were lost (top-3 0.85). The benchmark samples only terms whose parent is in the seed, which is why the case escaped it. | |
| OD-7f | **Deferred 2026-12-11: run on demand** (it needs only frozen code). **Confirm, not tune.** With the code frozen: a derive run (no seed) for the derive bar; a second hold-out salt; a repeat run for the noise floor (one term is 0.032 of recall; Jev flips about 3% of answers); a second domain. | the go/no-go table |
| OD-7f result | done 2026-12-16, code frozen (`test_link_live.py` with `OD7F_SALT`, `OD7F_HOLD_OUT`, `OD7F_NOTICES`, `OD7F_RUN`), 60 notices each. **A1** (salt od-2): recall **0.581**, not a duplicate 0.986, attachment 0.455 (5 of 11 parents exact). **A2** (A1 again): recall **0.581** (the same 18 of 31; the misses differ by 3), not a duplicate 0.996, attachment 0.222 (2 of 9). **A3** (salt od-7f, 12 of its 31 shared with od-2): recall **0.484**, not a duplicate 0.986, attachment 0.25 (1 of 4). **D1** (derive, no seed): recall of the 93 supported terms **0.344** (classes 0.45, values 0.15, properties 0), 448 new terms; precision on a 50-term sample, one first-pass reviewer (Claude): **0.56** (28 real terms; 22 generic words, verbs as properties, instances such as a college or a car park upgrade, fragments). The 27 "duplicates" D1 reports are gold terms outside the supported set (Demolition, Quantity, Site clearance), so they count for it, not against it; attachment 0 is expected with no seed to attach to. Each augment run: ~61 Qwen + ~1,310 Jev calls, $0.15; D1 $0.19; all with the smokes $0.82. **Against the bars:** recall misses both (augment 0.48 to 0.58 against 0.75, derive 0.34); not a duplicate passes (0.99); attachment misses (0.22 to 0.46 against 0.70) and is too small to read (4 to 11 parents a run; the same code moved 0.455 to 0.222 between repeats); seed untouched passes; precision 0.56 against 0.60. Recall is repeatable at the 0.03 term grain; the split moves it by 0.10. The derive misses are mostly CPV values that carry the seed's naming (OD-12's case) and ePO properties; the second domain is TexWright's, in its own repo, with people reviewing. |

Later, by what OD-7f leaves: a plan pass over the whole document; a checking loop gated by deterministic findings;
competency questions. Precision rests on one reviewer, Claude, a first pass. A model as the second reviewer would be
circular, so that limit is stated, not hidden.

**Go/no-go (bars agreed 2026-12-10):** after OD-7 these decide whether OD-8 onward proceeds.

| Measure | Bar |
|---|---|
| Recall of supported terms (derive) | >= 0.75 |
| Recall of held-out terms (augment) | >= 0.75 |
| Not a duplicate of a seed term (augment) | >= 0.90 |
| Attachment (parent, domain, range; value set reported apart since OD-7c) | >= 0.70 |
| Seed untouched; schema proposals valid | 1.0 each |
| Precision: a person marks a sample of 50 new terms as real domain terms | >= 0.60 |

Recall gates high and precision lower on purpose: the output is a draft a person reviews, who sees and rejects a wrong
term but never sees a missing one. The eval's ruler counts a match on any `same` answer of the judge (measured: 69 of
78 true pairs found, 8 wrong), not the production merge cut of 0.8 (48 found, 2 wrong), which would cap measured
recall near 0.6; every recall figure is reported with that ceiling (about 0.88) and that wrong-match rate.

## Open questions

- The confidence model: how to weigh the decision score, support, grounding and critic agreement.
- IRI minting and its stability across runs and augmentation rounds.
- Whether the capability is an `agent` (multi-step, reviewable, long-running) or a `subgraph`; leaning `subgraph`
  with long runs, to be decided at OD-10.
