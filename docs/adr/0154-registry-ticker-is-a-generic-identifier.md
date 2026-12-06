# ADR-0154: The entity registry's `ticker` is a generic optional identifier

**Status:** accepted · **Date:** 2026-12-06 · **Related:** ADR-0067 (the decision this amends), GR-3
(`docs/specs/engine-slimming/grounding-ledger.md`)

## Context

ADR-0067 took the SEC assumptions out of the engine's schema. The grounding pass (GR-3) found one left in name:
`RegistryRecord.ticker` (`ontology/registry.py`), an optional field that `EntityRegistry.add` indexes as one more
lookup key beside the name and the aliases. RuleWright's EDGAR resolver fills it with stock tickers.

## Decision

The field stays. It is a generic optional short identifier, indexed like an alias: a ticker for listed companies, a
code or symbol for another domain, or empty. Folding it into `aliases` would change a public field RuleWright uses
for no behaviour gain.

## Consequences

ADR-0067 now carries **Amended by: ADR-0154**.
