# ADR-0163: Ontology derivation is one pipeline that proposes additions and schema entries, never edits

**Status:** accepted · **Date:** 2026-12-10 · **Related:** ADR-0066, ADR-0067, ADR-0119, ADR-0150 · **Plan:**
`docs/specs/ontology-registry-derivation/plan.md`

## Context

FR-C.8 reserves `ontology_registry_derivation` for deriving an ontology a domain does not have. Packs that already
exist also meet corpora holding entities they do not cover, and a product keeps its store mapping in reviewed decision
documents of its own (TexWright's `bridge-mapping.toml` and `shape-decisions.toml`), which no run may rewrite.

## Decision

1. **One pipeline.** Deriving is augmenting an empty seed. A Link stage decides, per candidate, whether it is already
   covered (a synonym), new and attached (with each relation decided), in conflict (review only) or uncertain.
2. **Proposals, never edits.** The seed pack is read-only; additions are emitted under the derivation's own namespace
   with evidence and confidence, and go through review.
3. **Schema proposals in the engine's vocabulary.** For every accepted term the store holds, the engine proposes the
   `eng:` bridge entries in a neutral structure; a product writes them into its own decision documents.
4. **A path without a model**: a deterministic importer for database schemas feeds the same proposal.
5. **An openly licensed gold set** (ePO, CPV 45, TED notices) so the eval lives in the engine.

## Consequences

The engine stays domain-free and never writes a product's files; augmentation and derivation share one eval with a
duplicate rate and attachment accuracy; a product adapts proposals to its own formats.
