# ADR-0149: Deploying on Modal is a shipped skill with three recipes, not a capability kind

**Status:** accepted · **Date:** 2026-12-05 · **Related:** ADR-0110 and ADR-0132 (the self-hosted model server),
ADR-0134 (skill placement), `docs/specs/modal-deployment/plan.md` (MD), TexWright's request
(`TexWright/docs/engine-requests/2026-12-05-no-skill-covers-deploying-a-products-web-app.md`)

## Context

Products on the engine deploy three shapes on Modal, each with an optional GPU: a model server (vLLM), a web app
(FastAPI and its built front end, sometimes with its stores) and a job that runs to completion. Only the model server
had a recipe and an API (`ModelServerSpec`, PS-19), and that only for Qwen. TexWright wrote a 528-line project skill
for its web app, nine tenths of it not about TexWright, and asked for one in the engine. The engine's own one-off
Modal scripts encode the rest, with workspace URLs and a password written in.

## Decision

1. **Deployment is not a capability kind.** A capability says what runs; where it runs is infrastructure. A
   deployed model server registers a model profile and is used through `model=`, as before. A web app and a job are
   the product's infrastructure and register nothing in the engine.
2. **One shipped skill, `deploying-on-modal-for-engine-products`.** Its `SKILL.md` holds the rules the three shapes
   share; each shape gets a recipe under its `resources/` and a template under `templates/`, each template executed
   on Modal and guarded by tests that parse its AST. The name leaves TexWright's own `deploying-on-modal` as it is.
3. **Modal-specific, host-neutral rules marked** "(any host)", rather than a second skill before a second host.
4. **A product's stores are one separable part of the web-app recipe**, so a product on managed databases skips it.
5. **No engine API for web apps or jobs**: a product deploys them with Modal's own CLI from its own scripts.

## Consequences

A new product starts from the skill and its templates instead of re-deriving TexWright's failures. The model server
becomes model-neutral in MD-6. The engine's one-off Modal scripts are retired in MD-8 once the templates replace them.
