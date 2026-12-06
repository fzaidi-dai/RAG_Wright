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

- The `Status` field is one of `accepted`, `proposed`, `superseded` and `retired`.
- `Date` is required. It is the decision's date, not the date of the grounding pass.
- `Superseded by` is required when the status is `superseded`.
- Anything after the fields is free text. Keep it to the ADR's existing context line.

## Batches

| Task | Scope | Status |
|---|---|---|
| GR-1 | ADRs 0001-0025 | todo |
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
