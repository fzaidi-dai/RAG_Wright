# ADR-0151: Entity disambiguation keeps the rules it was built with

**Status:** accepted · **Date:** 2026-12-06 · **Related:** ADR-0004 (the rules this amends), ADR-0067 (the domain's
own entity rules), GR-1 (`docs/specs/engine-slimming/grounding-ledger.md`)

## Context

ADR-0004 set the normalize, reject and cluster rules of entity disambiguation. The grounding pass (GR-1) found four
of them were never built as written. The capability (`capabilities/disambiguation.py` over `corpus/canonicalize.py`)
has served every ingest since. Its conservative-merge bias (ADR-0004 C3 and C4) holds: ambiguous near-duplicates are
flagged for a human, never merged.

## Decision

The code is the decision. These four rules of ADR-0004 are replaced:

1. **N5 (Unicode normalization): accents folded, every script kept (GR-1a).** The key is case-folded, has the
   accents of Latin letters dropped ('Nestlé' keys as `nestle`, 'Ørsted' as `orsted`, 'Straße' as `strasse`), has
   surrounding quotes and brackets, apostrophes and stacked company-form suffixes stripped, and turns every run of
   characters that are not a letter, digit or mark of any script into one space. A name in another script keeps its
   letters ('Газпром' keys as `газпром`), and a mark that is part of a word there (a Japanese voicing mark, a Hindi
   vowel sign) stays. The registry's default surface key (`default_surface_key`) folds the same way. Before GR-1a a
   non-ASCII letter split the word ('Nestlé S.A.' keyed as `nestl`) and a name with no Latin letters keyed as empty
   and was rejected.
2. **C2 (similarity merges): replaced by exact keys.** Mentions cluster only when their normalized keys are equal.
   Similarity is used only to flag near-duplicates for a human (C4); it never merges.
3. **R4 (aliases): the name BEFORE the alias marker is kept.** "Acme Inc. d/b/a Brand" normalizes to "acme". A
   mention that is only an alias phrase normalizes to an empty key and is rejected.
4. **R5 (degenerate mentions): no minimum length.** A mention is rejected when it is empty after stripping, a
   template placeholder, a bare over-broad token, or one of the domain's role words or phrases (`EntityRules`,
   ADR-0067). There is no length floor.

5. **Company forms are partly the product's (GR-1b).** The built-in list covers common English and European
   forms. A product declares the rest as `EntityRules.company_suffixes` and `company_prefixes`, applied wherever
   a key is made: clustering, resolution (each relationship endpoint carries its key to the graph) and
   `entities_by_name(..., rules=)`.

## Consequences

ADR-0004 now carries **Amended by: ADR-0151**. If a corpus shows the missing rules are needed (encoding variants that
should merge, or short junk that slips through), each comes back as its own change, with a test from the failing
mention.
