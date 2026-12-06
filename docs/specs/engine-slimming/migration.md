# Migrating past the engine slimming (ADR-0150)

The contract and compliance reference pack left the engine. It lives on as the separate project
"RuleWright reference implementation" (package `rulewright_reference`). This page lists every change a product
built on the engine can notice, and what to do about each. All of it is on `main`; it ships in the next release,
which is a breaking one.

## Removed

| What | Use instead |
|---|---|
| `rag_wright.packs` (`packs.contracts`, `packs.compliance`, `packs.reference_seam`) | your own pack. The contract and compliance packs are `rulewright_reference.contracts` / `.compliance` in the reference project |
| `rag_wright.api.load_reference_pack()` | `load_pack("<your pack module>")`; the engine's own capabilities: `for m in engine_capabilities(): register_capability(m)` |
| `rag_wright.api.reference_pack()` (and the same names on `rag_wright.capabilities.manifests`) | `engine_capabilities()` plus your pack's own manifests |
| `retrieval_core.candidate_routing`, `CandidatePool`, `dense_rank_tiebreak`, `DenseScoredClause`, `DenseRanking` | nothing called them. For tie-breaking, `pack_sdk.cosine` |
| the `fleet` pytest marker | none in the engine; the reference project keeps it |

## Renamed

| Before | After | Compatibility |
|---|---|---|
| `retrieval_core.RankedClause` (`clause_id`) | `RankedCandidate` (`candidate_id`) | `.clause_id` still reads, as a property; `model_dump()` carries `candidate_id` only |
| `ArcadeDBStore.add_affiliation_edges` | `ArcadeDBStore.add_graph_edges_if_absent` | same behaviour: entity nodes and relationship edges, each created only if absent |

## Dependencies

- **No longer installed by the engine:** `docling-graph`, `google-cloud-storage`, `laya`, `pyshacl` and
  `scikit-learn`. If your code imports any of them, declare it in your own `pyproject.toml`.
- **Now declared by the engine:** `rdflib`, which it imports. You may have had it only through `pyshacl`.
- **Bounded:** `openai>=2.26,<3`. langchain-openai 1.8 accepts openai 3, whose HTTP layer the engine's per-loop
  client does not fit yet; until that port, a fresh resolve stays on openai 2.
- **No longer installed through the engine:** spaCy, which `docling-graph` pulled in. Named entity recognition
  (`util/spacy_model.py`) has always been the optional extra: `uv add 'rag-wright[ner]'`.

## Behaviour

- **The answer clean-up now strips any bracketed framing marked `(inferred)`** (an INFERRED fact, FR-S.4), not
  only the contract pack's `[Exception ...]`. A framing such as `[Exception to the liability cap (inferred)]` is still
  removed from answer prose. A bracket without `(inferred)`, such as a quoted `[Exception List]`, now survives.
- **The reasoned generation strategy's analysis step speaks of inferred items**, not of carve-outs. A domain that
  wants carve-out wording passes it as `guidance=`.
- **The `jev_decision` capability's discovery text no longer names compliance decisions.**
- **OCR verdicts reach the report (GR-3a, ADR-0155).** `DocumentReport.ocr_unreadable_pages` lists the pages to
  rescan. A DOCX, spreadsheet, HTML or markdown file is never judged by the OCR gate; a scanned page whose vision
  re-read agrees with the OCR is readable; a page still unreadable keeps its vision text and is flagged, and its text
  is dropped only when your `page_judge` rejects it (ADR-0157).
  New, optional: `IngestionTuning(page_judge=fn)`, where `fn(page, ocr_text, vlm_text) -> bool` is your rule for an
  escalated page (reject invented text, accept a data sheet); it replaces the engine's verdict. The verdict is
  cached with the parse, so clear the parse cache after changing the judge. Parse caches written before this keep
  their old verdict until re-parsed.

- **Entity keys keep non-ASCII names (GR-1a, ADR-0151 N5).** Accents on Latin letters fold ('Nestlé S.A.' keys as
  `nestle`, not `nestl`) and other scripts keep their letters ('Газпром' was rejected as a non-entity; it is now an
  entity). The same holds for the registry's `default_surface_key`. ASCII names key exactly as before. In a graph
  built before this, an UNLINKED entity with a non-ASCII name sits under its old key (`UNLINKED:nestl`); a
  re-ingest writes it under the new one, and `entities_by_name` finds both, so re-ingest to merge them.

- **A product declares its own company forms (GR-1b).** New, optional: `EntityRules(company_suffixes=("A/S",),
  company_prefixes=("ПАО",))`, passed to `disambiguate`, `resolve_entities` and `entities_by_name(ws, name,
  rules=)`. Without them keys are unchanged. `ResolvedRelationship` gains `source_key` / `target_key` (each
  endpoint's clustering key); the graph writer uses them for unlinked endpoints. A custom `Store` implementing
  `entities_by_name` takes the new keyword `rules=`.

- **PDF parses in worker processes (PS-30, ADR-0158).** New, optional: `IngestionTuning(parse_processes=N)`; the
  default 0 keeps the in-process parse. With workers, guard your ingest script with `if __name__ == "__main__":`.

## Docs and examples

- The quickstart (`examples/quickstart.py`, `docs/quickstart.md`) runs on a small neutral example of its own.
- `docs/reference-pack.md`, the contract pipeline explainers and the domain evaluation records moved to the
  reference project.
- Docs and shipped skills describe the contract domain in prose where it was the example.
