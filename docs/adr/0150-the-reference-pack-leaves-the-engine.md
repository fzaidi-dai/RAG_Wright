# ADR-0150: The contract and compliance reference pack leaves the engine

**Status:** accepted · **Date:** 2026-12-06 · **Supersedes:** ADR-0052 decision 4 (domain assets stay as a reference
domain pack) and the ING-8c addendum of ADR-0124 (the reference pack lives in `rag_wright.packs`). The rest of both
ADRs stands. **Related:** ADR-0067 (de-domaining), ADR-0128 (the public tiers), RuleWright ADR-0025 (RuleWright owns
its domain), `docs/specs/engine-slimming/plan.md` (RX)

## Context

ADR-0052 kept the contract and compliance assets in the open engine as its runnable worked example, and ADR-0124
(ING-8c) placed them in `rag_wright.packs.contracts` and `rag_wright.packs.compliance`. That example has since been
superseded twice over:

- RuleWright ported the pack into its own `rulewright.packs`, and its test T-7.16 now refuses any
  `rag_wright.packs` import.
- TexWright, the second product, never imported it.

What the example still costs the engine:

- 133 of 374 test files, 59 of 118 scripts, most of `eval/`, the quickstart and about 23 user docs lean on it.
- About 20 GB of local data (the contract corpora, their databases and the trained classifiers) serves only it.

The engine has become harder to read and to install for a domain that now lives elsewhere.

## Decision

1. **The reference pack, and everything that exists only for it, leaves the engine.** That covers its tests,
   scripts, evaluations, domain docs and domain skills. It goes to a separate project
   (`/Users/farhan/work/RuleWright-reference`, later its own repo), a uv project that depends on the engine. There
   it builds only on the public tiers, as any product does.
2. **The engine's worked example becomes a small neutral example it owns.** It sits under `examples/`, outside the
   contract domain. The quickstart and the generic tests use it. Docs may describe RuleWright and TexWright as
   examples in prose; they never import them.
3. **Nothing is lost.** Files are moved, not deleted. The domain data (contract corpora, their ArcadeDB databases,
   the trained classifier weights) moves to Google Cloud Storage with a manifest and a restore command. ADRs only
   about the contract domain are copied to the new project; each keeps a one-line stub in the engine's index, so
   ADR numbers stay stable.
4. **The import boundary stays, and gets simpler.** Generic engine code already imports no pack (ADR-0067, ING-8b).
   With no pack left, the import contracts that name `rag_wright.packs` are removed. A doc-reference check keeps
   engine docs from naming the moved pack.

## Consequences

- **A breaking change to the public surface.** `load_reference_pack` and the reference-only names leave
  `rag_wright.api`. Neither product calls them. A migration guide lists every name and what replaces it.
- **The engine's tests keep their coverage.** A generic mechanism tested through the pack is re-tested on the
  neutral example before the pack leaves, with a map from old test to new.
- **The new project is the reference implementation of RuleWright's domain.** RuleWright's own repo stays the
  product.
