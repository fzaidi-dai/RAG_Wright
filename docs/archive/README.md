# Archive — superseded & historical material

This folder holds **superseded, delivered, or historical** documentation kept for the record. It is **not a source
of truth** and is **not shipped in the `rag-wright` package** (it lives at repo root, outside the wheel). Read it
only for history — how a decision was reached, what a since-delivered plan proposed, or a past run's numbers.

Nothing here reflects the current architecture by default: much of it predates the engine/product split and the
parking of GraphWright (ADR-0052). Where a document has been superseded, the superseding source is the current one
below.

## Where the current truth lives

- **What the engine is and guarantees:** `SPEC.md`; where the work is: `tasks.md` and `plan.md`
- **Architecture / concepts:** `docs/architecture.md`, `docs/concepts.md`
- **Building a new domain on the engine:** `docs/domain-adaptation/`
- **Decisions:** `docs/adr/` — every ADR with its status in `docs/adr/README.md`
- **Install / configure / quickstart / API reference:** `docs/installation.md`, `docs/configuration.md`,
  `docs/quickstart.md`, `docs/api/`

## Layout

- `plans/` — delivered build/design plans (their work has landed; see the ADRs they reference)
- `handoffs/` — cross-agent/session handoff logs (GraphWright-era and RuleWright-era issue logs)
- `results/` — historical benchmark/run reports
- `design/` — delivered engine-issue design notes
- `engine-issues/` — resolved numbered issue write-ups (each maps to an ADR)
- `architecture/` — the engine overview and the foundations-and-adding-a-domain guide, merged into
  `docs/architecture.md` and `docs/concepts.md` in engine-slimming GR-9
- `process/` — the engine's own build playbook (its live rules are in `CLAUDE.md`; a product's is the starter
  template's)
- `product/` — the migration-era seam guide (now `docs/domain-adaptation/product-seam.md`) and a pointer stub
- `proposals/` — delivered design proposals (they became ADR-0117 and the public API)
- `eval/` — dated model and provider studies on the contract corpus
- `misc/` — other superseded root/top-level docs, among them the task ledger of July to December 2026
  (`tasks-ledger-2026-07-to-2026-12.md`) and the original phased plan (`plan-v0.1.md`), archived in
  engine-slimming GR-8

Files are moved here with `git mv`, so `git log --follow <path>` recovers their full history.
