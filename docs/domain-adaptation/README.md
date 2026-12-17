# Building a product on the engine

The order a developer, or a coding agent, follows to build a product for a new domain (contracts, textiles,
tutoring) on the engine, from its spec to its deployment. Each phase says what it produces, the skills to load in
order, the docs to read and the gate that closes it. A domain is **configuration, a `.ttl` pack and capabilities**,
never an engine edit (ADR-0052, ADR-0066). Read [Concepts](../concepts.md) and [Architecture](../architecture.md)
first.

The dependency is one-way: the product depends on the engine package and never forks or edits it. It builds only on
the three public tiers: `rag_wright.api` (the product's seam), `rag_wright.pack_sdk` (the pack's code) and
`rag_wright.harness` (its agents), documented in [the API reference](../api/README.md). A need none of them covers is
an engine request, never a workaround.

## How every phase is worked

The method is spec-driven: spec, plan, tasks, then one task at a time, each behind a person's approval. Within a
task the loop is the same in every phase:

1. Name the task, its requirement and acceptance criterion.
2. Ground every engine or library call (`library-grounding`, the `using-the-rag-wright-engine` skill's grounding
   lanes) before writing it.
3. Define the contract, then write the failing test (`test-driven-development`); for a capability, its eval first
   (`creating-evals`).
4. Implement the minimum (`incremental-implementation`).
5. Run the tests and a live end-to-end test on real models and data.
6. Review, then simplify (`code-review-and-quality`, `code-simplification`); record any decision as an ADR
   (`documentation-and-adrs`).
7. Stop for approval, then commit.

A phase ends at its gate. Phases 5 to 12 follow the dependency order, with two exceptions the plan must carry:
the backend's foundations (its relational store, identity, tenancy and the customer corpus tables, and jobs) are
laid before the first ingest, and the front end's scaffold and generated API client before the first screen. After
that, an operation, its agent tool and its screen ship together, one end to end before the rest.

## The phases

### 0. Specify

| | |
|---|---|
| Goal | The product's low-level spec, every requirement mapped to an engine shape and route |
| Produces | `SPEC.md`: numbered requirements and acceptance criteria, a reconciliation table against the high-level spec, open questions, engine requests |
| Skills | `interview-me` → `spec-driven-development` → `specifying-a-product-on-the-engine` |
| Docs | [Engine gaps](_engine-gaps.md), [the API reference](../api/README.md) |
| Gate | Every high-level item has a requirement, an open question or an engine request; the spec is approved |

### 1. Plan and tasks

| | |
|---|---|
| Goal | The build order and the tasks that carry it |
| Produces | `plan.md` (read-only plan mode), `tasks.md`: each task with its requirement, acceptance, engine route, skills, the eval to write first, verify step and files |
| Skills | `planning-and-task-breakdown` |
| Docs | The starter playbook's build workflow ([product starter](../templates/product-starter/README.md)) |
| Gate | The plan and tasks are approved |

### 2. Set up the repo (Phase 0)

| | |
|---|---|
| Goal | A product repo that builds on the engine and cannot drift from it |
| Produces | The uv project with the engine dependency, its own ArcadeDB, the grounding lanes, the linked skills, the guard tests, the engine seam registering capabilities at startup |
| Skills | `using-the-rag-wright-engine` |
| Docs | [Product starter](../templates/product-starter/README.md) (`CLAUDE.md`, the playbook), [Installation](../installation.md) |
| Gate | The guard tests pass; `open_workspace` opens on the product's own store |

### 3. Configure the engine and its models

| | |
|---|---|
| Goal | A workspace per tenant and the models each role uses |
| Produces | An `EngineConfig`, `open_workspace(config, corpus=...)`, the model roles, the decision model registered and keyed, a self-hosted model server if used |
| Skills | `decision-model`; `qwen-vllm-modal` for a self-hosted model |
| Docs | [Configuration](../configuration.md), [Workspaces](../workspaces.md), `examples/model_server.py` |
| Gate | A live smoke: one call per configured model through the workspace, its usage measured |

### 4. The ontology

| | |
|---|---|
| Goal | The domain's knowledge in a `.ttl` pack: schema, value sets, constraints, synonyms |
| Produces | The pack, set as `EngineConfig(pack=...)`; reviewed additions derived from your documents, a database schema or an OKF bundle, merged into it; the review queue that flags new terms during ingestion |
| Skills | `deriving-an-ontology` |
| Docs | [Ontology authoring](ontology-authoring.md), [Deriving and augmenting a pack](ontology-derivation.md), `examples/ontology_derivation.py` |
| Gate | The pack loads into a disposable workspace; the derivation's proposal is reviewed and its source issues sent to their owners |

