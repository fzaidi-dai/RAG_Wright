# Grounding ledger (Part B: GR)

Every engine record checked against the code as it is, ADRs first. This file holds the method, the ADR status
model, and one row per finding. A finding is fixed in the same task; the ledger is what gets reviewed.

## Method

For each record:

1. **Read it in full.**
2. **List its checkable claims.** These are symbols, paths, defaults, figures, behaviours, and the decision itself.
3. **Ground each claim against the code.** Use graphify (`graphify query` / `graphify explain`) and read the source it
   names; never grep. Ground a library claim against the framework graph and the installed signature.
4. **Decide what the record is now.** An ADR is history: its decision is never rewritten. Only its status line, its
   links and its index entry change.

| The decision today | Status line |
|---|---|
| Holds as written | `accepted` |
| Holds, but a later ADR changed part of it | `accepted` with `**Amended by:** ADR-NNNN` |
| Replaced by a later ADR | `superseded` with `**Superseded by:** ADR-NNNN` |
| Was never built, or no longer applies and nothing replaced it | `retired`, with one sentence why |
| On hold, and may come back (the GraphWright and RLM-era decisions ADR-0052 parked) | `parked` with `**Parked by:** ADR-NNNN` |
| Still a proposal | `proposed` |
| Only about the contract or compliance domain | moved to the reference repo (see below) |

5. **Log every finding in the ledger below.** That includes a stale figure, a dead path, a contradiction with the
   code or with another record, a missing link, or a decision moved out. Each row gets an owner (engine,
   RuleWright or TexWright) and the action taken.

**A moved ADR** goes to the RuleWright reference repo's `docs/adr/` under the same number. It gets a row in
`docs/adr/moved.tsv`, with columns `number`, `title`, `status`, `date` and `moved_to`, so the engine's index and
every reference to it still resolve.

**Guards.** These enforce the model:
- `scripts/build_adr_index.py` generates the "All ADRs" table in `docs/adr/README.md` from the status lines.
- `tests/arch/test_adr_index.py` keeps that table current and holds every grounded ADR to the model. It also checks
  that every ADR number named resolves and that no number is missing.
- Each batch removes its ADRs from the test's `_NOT_YET_GROUNDED`, and GR-6 empties it.
- For the other records, `tests/arch/test_doc_references.py` keeps them naming only what exists.

## Status model (the line under each ADR's title)

```
**Status:** accepted · **Date:** 2026-12-06 · **Amended by:** ADR-0150 · **Related:** ...
```

- The `Status` field is one of `accepted`, `proposed`, `superseded`, `retired` and `parked`.
- `Date` is required. It is the decision's date, not the date of the grounding pass.
- `Superseded by` is required when the status is `superseded`, and `Parked by` when it is `parked`.
- Anything after the fields is free text. Keep it to the ADR's existing context line.

## Batches

| Task | Scope | Status |
|---|---|---|
| GR-1 | ADRs 0001-0025 | done |
| GR-2 | ADRs 0026-0050 | todo |
| GR-3 | ADRs 0051-0075 | todo |
| GR-4 | ADRs 0076-0100 | todo |
| GR-5 | ADRs 0101-0125 | todo |
| GR-6 | ADRs 0126-0149, the curated sections of `docs/adr/README.md`, and a cross-check that no two accepted ADRs contradict | todo |
| GR-7 to GR-12 | SPEC.md, tasks.md and plan.md, the doc set, the user guides, the skills, CLAUDE.md (see `plan.md`) | todo |

## Ledger

