# Plan: the reference pack leaves the engine, then every record is grounded

Status: **approved 2026-12-06**, with the open questions answered (below). RX-0 done ([`inventory.md`](inventory.md)); RX-2b added from its findings. Part A (RX-0 to RX-6) done; checkpoint A met. GR-0 to GR-3 done ([`grounding-ledger.md`](grounding-ledger.md)). GR-3a, GR-1a, GR-1b and GR-4 to GR-6 done (every ADR grounded), GR-7 (SPEC.md) and GR-8 (tasks.md, plan.md) and GR-9 (doc set) and GR-10 (user guides) and GR-10a, GR-11 (skills) and GR-12 (CLAUDE.md, memory) done. **The workstream is COMPLETE (2026-12-06).**

## Why

The engine repo still carries the contract and compliance reference pack (`rag_wright.packs.contracts`,
`rag_wright.packs.compliance`), along with the tests, scripts, evaluations, documents and data built around it.
RuleWright no longer needs it: it ported the pack into `rulewright.packs` (RuleWright ADR-0025), and its own test
(T-7.16) refuses any `rag_wright.packs` import. TexWright never imported it. The engine is now bloated by a domain
that lives elsewhere, and its quickstart, its docs and a third of its tests lean on that domain.

Once the pack is out, the second part grounds every record (Architecture Decision Records (ADRs) first, then
`SPEC.md`, `tasks.md`, the docs, the user guides and the skills). Each claim is checked against the code as it is,
and stale, superseded and contradictory wording is fixed.

## What we measured (2026-12-06, abstract syntax tree (AST) import scan)

| Where | Tied to the reference pack | Total |
|---|---|---|
| `src/rag_wright/packs` | the pack itself, 2.4 MB | |
| `tests/` | 133 files (spans 29, capabilities 29, subgraphs 18, contracts 9, ontology 8, store 8, corpus 7, others) | 374 |
| `scripts/` | 59 files | 118 |
| `eval/` | 16 files import it; most of the rest are contract-corpus evaluations (CUAD, ACORD, ContractNLI) | 34 |
| `examples/quickstart.py` | built on `load_reference_pack()` and the contract pipeline | 3 |
| docs | about 23 user docs name the pack, including the README, quickstart, concepts, architecture and the domain-adaptation guide | |
| `data/` (gitignored, local) | CUAD 339 MB, ACORD 68 MB, EDGAR, compliance, the ArcadeDB databases 1.1 GB (+1.1 GB backup), models 16 GB | 20 GB |

RuleWright's three mentions of `rag_wright.packs` are its own guards against importing it. Nothing in TexWright
mentions it. Removing it breaks no consumer, but it is a breaking change to the engine's public surface
(`load_reference_pack` and any reference-only names on `rag_wright.api`).

## Decisions this plan rests on

1. **This reverses a recorded decision.** ADR-0052, ADR-0124 and the CLAUDE.md boundary section say the reference
   pack *stays* in the engine as its runnable worked example. RX-0 writes a new ADR that supersedes those parts.
   The rest of those ADRs (the engine/product split, the import boundary) stands.
2. **Move, never delete.** Everything that leaves the engine goes to the new folder. Nothing is lost while the
   folder waits to become a repo.
3. **Replace before removing.** The neutral example and the re-homed generic tests land before anything leaves.
   That way the engine is never without a quickstart, and none of its generic mechanisms loses its tests.
4. **ADRs are history.** Grounding fixes an ADR's status, links and index entry ("Superseded by", "Amended by",
   "Moved with the reference pack"). It never rewrites the decision an ADR recorded at its date.
5. Every task follows the working loop: one task, tests and a live check, review then simplify, approval, one
   commit.

## Part A: the reference pack moves out (RX)