### 5. Evals, before each capability

| | |
|---|---|
| Goal | An executable acceptance criterion for every capability that follows |
| Produces | Gold sets (from the customer's instances or your experts' files), a metric and a gate per capability |
| Skills | `creating-evals` |
| Docs | [Evals](../evals.md), [Evals from your experts' files](evals-from-expert-files.md) |
| Gate | Each eval runs and fails for want of the capability |

### 6. Ingestion and entity resolution

| | |
|---|---|
| Goal | The populated, cited knowledge graph |
| Produces | `build_ingestion(extractor, ...)` with your hooks, tuned with `evaluate_ingestion` on sample documents; a resolver in `document_hook` |
| Skills | `building-an-ingestion-capability` |
| Docs | [KG construction](kg-construction.md), [Entity resolution](entity-resolution.md) |
| Gate | The ingestion eval passes on the real samples before a full run |

### 7. Query and domain capabilities

| | |
|---|---|
| Goal | The product's capabilities, composed from the engine's primitives and registered by name |
| Produces | A pack module loaded with `load_pack`; the engine capabilities you use registered from `engine_capabilities()` |
| Skills | `authoring-a-capability` |
| Docs | [Authoring capabilities](authoring-capabilities.md) |
| Gate | Each capability's eval passes; each is registered on all four surfaces (ARD included) and invoked by name, through the invoker |

### 8. Replace model calls where it pays

| | |
|---|---|
| Goal | Rules, trained classifiers or a decision model in place of per-unit model calls |
| Produces | The A/B on the capability's eval, and the winner behind its seam |
| Skills | `classifier-opportunity-analysis` → `decision-model`, `setfit` or `laya` |
| Docs | [Classification and decision models](classification-and-decision-models.md) |
| Gate | Adopted only when the eval holds or improves |

### 9. Backend operations and API

| | |
|---|---|
| Goal | The product's operations, each one implementation shared by a route and an agent |
| Produces | The foundations first (store, identity, tenancy, corpus tables, jobs, before phase 6), then the operations and their routes, evals behind the backend |
| Skills | `building-a-product-backend` |
| Docs | [A product's seam over the engine](product-seam.md) |
| Gate | A live engine-seam test per operation |

### 10. The agent harness

| | |
|---|---|
| Goal | The product's agent on `rag_wright.harness`, its tools being the operations of phase 9 |
| Produces | An `AgentDefinition` (tool surface, workers, prompts, rules), run with your checkpointer and memory store; optionally registered as an `agent` capability, served over MCP and sold by the call from prepaid credits |
| Skills | `building-an-agent-harness`; `building-an-mcp-app` for views on the tools it serves over MCP |
| Docs | [The harness](../harness.md), `examples/harness_quickstart.py`, `examples/agent_quickstart.py`, `examples/paid_desk.py`, `examples/mcp_app.py` |
| Gate | The agent's eval passes over repeats |

### 11. The front end

| | |
|---|---|
| Goal | The screens, each shipped with its backend operation |
| Produces | The scaffold and generated API client first (before the first screen), the shell, then the screens and their three test tiers; the agent surface last |
| Skills | `building-a-product-frontend` + `frontend-ui-engineering` |
| Docs | No product UI template yet: it waits for the products' experience |
| Gate | Each screen's tests pass against its live operation |

### 12. Deploy and observe

| | |
|---|---|
| Goal | The product running where its users reach it, its spend and traces visible |
| Produces | Deploy scripts (model server, web app, jobs) with their guard tests; tracing on |
| Skills | `deploying-on-modal-for-engine-products` |
| Docs | [Observability](../observability.md), [Configuration](../configuration.md) |
| Gate | A live run on the deployed product, traced and metered |

### 13. Accept, then keep current

| | |
|---|---|
| Goal | The spec's success criteria met end to end, and the product current with each engine release |
| Produces | The success-criteria evals and their findings; each engine release adopted deliberately |
| Skills | `creating-evals`, `using-the-rag-wright-engine` |
| Docs | [Releasing](../releasing.md), the starter playbook's dependency modes |
| Gate | The success evals pass; after each engine upgrade, the surface guard and the live seam tests pass |

## Terms

- **Domain pack**: the product's `.ttl`, its capabilities and its classifiers. The engine ships none (ADR-0150).
  Its neutral worked example is the [Quickstart](../quickstart.md) (`examples/quickstart.py`, pack
  `examples/quickstart_data/pack.ttl`). The contract and compliance reference lives in the RuleWright reference
  repository; TexWright (textiles) is another product on the engine.
- **The capability catalog starts empty**, the engine's own generic capabilities included: register the ones you
  use from `engine_capabilities()` ([Authoring capabilities](authoring-capabilities.md)).
