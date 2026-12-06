# ADR-0153: A few synchronous conveniences stay over the async core

**Status:** accepted · **Date:** 2026-12-06 · **Related:** ADR-0057 (the decision this amends), GR-3
(`docs/specs/engine-slimming/grounding-ledger.md`)

## Context

ADR-0057 made the engine async end to end and said its synchronous paths would be removed, `embed_chunks_sync`
included. The grounding pass (GR-3) found some still there: `embed_chunks_sync`
(`capabilities/embedding.py`, used only by tests), the `.invoke` of a runnable from `build_structured`,
`generate_answer` beside `agenerate_answer`, and the boundary discoverers' `discover()`. The remote query encoder
(`capabilities/remote_encoders.py`) still makes blocking `urllib` calls. Neither RuleWright nor TexWright calls any of
them, and every production path is async.

## Decision

They stay, as conveniences over the async core: a script, a test or a synchronous caller uses them, and each sits
over the same implementation as its async twin. New engine code is async first. Porting the remote encoder to async
HTTP is done only when a measured need (concurrent remote query encodes) asks for it.

## Consequences

ADR-0057 now carries **Amended by: ADR-0153**; its rule that the production paths are async stands.
