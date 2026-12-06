# RX-0 inventory: what leaves the engine, what stays, what changes

Date: 2026-12-06. The per-file record is [`inventory.tsv`](inventory.tsv): one row per file, with its class, its
destination and the evidence. [`check_inventory.py`](check_inventory.py) proves that every file tied to the pack is
listed exactly once. Current result: 516 files expected, 546 listed, none missing, none duplicated. The 30 extra
rows are domain tests that do not import the pack.

**How it was made.**
- An abstract syntax tree (AST) scan found every `rag_wright.packs` import or string.
- Each file was then read and classified by its content: every test body, script entry point and doc section,
  never the file name alone.
- A scratch copy of the repo was run with `src/rag_wright/packs` deleted, to see what actually breaks.

## Counts

| Area | move | split | rewrite | keep-edit | keep |
|---|---|---|---|---|---|
| the pack (`src/rag_wright/packs`) | 114 | | | | |
| tests | 111 | 28 | 18 | | 18 (some with edits, named in the row) |
| scripts | 104 | | | 5 | 16 |
| eval | 34 | | | 2 | 3 |
| examples | | | | 1 | 2 |
| docs (outside ADRs, specs, archive, generated API; with README, CHANGELOG, CLAUDE.md) | 19 | 1 | | 24 | 18 |
| shipped skills (every file) | | | | 12 | 16 |

The classes mean the following:
- **move**: the file goes to `/Users/farhan/work/RuleWright-reference/`. Pack modules are renamed under
  `src/rulewright_reference/`, because they can no longer live in the `rag_wright` namespace.
- **split**: some of the file's tests or sections stay and some move. The row names which go where.
- **rewrite**: a test of generic engine code that uses the pack only as data; it moves onto a neutral fixture in
  RX-2.
- **keep-edit**: an engine file that names the pack and must be reworded.

ADRs are not in this count. GR-1 to GR-6 mark the domain-only ones as Moved.

## What the scratch run showed (pack deleted)

1. **The suite does not start.** `tests/conftest.py:21-23` calls `load_reference_pack()` at import. That call also
   registers the engine's own capabilities (`jev_decision`, `generation`), and some generic tests have silently
   relied on it, for example `tests/capabilities/test_jev_decision.py:66`.
2. **With conftest patched to register `engine_capabilities()`:**
   - 125 test files (about 1,050 of 3,260 tests) fail to collect;
   - of those that run, about 66 fail for real, mostly generic API tests that use pack capability names as their
     example (`test_invoke`, `test_mcp`, `test_usage`, `test_manifests`).
3. **The import-linter self-check raises** on contracts whose source module is gone.

## Generic engine code that carries the domain (new task RX-2b)

These are findings in the engine's own code, outside the pack. Each needs its own fix, because moving files does
not remove them.

| Where | What | Proposed action |
|---|---|---|
| `src/rag_wright/capabilities/manifests.py:288-312` | `_REFERENCE_PACK_MODULES`, `reference_pack()` and `load_reference_pack()` import the pack by string, so the import-linter never saw the dependency | remove all three (RX-4); `load_pack` stays |
| `src/rag_wright/capabilities/answer_generator.py` | formats the contracts pack's evidence annotations (`[Exception ...]` carve-outs, `[dimension=value]` groups, `[auto-tag:]`) and adds a prompt line about carve-outs | move the formatting behind a pack-supplied hook, or into the pack if no generic caller needs it; ground first |
| `src/rag_wright/capabilities/retrieval_core.py` | `RankedClause`, `DenseScoredClause`, `clause_id`, routing over clause "functions" with a `NONE` sentinel; its neutrality test checks a stale path | keep `typed_constraint_match_rank` as it is (both RuleWright and TexWright call it); give the types neutral names, keeping the old names as aliases; fix the neutrality test |
| `src/rag_wright/models/profiles.py` | `ModelRole.FUNCTION_CLASSIFY` exists only for the clause-function classifier | **keep**: RuleWright's pipeline calls it (`contract_ingestion_pipeline.py:1195`); record in GR |
| `src/rag_wright/store/arcadedb.py:1237` | `add_affiliation_edges`, a contract-domain backfill on the generic store | not used by RuleWright or TexWright; move it with `scripts/backfill_affiliations.py` into the new project as a store helper |
| docstrings in `corpus/http.py`, `models/weights.py`, `contracts/identifiers.py:138`, `contracts/graph.py`, `api/config.py`, `api/documents.py` | name moved scripts and pack paths | reword (they render into `docs/api/`) |