| Id | Task | Done when | Verify |
|---|---|---|---|
| **RX-0** | **Decide and inventory.** Write the ADR (decision 1). Classify every file in the table above as *move*, *keep*, or *rewrite* (a generic test that uses the pack only as a fixture). Find doc mentions with graphify, and imports with the AST scan. | `docs/specs/engine-slimming/inventory.md` lists every file with its class and its destination. The ADR is accepted. | Every file the scan finds appears in the inventory exactly once (a check script). |
| **RX-1** | **A neutral example the engine owns.** Add a small example pack in a non-contract domain (a short `.ttl`, one extractor, two or three sample documents) under `examples/`. Rewrite `examples/quickstart.py` and `docs/quickstart.md` on it. | The quickstart never names the reference pack. | The quickstart's test passes. **Live:** the quickstart ingests and answers with a citation, against ArcadeDB and a real model. |
| **RX-1b** | **A wrapped Markdown paragraph stays one paragraph.** Found by RX-1's live run: Docling's Markdown reader splits a hard-wrapped paragraph into separate text items, and the chunker joins items with a blank line, so a sentence became two spans. | A soft line break inside a Markdown paragraph never splits a span. | A failing test first; the quickstart re-run live. |
| **RX-2** | **Re-home the generic tests.** Move every *rewrite* test from RX-0 onto the neutral example or a fixture under `tests/fixtures`. Tests that check only the pack go into the move list, untouched. | No test outside the move list imports `rag_wright.packs`. | A per-mechanism map from old test to new test, so no generic mechanism loses coverage. Full suite green. |
| **RX-2b** | **The domain in generic code.** Fix the findings in `inventory.md` (the evidence annotations in `answer_generator`, the clause-shaped names in `retrieval_core` given neutral names with aliases, `add_affiliation_edges` moving out, docstrings naming moved paths). `typed_constraint_match_rank` and `ModelRole.FUNCTION_CLASSIFY` stay, because RuleWright and TexWright call them. | No generic module carries the contract domain beyond what the vocabulary baseline records. | The domain-vocabulary guard passes on a frozen word list. Full suite green. |
| **RX-3** | **Create the new folder.** Create `/Users/farhan/work/RuleWright-reference` (name to confirm), a uv project that depends on the engine as an editable path. Copy in the pack (renamed to its own package, because it can no longer live in the `rag_wright` namespace), its tests, scripts, evaluations, domain docs and domain skills, with a README that names the engine commit it was cut from. `git init` and one first commit, local only. | The copied pack imports only `rag_wright.api`, `pack_sdk` and `harness`. | Its hermetic tests pass there. **Live:** one contract ingest and one compliance check through the moved pack. |
| **RX-3a** | **The engine bounds openai to the major it is tested on.** Found by RX-3: the cut project resolved fresh, got openai 3 (langchain-openai 1.8 allows it), and every model call failed, because openai 3's HTTP layer (httpx2) does not fit the engine's per-loop async client (PS-24). The engine now declares `openai>=2.26,<3`. | A fresh install resolves an openai the engine works with. | `tests/arch/test_dependency_bounds.py`; the cut project's live checks pass after re-resolving. |
| **RX-4** | **Remove it from the engine.** Delete `src/rag_wright/packs` and the reference-only API names. Update the import-linter contracts, `__all__` and its guard, the package data, and the moved tests, scripts and evaluations. Rebuild graphify. | No `rag_wright.packs` left anywhere. The wheel ships no pack. | Full suite green. Build the wheel and list its contents (size before and after). Import contracts pass. Doc-reference guard passes. |
| **RX-5** | **Move the domain data to Google Cloud Storage (GCS).** Upload the contract and compliance corpora, their ArcadeDB databases and the trained classifier weights (about 20 GB) to a folder in the engine's GCS bucket, with a manifest (path, size, checksum) and a restore command in the new folder's README. Delete the local copies only after every object is verified. Keep the engine's own fixtures and caches. | The engine's `data/` holds only what engine tests and examples use. The domain data exists only in GCS, and can be restored with one command. | Compare checksums before deleting anything. List sizes before and after. Restore one sample file and check it. The engine's suite and the quickstart still pass. |
| **RX-6** | **The breaking-change guide.** Write `docs/specs/engine-slimming/migration.md`: what left, where it went, and what a product calls instead. Add a CHANGELOG note. Release only when you ask. | | The doc-reference guard passes. |

