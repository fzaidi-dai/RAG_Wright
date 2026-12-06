# Product starter

Templates for a product repo built on the RAG_Wright engine. Copy them in, fill the placeholders, and run the
playbook's Phase 0 setup.

| File | Becomes |
|---|---|
| `CLAUDE.md.template` | `CLAUDE.md`: the working rules Claude Code reads every session |
| `playbook.md.template` | `playbook.md` in the product's `docs/` folder: the one-time setup and the engine dependency modes |
| `dependabot.yml` | `.github/dependabot.yml`: each engine release arrives as a CI-gated PR (released-product mode) |

## How to use

1. Copy the files to the paths above.
2. Fill every placeholder (table below) and delete each template's "FILL THESE FIRST" block.
   `rg '\{\{' CLAUDE.md docs/` must then return nothing.
3. Run the playbook's section 2 (Phase 0).
4. Load the `using-the-rag-wright-engine` skill and follow the engine's domain-adaptation guide.

## Placeholders

| Placeholder | Fill with |
|---|---|
| `{{PRODUCT_NAME}}` | the product's name |
| `{{PRODUCT_DOMAIN}}` | one line: what the product does |
| `{{ENGINE_DEP}}` | how you depend on the engine (playbook section 4): an editable `[tool.uv.sources]` path for local co-development, or `uv add 'rag-wright>={{ENGINE_FLOOR}}'` from PyPI |
| `{{ENGINE_FLOOR}}` | the minimum engine version, a `>=` floor (for example `0.21.0`) |
| `{{ENGINE_PATH}}` | where the engine repo is checked out (for example `../RAG_Wright`), for reading its docs |
| `{{ENGINE_LANE_PATH}}` / `{{ENGINE_DOCS_LANE_PATH}}` / `{{PROJECT_LANE_PATH}}` | the `graphify-out/` paths of the three grounding lanes |
| `{{STACK}}` | backend, front-end, model and infrastructure choices |
| `{{SPEC}}` / `{{PLAN}}` / `{{TASKS}}` | the spec, plan and task-ledger filenames |
| `{{REQ_SCHEME}}` / `{{AC_SCHEME}}` | requirement and acceptance id schemes (for example `PR-N` / `AC-N`) |
| `{{PROJECT_FRONTEND_SKILL}}` | your project-scoped UI skill, or `none` |
| `{{ARCADEDB_CONTAINER}}` | this product's ArcadeDB container name |
| `{{ARCADEDB_HTTP_PORT}}` / `{{ARCADEDB_BINARY_PORT}}` | host ports no other instance on the machine uses (the engine's test instance uses 2480/2424) |
| `{{PRODUCT_DEV_SKILL_SOURCES}}` | further skill folders you link from other repos, or `none` |

## What the templates assume

- Product → Engine, one way, through the three public tiers `rag_wright.api`, `rag_wright.pack_sdk` and
  `rag_wright.harness`. A need none covers is an engine request in the product repo's `docs/engine-requests/`.
- The engine ships no domain pack; the product authors its own `.ttl` pack and capabilities and registers them at
  startup with `load_pack`, plus the engine capabilities it uses (`engine_capabilities()`, `register_capability`).
- The product runs its own ArcadeDB and owns every database in it; the engine mediates access.
- The product owns its jobs around `build_ingestion` and declares its agents on the engine's harness.
- The engine's skills ship in the wheel and are linked per repo, never globally (ADR-0134). Its docs are in the
  engine repo, not the wheel.