**Generic-shaped code inside the pack.** These leave with the pack unless promoted:
- `arun_corpus_ingestion` and its `CorpusAdapter`;
- the async `JobStore` and `submit_ingestion`;
- the MCP tenant guard in `session_store.py`.

The engine already has resumable ingestion (`build_ingestion` with `checkpointer` and `run_id`, LGI) and its own
`IngestionReport`, so the proposal is **not to promote** any of them. RuleWright has its own copies. If a doc or a
generic test turns out to need one, it becomes a finding.

## Dependencies only the pack uses

`docling-graph[templategen]`, `google-cloud-storage`, `laya`, `pyshacl` and `scikit-learn` are imported only
inside the pack (AST scan of `src/`). Dropping them slims the install, but RuleWright imports four of them, and
declares only `scikit-learn`:
- `docling_graph`;
- `laya`;
- `pyshacl`;
- `google.cloud.storage`, in its own `storage.py`.

RuleWright gets them today only because the engine declares them. TexWright declares `pyshacl` and
`google-cloud-storage` itself.

**Decided (D1, the user, 2026-12-06).** The five dependencies are dropped from the engine in RX-4, and RX-6 carries a note telling RuleWright to declare `docling-graph`, `laya`, `pyshacl` and `google-cloud-storage`. The `docling_graph` and `pyshacl` framework-index entries and the `fleet` pytest marker go too.

## Consumer impact (read-only scans of both repos)

- **RuleWright.** `tests/test_our_pack_is_registered.py:55`
  (`test_OUR_CATALOG_IS_THE_REFERENCE_CATALOG_SLUG_FOR_SLUG`) compares RuleWright's catalog against
  `load_reference_pack()`. It fails when the name goes. The test belonged to the port, which is finished, so
  RuleWright retires it, together with its entry in `test_our_pack_boundary.py:209`. A note for you to relay comes
  with RX-6.
- **TexWright.** `tests/test_phase0_guards.py::test_the_engine_surface_matches_the_committed_snapshot` fails on any
  change to the surface, by design. It regenerates the snapshot when it adopts the release. Nothing else uses the
  pack.

## Coverage that needs a new home

- `tests/evals/test_scorer_parity.py` is the only proof that the generic `score_*` functions reproduce published
  numbers, and it runs on CUAD, ACORD, EDGAR and ContractNLI outputs. It moves to the new project, where those
  outputs live. The engine keeps its unit tests of each scorer (`test_scorers_a` to `d`).
- `eval/segmenter_eval.py` and `eval/unit_grouper_eval.py` evaluate the engine's default hooks, and drop their
  contract comparison leg.
- `tests/capabilities/test_rlm_chunking.py:430` reads a CUAD parse from `data/`. It gets a committed fixture
  instead.

## data/ (RX-5, to Google Cloud Storage)

| Moves to GCS (domain) | Size |
|---|---|
| `data/models`: the Laya clause heads 12 GB, SetFit 2.0 GB, SetFit clause 2.1 GB, LegalBERT function 419 MB, and others | 16 GB |
| `data/arcadedb_backup_26.7.1` (copies of the same databases) | 1.1 GB |
| `data/arcadedb` domain databases: `ragwright_cuad_full`, `ragwright_prod1`, `ragwright_prod1_async` | about 1.1 GB |
| `data/cuad` 339 MB, `data/cache` 275 MB, `data/acord` 68 MB, `data/prod1_corpus`, `data/edgar`, `data/compliance`, `data/gate1_cache`, `data/gate2_cache` | about 720 MB |
| `data/eval`: `residual_gate`, `taxonomy_gaps`, `acord_unify`, `contract_parity`, `golden.json`, `jev_variance`, `judge_gold`, `okf_gold`, `contractnli_*` | |

| Stays (engine) | Why |
|---|---|
| `data/eval/ingestion_live`, `embedded`, `segmenter`, `unit_grouper`, `harness-decisions` | outputs of the engine's own evaluations; built from TexWright's client files, so private and never committed |
| ArcadeDB `model_server_example`, `ragwright_journey_incidents` | engine examples and journey tests |
| ArcadeDB `quickstart_demo` | recreated by the quickstart, which RX-1 rewrites |
| ArcadeDB `ragwright_test_ps63_ensure_edges` | a test database left over from PS-63; proposed for deletion in RX-5 (asked first) |

## Changes to the plan

- **RX-2b (new): the domain in generic code.** The table above, before RX-4.
- **D1 (above): dependencies.** Dropped in RX-4, with a note for RuleWright in RX-6.
- RX-4 also covers:
  - the import-linter contracts (two move to the new project, three lose `rag_wright.packs`);
  - `testpaths`;
  - `scripts/verify_wheel_install.sh` (its `.ttl` check is already broken today);
  - `scripts/publish_manifests.py`;
  - regenerating `docs/api/`.