| # | Record and line | Kind | Evidence | Owner | Action |
|---|---|---|---|---|---|
| 1 | `docs/adr/README.md` (the opening) | wrong figure | said "137 ADR files (0001-0119 ... 0121-0139)"; the ADRs run to 0150 | engine | GR-0: replaced by a pointer to the generated table |
| 2 | ADR-0001 | contradicts-code | "MCP server framework: the official mcp SDK, not standalone fastmcp" but pyproject.toml:40 declares fastmcp>=3.4.6 and src/rag_wright/api/mcp.py:25 imports `from fastmcp import FastMCP` (graphify node FastMCP <- build_capability_mcp); switch made at MCP-PROTO (commit 4d16c19, 2026-08-07) | engine | GR-1: Amended by ADR-0008 (its addendum records FastMCP) |
| 3 | ADR-0001 | contradicts-record | no ADR of its own records the mcp->fastmcp switch; only ADR-0008's addendum names it | engine | GR-1: recorded via Amended by ADR-0008, owner engine |
| 4 | ADR-0001 | superseded | "spaCy covers NER plus dependency parsing" as a core dep; pyproject.toml:63-66 makes spaCy the optional `ner` extra (ADR-0121) | engine | GR-1: Amended by ADR-0121 |
| 5 | ADR-0001 | stale | layout lists subpackages `mcp`, `skills`; src/rag_wright/ has no `mcp` package (MCP lives at api/mcp.py; the pack's mcp moved out in ING-8c/ADR-0124 then ADR-0150) and adds api, pack_sdk, harness, ingestion, spans, evals | engine | GR-1: history, no edit |
| 6 | ADR-0001 | wrong-figure | framework index "~12.5k nodes"; graphify-out/framework/graph.json now has 54,235 nodes (PKGS grew, scripts/refresh_framework_graph.sh:23) | engine | GR-1: history, no edit |
| 7 | ADR-0002 | moved-domain | decision is only the contract validation corpus (CUAD + SEC EDGAR, 41 CUAD categories, EDGAR CIK registry); data/edgar absent, CUAD corpora and eval moved out (ADR-0150, commit 6588958 RX-4; RX-5 to GCS) | engine | GR-1: MOVE to RuleWright-reference docs/adr + docs/adr/moved.tsv row |
| 8 | ADR-0002 | superseded | query side of the corpus decision was already changed by ADR-0011 (CUAD not a retrieval benchmark, ACORD for queries) and the CIK registry by ADR-0067 (resolver is a plug-in) | engine | GR-1: note in moved.tsv status (suggest superseded/amended in the reference repo) |
| 9 | ADR-0003 | superseded | decision 3 kind table (hybrid_search/graph_query mcp_tool; parsing/embedding/reranking/fusion/generation function) no longer holds: ENGINE_CAPABILITY_SLUGS registry.py:66-78 has no hybrid_search/fusion/parsing/embedding/reranking (de-registered, ADR-0118) and generation is agent_skill manifests.py:174-175 (ADR-0041) | engine | GR-1: Amended by ADR-0041, ADR-0118 |
| 10 | ADR-0003 | superseded | "generation (FR-C.9) is a single slug" vs vision_to_text slug registry.py:77, manifests.py:199 (ADR-0014) | engine | GR-1: Amended by ADR-0014 |
| 11 | ADR-0003 | stale | the old banner said "SUPERSEDED - framing (ADR-0117/0118)" while the code keeps the decision; replaced by accepted+Amended, banner text kept as context | engine | GR-1: status line set |
| 12 | ADR-0003 | stale | GraphWright RegistryStore as consumer is parked (ADR-0052), ARD retained standalone (ADR-0052) | engine | GR-1: context kept, no edit |
| 13 | ADR-0004 | contradicts-code | N5 (NFKC unicode normalization) is not implemented; normalize_entity_name canonicalize.py:62-71 has no unicodedata step | engine | GR-1: record finding, owner engine (implement or note) |
| 14 | ADR-0004 | contradicts-code | C2 "similarity within blocks (token-set or edit-distance) above a threshold merges"; cluster_entities canonicalize.py:107-122 groups by exact normalized key only, similarity only flags (disambiguation.py:79,147) | engine | GR-1: record finding, owner engine |
| 15 | ADR-0004 | contradicts-code | R4 "recover the trailing specific name"; _strip_alias_clause canonicalize.py:56-59 keeps the name BEFORE the alias marker, drops the trailing alias | engine | GR-1: record finding, owner engine |
| 16 | ADR-0004 | contradicts-code | R5 minimum length not implemented (only empty key rejected, canonicalize.py:86-96) | engine | GR-1: record finding |
| 17 | ADR-0004 | superseded | R2 role words are now the domain's EntityRules passed in (canonicalize.py:74-84, PS-R5b, ADR-0066), and the T24 EDGAR-CIK link is a pluggable resolver (ADR-0067 P5c) | engine | GR-1: Amended by ADR-0067 |
| 18 | ADR-0005 | moved-domain | only about the CUAD/EDGAR relational golden set; eval/multihop.py and eval/golden/relational/set.json left the engine in 6588958 (RX-4) and exist in /Users/farhan/work/RuleWright-reference/eval/ | engine | GR-1: MOVE to the reference repo docs/adr + moved.tsv row |
| 19 | ADR-0005 | dead-reference | eval/multihop.py, eval/golden/relational/set.json, data/edgar/verification_set.json no longer in the engine | engine | GR-1: resolved by the move |
| 20 | ADR-0006 | superseded | role defaults are no longer these models; every role defaults to _PRODUCT_LLM qwen3.8-27b-modal-or profiles.py:113-124 (ADR-0039 -> ADR-0100) | engine | GR-1: Amended by ADR-0100 |
| 21 | ADR-0006 | contradicts-code | table says deepseek-v4-pro extra_body none, gemma none; code adds provider sort=throughput (profiles.py:136-138, ADR-0027) and disables reasoning on gemma's structured call (profiles.py:151-153, ADR-0032) | engine | GR-1: Amended by ADR-0027, ADR-0032 |
| 22 | ADR-0006 | superseded | query-side structured output moved to client-side tag parsing (ADR-0045); server-side path remains for ingestion/opt-in | engine | GR-1: Amended by ADR-0045 (old banner said SUPERSEDED, replaced; its text kept) |
| 23 | ADR-0006 | stale | the live proof tests/foundation/test_model_seam_structured.py:20,37 resolves models via model_for(role), which now returns the Qwen product LLM, so it no longer exercises DeepSeek V4 Pro / Qwen 3.7 Plus as its docstring claims | engine | GR-1: owner engine: fix the test or its docstring (GR follow-up) |
| 24 | ADR-0007 | superseded | server pin 26.7.1 -> 26.11.1 (docs/ArcadeDB_Local.md:9-22, ADR-0145); seam gains warm_vector_indexes/rebuild_vector_indexes (seam.py:148-151) | engine | GR-1: Amended by ADR-0145 |
| 25 | ADR-0007 | superseded | schema grows beyond the two vertex types: Span index (arcadedb.py:53,522,564-569, ADR-0025), Document/EmbeddedIn/AttachedTo (arcadedb.py:54-56, ADR-0124) | engine | GR-1: Amended by ADR-0025, ADR-0124 |
| 26 | ADR-0008 | stale | corpus scope "vector pages only; broader SQL grounding deferred" - docs/vendor/arcadedb/ now also holds arcadedb-buckets-schema.md (added 2026-07-30) and arcadedb-sql-rebuild-index.md (PS-67, ADR-0145), applying this same policy | engine | GR-1: history, no edit |
| 27 | ADR-0008 | stale | the AST package list in Context (7 packages) is now 19 in PKGS (refresh_framework_graph.sh:23) | engine | GR-1: history, no edit |
| 28 | ADR-0009 | stale | "PARKED (ADR-0052)" banner, but ADR-0052 (decisions 1-3) parks GraphWright only; the RLM chunker is live: rlm_chunking.py:817 SeamBoundaryDiscoverer is chunk()'s default, build_ingestion defaults to StructuralModelFallbackDiscoverer (ingestion/builder.py:179) and takes a product's chunk_discoverer (builder.py:788-798) | engine | GR-1: banner replaced by status line accepted, Amended by ADR-0058 |
| 29 | ADR-0009 | contradicts-record | docs/adr/README.md curated section (L59, L66) still lists 0009 as parked | engine | GR-1: GR-6 (curated sections) |
| 30 | ADR-0010 | superseded | pyproject.toml:54 now pins transformers>=5.4,<5.9; ADR-0114 (Consequences, dependency upgrade) moved transformers 4.57 -> 5.8.1 | engine | GR-1: status superseded by ADR-0114 |
| 31 | ADR-0010 | contradicts-code | the reranker no longer uses FlagEmbedding: BGEReranker is sentence_transformers.CrossEncoder (capabilities/reranking.py:66-104), commit d06ec1b fix(PS-56) "the BGE reranker scores again on transformers 5" (no ADR for PS-56) | engine | GR-1: noted in status context |
| 32 | ADR-0010 | stale | flagembedding>=1.4.0 still declared (pyproject.toml:35), used only by BGEM3FlagModel in capabilities/embedding.py:103-105 | engine | GR-1: none (still needed) |
| 33 | ADR-0010 | moved-domain | superseding ADR-0114 is a contract clause-classifier ADR, likely a MOVE candidate in GR-5; its number must stay resolvable via moved.tsv | engine | GR-1: owner GR-5 |
| 34 | ADR-0011 | moved-domain | decision 1-2 are about the CUAD and ACORD corpora and GATE-2 of the contract domain (ADR-0150 moved the pack and its evals) | engine | GR-1: MOVE to RuleWright-reference docs/adr/0011 + moved.tsv row |
| 35 | ADR-0011 | dead-reference | eval/gate2_hybrid_rerank.py no longer exists (eval/ holds only embedded_eval.py, ingestion_live_smoke.py, segmenter_eval.py, unit_grouper_eval.py) | engine | GR-1: resolves on move |
| 36 | ADR-0012 | superseded | the three extractors of Consequences (SpacyNerExtractor, ContractExtractor, LlmEscalationExtractor) were retired by ADR-0035 (commit 231e2f0 CAP-REG-4); graphify has no node for any of them | engine | GR-1: Amended by ADR-0035 |
| 37 | ADR-0012 | superseded | point 4 (en_core_web_sm wheel-URL pin) by ADR-0121; load_spacy_model at src/rag_wright/util/spacy_model.py:29 honours RAG_SPACY_MODEL but is called only by its tests | engine | GR-1: Amended by ADR-0121 (README curated L40 already says so) |
| 38 | ADR-0013 | superseded | the strategy is now an injected EntityResolver seam and EDGAR-CIK is one pack implementation (ADR-0067 decision 3 / P5c; registry.py EntityResolver docstring) | engine | GR-1: Amended by ADR-0067 |
| 39 | ADR-0013 | stale | "T8 registry", "EDGAR CIK" are contract-domain specifics that left with the pack (ADR-0150) | engine | GR-1: none (history) |
| 40 | ADR-0014 | stale | "PARKED (ADR-0052)" banner, but ADR-0052 decision 3 keeps ARD standing independent of GraphWright, and both slugs are live: ENGINE_CAPABILITY_SLUGS (capabilities/registry.py:65-77), manifests (capabilities/manifests.py:174 generation, :199 vision_to_text), vision_to_text() (capabilities/vision_to_text.py:70) | engine | GR-1: banner replaced, status accepted |
| 41 | ADR-0014 | contradicts-code | registry.py:59-61 comment still says "FR-C.9 is a single slug (generation): reasoning, generation, and vision-to-text are one capability" | engine | GR-1: fix the comment (owner engine, GR doc pass) |
| 42 | ADR-0014 | contradicts-record | README curated L60 lists 0014 as parked | engine | GR-1: GR-6 |
| 43 | ADR-0015 | contradicts-code | banner claimed "there is no interpreter or dynamic-dispatch runtime in this repo"; build_rlm_agent (src/rag_wright/skills/rlm/agent.py:249) builds a deep agent with CodeInterpreterMiddleware over rlm_decomposer + rlm_slice_worker, rlm_interpreter_session (agent.py:61); used by SeamSliceExtractor in rlm_synthesize (capabilities/rlm_synthesis.py:186) and SeamBoundaryDiscoverer (rlm_chunking.py) | engine | GR-1: banner replaced, status accepted |
| 44 | ADR-0015 | superseded | deepagents==0.6.12 pin relaxed to >=0.7.15 (pyproject.toml:31; ADR-0112 "Amends: ADR-0015") | engine | GR-1: Amended by ADR-0112 |
| 45 | ADR-0015 | stale | agent.py:15 docstring still says "the pinned deepagents==0.6.12" | engine | GR-1: fix docstring (owner engine) |
| 46 | ADR-0015 | contradicts-record | ADR-0120 (the renumbered duplicate 0015) and ADR-0018/0020 carry the same false "no interpreter runtime" banner -> fix in their batches (GR-1 0018/0020, GR-5 0120); README curated L50 lists 0015 as parked | engine | GR-1: GR-6 |
| 47 | ADR-0016 | stale | "PARKED (ADR-0052)" banner; all four fail-if-absent tests exist: recursion tests/capabilities/test_rlm_method.py:165/186, tool :281, skill :309, fan-out vs sequential :338/:350; synthesis descent tests/capabilities/test_rlm_synthesis.py:166, tool :184 | engine | GR-1: banner replaced, status accepted |
| 48 | ADR-0016 | contradicts-record | README curated L61 lists 0016 as parked | engine | GR-1: GR-6 |
| 49 | ADR-0017 | contradicts-code | banner claimed no dynamic-dispatch runtime; it exists (skills/rlm/agent.py) | engine | GR-1: banner replaced |
| 50 | ADR-0017 | stale | no engine code reads the flag (graphify: only the validator and the test reference it); its consumer, GraphWright's applier, is parked by ADR-0052; "T15 stays held" is historical | engine | GR-1: none (noted in status context) |
| 51 | ADR-0017 | contradicts-record | README curated L52 lists 0017 as parked | engine | GR-1: GR-6 |
| 52 | ADR-0018 | contradicts-code | old banner said "PARKED (ADR-0052) ... there is no interpreter or dynamic-dispatch runtime in this repo", but build_rlm_agent (src/rag_wright/skills/rlm/agent.py:249) defaults system_prompt to method_prompt() (agent.py:176), exactly as decided | engine | GR-1: status set to accepted, false banner dropped |
| 53 | ADR-0018 | contradicts-record | ADR-0052 never mentions RLM (only parks GraphWright), so "Parked by ADR-0052" has no source | engine | GR-1: not used |
| 54 | ADR-0018 | stale | the GraphWright W10 cross-repo note in Consequences is parked with GraphWright (ADR-0052) | engine | GR-1: body left as history |
| 55 | ADR-0019 | contradicts-code | old banner said parked/"not treated as part of the current supported surface", yet rlm_chunking and rlm_synthesis are still registered with ARD manifests (src/rag_wright/capabilities/manifests.py:111,145) and the decision holds in the tests (test_rlm_chunking.py has no recursion gate; test_rlm_synthesis.py test_synthesis_descent_recurses_past_depth_one keeps it) | engine | GR-1: accepted, banner dropped |
| 56 | ADR-0019 | stale | the RLM chunker (SeamBoundaryDiscoverer, rlm_chunking.py:196) is no longer the production default: build_ingestion and chunk_texts default to StructuralModelFallbackDiscoverer (rlm_chunking.py:820-835, "RLM ... is a FUTURE escalation"); chunk() still defaults to SeamBoundaryDiscoverer (_chunk_prepare, rlm_chunking.py:817) | engine | GR-1: noted, decision about test gating unaffected |
| 57 | ADR-0020 | contradicts-code | old banner said parked and "no interpreter ... runtime in this repo", but _INTERPRETER_SEMAPHORE = BoundedSemaphore(1) and rlm_interpreter_session() are live and load-bearing (src/rag_wright/skills/rlm/agent.py:48-91, comment cites ADR-0020), used by SeamBoundaryDiscoverer.discover and SeamSliceExtractor.extract (graphify edges) | engine | GR-1: accepted; a parked status here would invite removing the lock |
| 58 | ADR-0020 | dead-reference | eval/gate1_chunker_ab.py and eval/gate2_hybrid_rerank.py left the engine in RX-4 (commit 6588958, ADR-0150) | engine | GR-1: body left as history |
| 59 | ADR-0021 | contradicts-record | old banner said "SUPERSEDED (ADR-0117/0118)", but ADR-0117 "Supersedes nothing" (0117:5) and ADR-0118 only supersedes 0117's adapter dict (0118:6) | engine | GR-1: status accepted, Amended by ADR-0118 |
| 60 | ADR-0021 | contradicts-code | capabilityInterface is still emitted: CapabilityInterface + NOMINAL_TYPE_VOCABULARY (14 names) in src/rag_wright/capabilities/ard.py:145-200, RegistryEntry.capability_interface ard.py:225, declared on rlm_chunking, rlm_synthesis, generation, vision_to_text (manifests.py:131,165,189,217); test_governed_capabilities_declare_the_confirmed_interface exists (tests/capabilities/test_manifests.py:166) | engine | GR-1: accepted |
| 61 | ADR-0021 | wrong-figure | "All 14 governed manifests" is now 4: ADR-0118 (EP-CORE-1a commit 26f1d6c, EP-CORE-1b-iii 6748510) de-registered hybrid_search, chunk_read, reranking, graph_query, fusion, parsing, embedding, graph_extraction, entity_disambiguation, entity_resolution from ARD | engine | GR-1: recorded as Amended by ADR-0118 |
| 62 | ADR-0021 | stale | its only consumer (GraphWright's checker) is parked (ADR-0052) | engine | GR-1: kept in the status text |
| 63 | ADR-0022 | superseded | ADR-0025 states "The FR-K embedding-free OKF navigation experiment (T45-T50) is superseded and shelved" (0025 Consequences) | engine | GR-1: Superseded by ADR-0025, Related ADR-0046, ADR-0127 |
| 64 | ADR-0022 | dead-reference | temp/okf_spec_delta_and_tasks.md, temp/okf_category_diag.py, eval/reachability.py, eval/ablation.py (deleted by ADR-0127) | engine | GR-1: body left as history |
| 65 | ADR-0023 | superseded | the OKF experiment it served was shelved (ADR-0025) and ModelRole.OKF_ENRICHMENT was deleted by ADR-0127 (0127 Decision; graphify: no OKF_ENRICHMENT node); nothing replaced the role | engine | GR-1: retired with that reason |
| 66 | ADR-0023 | dead-reference | okf/enrich.py SeamClassifier, temp/okf_enrich_model_bench.py | engine | GR-1: body left as history |
| 67 | ADR-0024 | superseded | okf_navigate and tools.judgeBodies deleted by ADR-0127 (capabilities/okf_navigate.py, skills/okf_navigate/ gone) | engine | GR-1: retired |
| 68 | ADR-0024 | contradicts-record | old banner said "SUPERSEDED / RETIRED (ADR-0025, ADR-0046)" without naming ADR-0127, the record that actually deleted the code | engine | GR-1: ADR-0127 added to Related |
| 69 | ADR-0025 | superseded | decision 2 (precomputed FUNCTION classifier as a retrieval gate) retired by ADR-0047 | engine | GR-1: Amended by ADR-0047 |
| 70 | ADR-0025 | superseded | clause<->span identity changed by ADR-0103 ("Clause↔span identity (ADR-0025 change)", 0103:20) | engine | GR-1: Amended by ADR-0103 |
| 71 | ADR-0025 | dead-reference | contracts/ontology.py ClauseCategory, function_classifier.py, scripts/train_legalbert_function.py (moved in RX-4, commit 6588958), data/models/legalbert_function | engine | GR-1: body left as history |
| 72 | ADR-0025 | moved-domain | the ACORD/CUAD function classifier and contract property relations now live in the RuleWright reference project (ADR-0150) | engine | GR-1: not a MOVE because the generic span store and span_id identifier the engine still relies on come from this ADR |
| 73 | ADR-0002, ADR-0005, ADR-0011 | moved-domain | only about the contract corpus (CUAD, EDGAR), its relational gold set and ACORD retrieval queries; their evals and data left in RX-4 and RX-5 | engine | GR-1: moved to the reference repo's docs/adr/; rows in docs/adr/moved.tsv |
| 74 | ADR-0011 decision 3 | moved-domain | its general rule (queries generated from answer spans are circular) was in no engine doc | engine | GR-1: added to the creating-evals skill's anti-patterns before the move |
| 75 | src/rag_wright/capabilities/registry.py:59-61 | contradicts-record | said FR-C.9 is one slug; ADR-0014 split it into generation and vision_to_text, both registered | engine | GR-1: comment corrected |
| 76 | src/rag_wright/skills/rlm/agent.py:15 | stale | said deepagents is pinned at 0.6.12; pyproject requires >=0.7.15 | engine | GR-1: docstring says where the claim was grounded and that it was not re-checked |
| 77 | pyproject.toml:40 | contradicts-record | called the RLM interpreter a parked surface (ADR-0052); ADR-0052 never mentions RLM and the interpreter runtime is live | engine | GR-1: comment corrected |
| 78 | tests/foundation/test_model_seam_structured.py docstring | stale | said it tests DeepSeek V4 Pro and Qwen 3.7 Plus; the roles resolve to the product model since ADR-0100 | engine | GR-1: docstring corrected |
| 79 | docs/adr/README.md curated sections | contradicts-record | list ADR-0009, 0014-0020 as parked by ADR-0052; ADR-0052 never mentions RLM | engine | GR-6: rewrite the curated sections |
| 80 | ADR-0004 | contradicts-code | four rules (N5, C2, R4, R5) never built as written | engine | GR-1: ADR-0151 records the rules as built (the user chose this over changing the code); ADR-0004 Amended by ADR-0151 |
| 81 | src/rag_wright/corpus/canonicalize.py `normalize_entity_name` | defect | every character outside a-z and 0-9 becomes a space, so a non-ASCII letter splits a name: "Société Générale" keys as `soci t g n rale`; entity matching is unreliable for non-English names | engine | proposed fix, its own task: fold to ASCII (NFKD, drop combining marks) before keying, with tests from such names; not changed in GR-1 |
