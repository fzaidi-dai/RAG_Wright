# Note for RuleWright: the engine's reference pack is gone

**What changed (engine, ADR-0150, on `main`).** The contract and compliance reference pack left the engine, as did
`rag_wright.api.load_reference_pack` and `reference_pack`. It lives on as a separate project, the RuleWright
reference implementation (package `rulewright_reference`). Your own copy, `rulewright.packs`, is not affected. The
full list is `docs/specs/engine-slimming/migration.md` in the engine.

**What breaks in RuleWright, and the change for each**

1. **Declare four dependencies.** The engine no longer installs `docling-graph`, `laya`, `pyshacl` or
   `google-cloud-storage`. RuleWright imports all four and declares none of them, so after its next sync they are
   gone:
   - `docling_graph` in `src/rulewright/packs/contracts/capabilities/dg_extraction.py`;
   - `laya` in `src/rulewright/packs/contracts/spans/dim_classifier.py`;
   - `pyshacl` in `src/rulewright/packs/contracts/spans/symbolic_validation.py`;
   - `google.cloud.storage` in `src/rulewright/packs/contracts/corpus/gcs_ingestion.py` and
     `src/rulewright/storage.py`.

   Add `docling-graph[templategen]>=1.9.1`, `laya>=0.3.22`, `pyshacl>=0.40.1` and `google-cloud-storage>=3.13.1`
   to `pyproject.toml`. `scikit-learn` is already declared.
2. **Retire the port's parity test.**
   `tests/test_our_pack_is_registered.py::test_OUR_CATALOG_IS_THE_REFERENCE_CATALOG_SLUG_FOR_SLUG` imports
   `load_reference_pack` (lines 55 and 67) to compare your catalog with the engine's copy, so it fails at import.
   That copy no longer exists, and the port it checked is finished. Remove the test, its docstring paragraph
   (line 4), and its entry in `MAY_NAME_THEIR_PACK` in `tests/test_our_pack_boundary.py` (line 209). The prose
   mentions in `tests/test_engine_registration.py:84` and `tests/test_engine_api_boundary.py` can stay as history.

**What keeps working, with no action**

- `typed_constraint_match_rank` now returns `RankedCandidate`. Your `r.clause_id` reads in
  `property_boosted_retrieval.py` (lines 114 and 116) still work, as a property.
- `ModelRole.FUNCTION_CLASSIFY` stays, for your `contract_ingestion_pipeline.py:1195`.
- The engine still strips `[Exception to the liability cap (inferred)]` from answer prose. It now does so through
  the generic `(inferred)` rule, so your `quality/answer_hygiene.py` detector sees no change.
- `openai` stays at 2.x: the engine now bounds it below 3. Your lock holds 2.54.