## RX-2 results (2026-12-06)

The generic tests no longer depend on the pack. [`rx2_test_map.tsv`](rx2_test_map.tsv) maps each of the 508
original tests in the 52 affected files:
- 289 unchanged;
- 95 rewritten onto neutral data;
- 124 moved verbatim into 29 new `tests/**/*_reference_pack.py` files, which are listed in the inventory as `move`.

The review added a 30th pack file, `test_authoring_contract_reference_pack.py`. The engine's authoring-contract
checks now cover a catalog the test builds itself, so this copy keeps the same checks over the pack's own catalog.
The review also made the two moved source scans find the pack wherever it is installed, and fail on an empty scan.

Three tests were added so that nothing is lost:
- a scan of the pack's source for `ws._store`, split from a guard that no longer scans it;
- one half of a mixed test, split into its own pack test;
- a verbatim copy of one test whose pack assertion was dropped from the engine's version.

A fourth addition: `test_every_spec_authors_and_publishes_a_valid_manifest` now runs over the engine's own
capabilities, so the pack's 28 manifests are checked in `tests/capabilities/test_manifests_reference_pack.py`.

**Proof.** [`without_pack.py`](without_pack.py) runs the kept tests with every `rag_wright.packs` import blocked,
and only the engine's own capabilities registered (the `RAG_TEST_WITHOUT_PACK=1` mode in `tests/conftest.py`):
2,159 passed, 76 skipped, 1 failed. The failure is `test_doc_references`, because 15 engine docs and the
`authoring-a-capability` skill still name the pack; RX-4 fixes them before the pack goes. With the pack: 3,117
passed, 131 skipped.

A comparison of collected test ids shows no test function lost (2,943 before, 2,946 after). The 24 fewer collected
items are the manifest parametrisation above, now checked in the pack file.

Two kept files still name the pack, and both change in RX-4:
- `tests/conftest.py`, the switch itself;
- `tests/api/test_capability_reexports.py`, which pins `load_reference_pack` on the API until RX-4 removes it.

**Findings, each with an owner (the engine) and an action:**

| Finding | Action |
|---|---|
| Engine docstrings and messages name pack paths: `api/config.py:58`, `api/documents.py:16,28`, `capabilities/manifests.py:140,251`, `capabilities/registry.py:64`, `capabilities/rlm_chunking.py:837`, `capabilities/remote_encoders.py:4`, `contracts/identifiers.py:121,139,148`, `store/arcadedb.py:588-597` | RX-2b |
| `tests/conftest.py:96-98` loads `.env` into `os.environ` for every later test, so results depend on test order. It hid that `test_vlm_ocr` needed `VLLM_API_KEY` (fixed in RX-2) | RX-4, which rewrites the conftest: load `.env` only for live-marked tests |
| `tests/arch/test_import_contracts.py`'s two violation proofs failed when run alone (they relied on an earlier test registering contract types) | fixed in RX-2: they lint a temporary config through the public `lint_imports`, and raise on a configuration error |
| The pack's async job store and runner (`JobStore`, `run_job`, `submit_ingestion`) are domain-free but leave with it, and with them their 16 tests | none: RX-0 decided not to promote them, because the engine's resumable ingestion (LGI) covers the need |
| The local `quickstart_demo` database has `Span` fields from before ING-8d | none: the quickstart recreates it on every run |

## RX-2b results (2026-12-06)