**Checkpoint A.** The engine builds, tests and runs its quickstart with no reference pack. The new folder runs the
pack against the engine. Every moved file sits in the inventory.

## Part B: ground every record (GR), ADRs first

**Method, for every document.** Read it in full. Ground each claim (a symbol, a path, a default, a number, a
behaviour) against the code through graphify, never grep. Then log each finding in
`docs/specs/engine-slimming/grounding-ledger.md`, as one row with these fields:

- the document and line;
- the kind: stale, superseded, contradicts the code, contradicts another record, wrong figure, dead reference, or
  moved domain;
- the evidence;
- the owner (engine, RuleWright, or TexWright);
- the action.

Fixes land in the same task. The ledger is what you review. `tests/arch/test_doc_references.py` gains a check that
no engine doc names the moved pack.

| Id | Task | Scope |
|---|---|---|
| **GR-0** | The method and the ledger, plus an ADR status model: Accepted, Amended by, Superseded by, or Moved. | `grounding-ledger.md`, `docs/adr/README.md` (its columns) |
| **GR-1** | ADRs 0001-0025 | each ADR: its status, links and index entry; ADRs only about the contract domain marked Moved and copied to the new folder |
| **GR-2** | ADRs 0026-0050 | as GR-1 |
| **GR-3** | ADRs 0051-0075 | as GR-1 |
| **GR-1a** | **Entity keys keep non-ASCII names.** Found in GR-1: `normalize_entity_name` turns every character outside a-z and 0-9 into a space, so "Société Générale" keys as `soci t g n rale` and "Nestlé S.A." as `nestl`. Fold to ASCII (NFKD, drop combining marks) before keying. Found while fixing: a name with no Latin letters ('Газпром') keyed as empty and was rejected, and the registry's default surface key had the same rule; both fixed (accents fold on Latin letters only, every script's letters kept). | Done when accented names key as their unaccented spelling and ASCII keys are unchanged. Verify: a failing test from such names first; the entity and registry suites; ADR-0151 updated for N5. |
| **GR-1b** | **A product declares its own company forms.** Found in GR-1a's live run: 'Ørsted A/S' and 'Orsted', 'ПАО Газпром' and 'Газпром' stay apart, because the built-in form list is English and a few European forms. `EntityRules` gains `company_suffixes` and `company_prefixes`, applied wherever a key is made: clustering, resolution, the graph's node keys and `entities_by_name`. | Done when a product's forms merge those names and a name without them keys as before. Verify: a failing test first; the entity and store suites; a live write and lookup on ArcadeDB. **Done.** |
| **GR-3a** | **Unreadable OCR pages reach the ingest report.** Found in GR-3: `build_ingestion` never reads `SourceDocument.ocr_unreadable_pages`, so a page nothing could read is only a log warning (ADR-0062 says it is a reported failure). `DocumentReport` gains the pages. The live run found three faults the missing field hid, fixed here (user's choice, ADR-0155): a DOCX judged by the OCR gate, a clean data sheet called unreadable (the vision read now counts when it agrees with the first read), and the vision model's invented text for an unreadable page ingested (now dropped); a product sets its own rule with `IngestionTuning.page_judge`. **Done.** | Done when a document with unreadable pages reports them and a clean one reports none. Verify: a failing test first; a live parse of a degraded scan. |
| **GR-4** | ADRs 0076-0100 | as GR-1 |
| **GR-5** | ADRs 0101-0125 | as GR-1 |
| **GR-6** | ADRs 0126-0150, and a cross-check of the whole index: no two Accepted ADRs contradict each other | as GR-1 |
| **GR-7** | `SPEC.md`: rewrite it to the engine as it stands. The FR-* numbering is kept. Domain requirements move out, and requirements already built or superseded are marked as such. | `SPEC.md` |
| **GR-8** | `tasks.md` (5,157 lines) and the root `plan.md`: archive the completed history under `docs/archive/`, and keep a short live ledger with the open items (EV-7, PS-30, PS-33). | `tasks.md`, `plan.md`, `docs/archive/` |
| **GR-9** | The doc set, inventory and consolidation: decide keep, merge or archive for each of the 16 top-level docs (for example `ARCHITECTURE_OVERVIEW.md` against `architecture.md`, `playbook.md`, `OBSERVABILITY.md`, `ArcadeDB_Local.md`, `contract_pipeline_explainer.md`, `corpus_ingest_recipe.md`). | `docs/*.md`, `docs/architecture/`, `docs/product/`, `docs/proposals/` |
| **GR-10** | User guides: README, installation, quickstart, concepts, configuration, workspaces, evals, harness, the domain-adaptation guide and the product-starter templates, grounded and rewritten short. Examples come from RuleWright and TexWright, described in prose, without importing them. | the consolidated doc set |
| **GR-10a** | **Public names a product already uses, and docstrings without task ids.** Found in GR-10: `ModelCallTimeout` (raised to products), `build_capability_mcp` (documented) and the harness `report` (used in evals) are not on their public tier; task ids sit in docstrings that feed the generated docs. | Done when the three are exported with a guard and the generated docs carry no task ids. Verify: a failing test first; the surface guards; docs regenerated. |
| **GR-11** | Skills: each of the 14, grounded against the code. Contract-only content moves out, and stale paths are fixed (for example, scripts retired in MD-8). | `src/rag_wright/.agents/skills/`, `.claude/skills/` |
| **GR-12** | `CLAUDE.md` (the release banner becomes a short current state, and the reference-pack wording follows the new ADR), the project parameters, and the memory notes that turn stale. | `CLAUDE.md`, memory |

`docs/specs/*` (finished workstream plans and the RuleWright migration guides) are historical records. GR-9 checks
that each is marked complete and leaves it as it is.

**Checkpoint B.** The ledger has no open row. Every ADR has a grounded status. The doc-reference guard and the
full suite pass, and the docs read as one consistent, shorter set.

## Risks

| Risk | Mitigation |
|---|---|
| A generic mechanism was only ever tested through the pack, and loses coverage | RX-2's old-to-new test map, reviewed before RX-4 |
| A RuleWright or TexWright import breaks | Both repos are scanned again (read-only) before RX-4 |
| Engine logic that is really domain logic hides in a generic module | RX-0 looks for it. Anything found becomes a finding with an action, not a silent move |
| The ADR pass grows unbounded | Batches of 25. Each batch is a task with its own review |

## Decisions on the open questions (2026-12-06, the user)

1. The folder is `/Users/farhan/work/RuleWright-reference`.
2. The domain data does not stay on the laptop: it moves to a GCS folder, and is brought back when work on
   RuleWright resumes (RX-5).
3. ADRs only about the contract domain move to the new folder, and the engine's index keeps a one-line stub, so ADR
   numbers stay stable.
4. The new folder starts as a fresh git repo, and its README names the engine commit it was cut from.

## Found along the way (owner, action)

- **Support openai 3 (engine).** The engine is bounded to `openai<3` (RX-3a). Porting `models.seam._LoopLocalAsyncClient`
  to openai 3's HTTP layer (httpx2), tested on both majors, lifts the bound. Its own task, after this plan or when a
  product needs openai 3. RuleWright and TexWright hold openai 2.54 in their locks today.
  **Done 2026-12-16:** the client now subclasses openai's own `DefaultAsyncHttpxClient` (httpx under 2, httpx2 under
  3); the bound is `openai>=2.26,<4`. Measured on openai 2.44, 3.0.0 + langchain-openai 1.5.0 and 3.71 +
  langchain-openai 1.8.10: the event-loop tests, the hermetic suite on 3.71, and live calls on two loops. Found along
  the way (langchain-openai 1.8 brings langchain-core 1.9): core now reports a cancelled model call to `on_llm_error`
  with its `CancelledError`, so the harness recorder closed a cut-off attempt as an error; it closes it as abandoned
  again (`harness.models`). langchain-openai 1.8 raises its own subclass of `openai.BadRequestError`, which the
  seam's error handling still catches.