| Finding (RX-0) | What was done |
|---|---|
| `answer_generator` scrubbed the contracts pack's `[Exception ...]` framing, and its reasoning step spoke of carve-outs | The scrub now strips any bracketed framing marked `(inferred)`, the engine's own provenance concept (FR-S.4). RuleWright's `[Exception to the liability cap (inferred)]` stays covered, because its product relies on the engine for it, and a quoted `[Exception List]` now survives. The reasoning step says to weigh an inferred item as inferred; the carve-out wording already lives in the pack's own generation guidance. Live: the reasoned strategy on an `(inferred)` item answered `partial`, cited both items, and no framing reached the prose. |
| `retrieval_core` was clause-shaped | `RankedClause` became `RankedCandidate` with `candidate_id`. A read-only `clause_id` property keeps RuleWright's and TexWright's reads working. You decided to delete `candidate_routing` and `dense_rank_tiebreak` (with `CandidatePool`, `DenseScoredClause` and `DenseRanking`): nothing anywhere called them. Their two `cosine` tests stay, as `cosine` tests. |
| `ArcadeDBStore.add_affiliation_edges` | On reading, it is a generic idempotent backfill (entity nodes and relationship edges, each created only if absent). It was **renamed** `add_graph_edges_if_absent` and kept, not moved. Its test became `tests/store/test_add_graph_edges_if_absent.py`. |
| Docstrings and messages naming pack paths or moved scripts | Reworded in `api/config.py`, `api/documents.py`, `capabilities/manifests.py` (two places; `jev_decision`'s discovery text no longer names compliance), `capabilities/registry.py`, `capabilities/rlm_chunking.py`, `capabilities/remote_encoders.py` (it named a script MD-8 retired), `contracts/identifiers.py` (three), `store/arcadedb.py`, `models/weights.py` and `corpus/http.py`. `docs/api/` regenerated. |
| `ModelRole.FUNCTION_CLASSIFY` | Kept: RuleWright's pipeline calls it. |

The domain-vocabulary ratchet was lowered from 66 lines to 47 across the generic engine. Some of that drop records
earlier clean-ups the baseline had not caught up with. The lines left in the files RX-2b touched are SQL `clauses`
variables, provenance notes and the consumer example named on purpose.

## RX-4 results (2026-12-06)

The pack and everything that left with it are deleted from the engine: 413 files. Each one was first confirmed in
the reference repo's committed tree. Changes:
- `load_reference_pack` and `reference_pack` are gone from `rag_wright.api` and `capabilities.manifests`.
- The test conftest registers only the engine's own capabilities. A store test now restores `os.environ` after it,
  so `.env` no longer leaks into later tests (RX-2's finding).
- The `fleet` marker is gone, and so is `eval` from `testpaths`.
- Three import contracts went (the two pack contracts moved to the reference repo); the two harness contracts stay.
- D1: `docling-graph`, `google-cloud-storage`, `laya`, `pyshacl` and `scikit-learn` were removed. That exposed an
  undeclared dependency: the engine imports `rdflib` itself and had it only through `pyshacl`. It is now declared,
  and every engine module and every third-party import in `src/` was checked to resolve.
- The two kept evaluations lost their contract comparison legs.
- Kept scripts no longer default to CUAD data.
- 27 docs and 9 shipped skills were edited so they name only what exists and no longer say the engine ships a pack.
  The engine's worked examples are the quickstart and the incidents journey. The full rewrite is GR.
- Two more tests turned out to scan the pack's folder and moved to the reference repo:
  `test_packs_use_store_primitives.py`, and one test of `test_store_create_flag.py`.

| Check | Before RX-4 | After |
|---|---|---|
| Wheel | 1,077,964 bytes, 289 files, 114 pack files | 702,926 bytes, 175 files, none |
| Required dependencies in the wheel | 29 | 25 |
| Packages in `uv.lock` | 322 | 293 |
| Engine suite | 3,151 passed (with the pack) | 2,169 passed, 76 skipped |
| Engine live (`store`, `embed`, `parse`) | | 61 passed, 1 skipped; quickstart live passes |
| Reference repo against the slimmed engine | | 970 passed; contract and compliance live checks pass |

## RX-5 results (2026-12-06)

The domain data left the laptop for `gs://dreamai-pocs-ragwright-ingest`, through
[`move_data_to_gcs.py`](move_data_to_gcs.py). The engine's local `data/` went from 20 GB to 181 MB.
- **Uploaded:** 2.5 GB to `rulewright-reference-data/` (51,549 files, each checked present at its size).
- **Not uploaded:** the 16.6 GB of `laya`, `setfit` and `setfit_clause` models. The bucket already held them, one tar
  per model, under `models/reference-pack/v1/` (23 models, checked against the tars' sizes).
- **Databases:** `ragwright_cuad_full`, `ragwright_prod1` and `ragwright_prod1_async` were backed up through ArcadeDB
  to `rulewright-reference-data/arcadedb/` (688 MB, 19.5 MB, 0.3 MB), then dropped.
- **Restore:** the reference repo's `DATA.md` gives the commands and `DATA_MANIFEST.tsv` every file.
- **Stays (the engine's own):** `data/eval/{embedded,harness-decisions,ingestion_live,segmenter,unit_grouper}`, and
  the databases `quickstart_demo`, `model_server_example` and `ragwright_journey_incidents`.
- **Also dropped:** two leftover scratch databases, `ragwright_test_ps63_ensure_edges` and `ragwright_discover_live`;
  the tests that create them recreate them on their next run.
- **After the move:** the engine suite passes (2,169), and so do its live store and parse tests (55, 4 skipped).
