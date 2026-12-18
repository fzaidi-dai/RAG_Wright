---
name: authoring-a-capability
description: >-
  How to author a new capability on RAG_Wright, in your product's own pack or in the engine, of any kind
  (subgraph, function, model, agent_skill, mcp_tool), so it is registered, ARD-discoverable, and invokable by name
  through the engine API. Use it whenever a product (or the engine) adds a capability: it gives the shared registration + ARD + invocation
  contract (the four surfaces + the definition of done), the per-kind implementation specifics, and the
  conformance guardrail that keeps the catalog honest. Grounded against the real code; keep it in step with it.
---

# Authoring a capability

A **capability** is a named, ARD-registered unit of engine behavior (FR-C). Every capability has a `kind`
(`ard.py::EntryKind`): `subgraph | function | model | agent_skill | mcp_tool | agent` (`dagster_asset` is
reserved). The
contract below is the SAME for every kind; only the implementation differs. Capabilities compose — a subgraph calls
functions/models; a product invokes a capability by name through `rag_wright.api`.

**Ground every call before writing it** (CLAUDE.md library rule). The authoritative sources this skill summarizes:
`capabilities/registry.py` (the canonical-slug set, `register_canonical_slugs`, the internal
`CapabilityRegistry.register`), `capabilities/manifests.py` (`CapabilityManifest`; `_ENGINE_SPECS`, the engine's
8 generic manifests returned by `engine_capabilities()`; `MANIFEST_SPECS`, the runtime catalog; `register_capability`,
`load_pack(module)`), `capabilities/ard.py` (`EntryKind`, `MEDIA_TYPE_BY_KIND`,
`CALLABLE_KINDS`), `scripts/publish_manifests.py`, `api/invoke.py` + `capabilities/invoke.py::capability_impl` (the adapter-free impl_ref invoker + drift guard),
`api/mcp.py` (generic MCP exposure). The guardrail test is `tests/capabilities/test_authoring_contract.py`.
Paths here are relative to `src/rag_wright/` unless they start with `scripts/` or `tests/`; all of them
are in the engine repository: read them there or on GitHub, at the tag matching your installed engine. A product imports the
authoring surface from `rag_wright.api`: `CapabilityManifest`, `register_capability`, `load_pack`,
`engine_capabilities`, `register_canonical_slugs`, `canonical_capability_slugs` (the same objects as in `capabilities/manifests.py` and `capabilities/registry.py`).

**In a product** (the usual case for a new domain): your capabilities live in your own pack package, for example
`src/<product>/pack/subgraphs/<slug>.py` and `src/<product>/pack/capabilities/<slug>.py`, with a
`src/<product>/pack/__init__.py` exposing `register()`; everything below applies unchanged, with your pack module in
place of the engine's paths. The engine ships no domain pack; its own worked domain is the incidents journey
(`tests/journey/incidents_domain.py`), which registers its own capabilities with an `impl_ref` into its own module.
Name your slugs with your product's prefix (`<product>_<capability>`), so they can never collide with the engine's. If your subgraph imports `langgraph` directly, declare it
in your own dependencies (`uv add langgraph`): a transitive dependency of the engine is not yours to rely on.

## The four surfaces (the definition of done)

A finished capability touches these: 1 (implementation) is for EVERY kind; 2 (the invoke factory + `impl_ref`) is
for invokable kinds (`subgraph`/`model`); 3 (manifest + register) is for every discoverable kind; 4 (invocable +
MCP) follows automatically for invokable kinds; 4b (a bespoke MCP server) is optional.

1. **Implementation** — the real code, in that kind's home (see per-kind below).
2. **The invoke factory + `impl_ref`** (invokable kinds: subgraph/model) — write a co-located
   `async def ainvoke(resources, inputs)` (subgraph) / `def <name>(resources, inputs)` (model) in the capability's
   own module. A subgraph factory builds over the opaque `WorkspaceHandle`, never env: its store access with
   `pack_store(resources, YourStore)` (your pack's store extension over the workspace's store) and its models with
   `resources.model_id(role)`; its query embedder with `resources.embedder` (or `workspace_embedder(resources)`, its
   `rag_wright.pack_sdk` twin; built from the workspace's embedding profile) and its options with `resources.config`; a model factory is
   store-independent and ignores `resources`. A builder that takes the store as a keyword goes through `pack_store`
   too: `pack_store(resources, lambda store: production_x(store=store, ...))`. The handle's underscored attributes
   are engine-internal; the incidents journey's factories (`tests/journey/incidents_domain.py`) show the public
   form. The manifest's `impl_ref="module:attr"` points to it. The invoker imports
   it LAZILY and calls it; there is **no central adapter dict**. A `function` declares one too, to be invoked by name
   (`ainvoke_function`) and served over MCP; an agent_skill or mcp_tool declares none.
3. **ARD manifest + register it** — a `CapabilityManifest(slug, kind, display_name, description,
   representative_queries=(2-5…), tags=…, impl_ref=…)`. **The catalog ships empty:** call
   `register_capability(manifest)` at runtime to add it (a product registers its own). `representative_queries` is the field ARD discovery ranks on — write real,
   specific queries. In a pack, keep the manifests in one module (the incidents journey's `INCIDENT_CAPS` tuple)
   and the slugs in a set you pass to `register_canonical_slugs` when the pack loads;
   a GENERIC engine capability's manifest is in `manifests.py::_ENGINE_SPECS` and its slug in
   `registry.ENGINE_CAPABILITY_SLUGS`. Engine capabilities (`jev_decision`, `generation`, ...) are NOT in the
   catalog until registered too: register them from `engine_capabilities()` when your pack uses them.
   **Packs:** a pack is a module exposing `register()`, which calls `register_canonical_slugs(...)` for its slugs and
   then `register_capability(m)` per manifest (plus any engine capabilities it builds on); load it with
   `load_pack("<module>")`.
   A downstream product can register without touching the canonical set (`register_capability` does not check
   slugs), BUT `manifests.author()` rejects a non-canonical slug, so a product that publishes ARD JSON must call
   `register_canonical_slugs` for its slugs first.
   Publish the ARD JSON (`urn:air`) of what is registered with `publish(slug, root=...)` or `publish_all(root=...)`
   from `rag_wright.api` (the root defaults to `ARD_REGISTRY_ROOT`, else `~/.air/registry`); a slug must be canonical
   (`register_canonical_slugs`, above). The engine's `scripts/publish_manifests.py` does this for the engine's own capabilities.
   Callable kinds get `ResponseBounds` (defaulted); `agent_skill` must NOT declare bounds (loaded, not called).
4. **Invocable + MCP for free** — once registered with an `impl_ref`, the capability is callable as
   `ainvoke_subgraph(slug, inputs, resources=ws)` / `invoke_model(slug, inputs, resources=ws)` (or
   `ainvoke_model(...)`, all on `rag_wright.api`). The invoker first checks the slug is in the catalog with the
   kind that invoker serves (`KeyError` / `ValueError` otherwise), then imports the `impl_ref` via
   `capabilities.invoke.capability_impl`, and it is exposable over MCP (surface 4b) with **zero engine edits**.

5. **The eval, written first** (`creating-evals`): the capability's executable acceptance, run through the
   capability layer (`ainvoke_subgraph` / `ainvoke_model`), so it measures what production runs. A capability without
   one is not done.

4b. **MCP exposure** (optional): any invokable capability (subgraph or model) is already an MCP tool with zero extra
   code via `build_capability_mcp(slug, resources=ws)` (on `rag_wright.api`; it refuses the other kinds), or
   several from one server with `build_catalog_mcp(slugs, ...)`; for many tenants pass `auth=`, `scope_for=` and
   `resources_for=` instead of `resources=`. Its tool takes one `inputs` object; name the capability's input
   contract on its manifest, `input_contract="my_pack.contracts:TagRequest"` (a Pydantic model; subgraph or model
   only, optional), and the tool publishes that JSON Schema and refuses inputs that do not fit before anything runs.
   Every call is metered (ADR-0162). A called kind may carry a price in
   the product's credits, `pricing=Pricing(...)` from `rag_wright.pack_sdk` (optional: none means free), published
   on its card: `per_call` credits, and with `metered=True` the metered cost converted by the product and the
   tokens at `input_per_1k`/`output_per_1k` credits (for a self-hosted model, which reports no cost), between
   `minimum` and `maximum` (required, the most a call is held for). Write a bespoke FastMCP server only
   when you want a CURATED, typed tool signature instead of the generic opaque-`inputs` surface.

## Per-kind specifics

### subgraph — a compiled LangGraph `StateGraph`
- **Home:** a generic engine subgraph in `subgraphs/<slug>.py`; a domain subgraph in your pack,
  `src/<product>/pack/subgraphs/<slug>.py` (the incidents journey's `incident_ingestion` and `incident_query` are
  small worked examples whose factories call the engine's `kg_write` and `kg_edges`). A `production_<slug>(*, store, ...) -> CompiledGraph` builder: `g = StateGraph(_State)`,
  add nodes/edges with `START`/`END`, `return g.compile()`. Nodes call functions/models (compose).
- **Invoke:** the co-located `async def ainvoke(resources, inputs)` factory (impl_ref target) builds + awaits the graph.
- **An ingestion capability already has its graph.** `build_ingestion(...)` compiles one (LGI, ADR-0124): its
  `production_<slug>` returns `pipeline.graph(ws, cache_dir=...)` (the whole run: each source through the
  per-document graph parse -> chunk -> segment -> index -> extract -> write -> hooks -> children), and its `ainvoke`
  runs `await pipeline.aingest(resources, sources, cache_dir=...)`. Do not wrap it in a second `StateGraph`. For a
  long ingest, pass your own LangGraph checkpointer and a `run_id` to `aingest` so an interrupted run resumes
  (`building-an-ingestion-capability`).
- Retry/dead-letter come from the graph scaffold, not the invoker. `CapabilityManifest` has no contract field (only
  the internal `CapabilityRegistry.register(contract=...)` takes one); where the typed I/O must be declared, set
  `capability_interface` on the manifest (`CapabilityInterface`, from `rag_wright.pack_sdk`).

### function — a plain, typed callable
- **Home:** `capabilities/<slug>.py` (generic) or `src/<product>/pack/capabilities/<slug>.py` (domain). A deterministic or model-backed callable with a Pydantic in/out contract.
- With an `impl_ref` (a `(resources, inputs) -> result` callable, sync or async) a `function` is invoked by name with
  `ainvoke_function` and served as an MCP tool by `build_catalog_mcp`, typed when it declares an `input_contract`
  (ADR-0166). Without one it is registered and discoverable only; compose it inside subgraphs or model capabilities.

### model — a trained checkpoint behind a seam
- **Home:** a GENERIC engine model capability lives in `capabilities/` (e.g. `capabilities/jev_decision.py`, whose
  `impl_ref` is `rag_wright.capabilities.jev_decision:jev_decision`); a domain model (a trained classifier
  fleet, for example) lives with your pack in your product repo. Load the checkpoint ONCE and cache it (the fleet is heavy).
- Serve behind the existing seam/adapter so nothing upstream changes (to FIND where a model cap belongs, use the
  `classifier-opportunity-analysis` skill; to BUILD/train + checkpoint + serve it, the `setfit` skill). The impl_ref
  factory is `def <slug>(resources, inputs)` for a SYNC impl (CPU-bound local inference — a classifier/XGBoost
  checkpoint; `resources` ignored) or `async def <slug>(resources, inputs)` for an ASYNC impl (I/O-bound — an
  LLM-backed model cap calling OpenRouter / a local vLLM client). `invoke_model` runs a sync impl and REFUSES an
  async one; `ainvoke_model` off-loads a sync impl with `asyncio.to_thread` and awaits an async impl
  directly, with an optional `sem` for fan-out backpressure.

### agent_skill — authored SKILL.md + the Deep Agents runtime
- **Home:** `skills/<slug>/SKILL.md` (generic, e.g. `skills/span_relevance_judgment/SKILL.md` or
  `skills/generation/SKILL.md`) or `src/<product>/pack/skills/<slug>/SKILL.md` (domain) + the agent runtime (e.g. `skills/rlm/`). It is LOADED (progressive
  disclosure), not called: no `ResponseBounds`. Declare `requires=(...)` for a closure over other skills and
  `skill_runtime` (`SkillRuntime`, from `rag_wright.pack_sdk`) for its intrinsic runtime.
- An `agent_skill` is not invoked by name (ADR-0156). With `skill_ref="package:relative/SKILL.md"`,
  `build_catalog_mcp` serves it as an MCP prompt and as the resource `skill://<slug>/SKILL.md`, for another agent to
  load (ADR-0166). A whole agent is the `agent` kind, below.

### agent — a product's agent, with a typed boundary
- **What it is** (ADR-0161, ADR-0041 amended): more than one model call, and **the chaining is the model's own** (a
  `subgraph` chains deterministically). Built on the harness tier, `rag_wright.harness` (an `AgentDefinition`; the
  `building-an-agent-harness` skill); its tools call your capabilities by name, through your operations.
- **The manifest declares its boundary**, `agent=AgentBoundary(...)` (from `rag_wright.pack_sdk`), and an
  `impl_ref` to a factory `(resources) -> door`: `input_contract` and `output_contract` (`module:attr` pointers to
  Pydantic models), `may_pause` (it may stop to ask a person), `degrade` (the output it returns when it produces
  none), `entry` (`orchestrator`, the default; `worker` with `worker="<name>"`; or `chat_manager`), `code_mode`
  (`react`, `ptc`, `codeact`, `rlm`) and `sandbox_profile`. It is called, so it gets `ResponseBounds`; its ARD type
  is the generic Agent Card, `application/agent-card+json`.
- The catalog guard imports both contracts and checks `degrade` against the output contract
  (`rag_wright.api.agent_contracts(slug)` resolves them).
- **Invoked by name** with `rag_wright.api.ainvoke_agent(slug, inputs, resources=ws)`: `done`, `suspended` (resume with
  `run_id` and `answer`) or `degraded`. The factory returns `rag_wright.harness.AgentCapability(door, context,
  output=...)` over an `AgentDoor` (`docs/harness.md` section 14). `publish(slug)` writes its card with the contracts
  as JSON Schema; `build_capability_mcp(slug, resources=ws)` serves it (`<slug>`, `<slug>_answer`, `<slug>_status`),
  with MCP progress, MCP tasks and `wait: false` for a long run.

### mcp_tool — a capability exposed over MCP
- A distinct ARD identity (`<slug>_mcp`) for the same underlying capability exposed as a cross-agent MCP tool.
  Prefer the generic `build_capability_mcp` (surface 4b); author a bespoke server only for a curated typed
  signature, in your own pack. Bind the store server-side (issue 0035) — the tool never takes a tenant/store argument.

## Verify (the guardrail)

**In a product**, the engine's guardrail tests are not yours to run; write the equivalent for your own pack: load
it with `load_pack("<your pack module>")` in a test, then for each of your manifests assert the slug is in
`capability_index()` with the kind you declared, and resolve and call its `impl_ref` (`capability_impl(slug)`, from
`rag_wright.pack_sdk`) with a small input. The rest of this section is the engine's own guardrail.

**In the engine repo**, run `uv run pytest tests/capabilities/test_authoring_contract.py tests/capabilities/test_manifests.py
tests/capabilities/test_registry.py tests/arch/test_import_contracts.py` after authoring. It pins the contract this
skill teaches: no manifest under a non-canonical slug; the reserved-without-manifest set is a fixed allowlist (so
adding a slug but forgetting its manifest FAILS here); every manifest kind is a real ARD kind; every cap that declares
an `impl_ref` is a canonical slug with a manifest of the matching kind. The guardrail does not import the
`impl_ref` itself: add a test of your own that registers the capability and invokes it by name (the engine's
`jev_decision` has one in `tests/capabilities/test_jev_decision.py`, through `ainvoke_model`). If you deliberately add a reserved/internal slug (no manifest),
add it to `_RESERVED_WITHOUT_MANIFEST` with a one-line reason. The engine's `tests/conftest.py` registers the
engine's own capabilities (`engine_capabilities()`); a test that needs a domain capability registers a neutral one
itself, into a copy of the catalog.

**The import boundary.** A pack's capability code takes its building blocks from the public tiers only,
`rag_wright.api` and `rag_wright.pack_sdk`, never another engine package directly. In the engine repo,
`pyproject.toml` `[tool.importlinter]` keeps the agent harness (`rag_wright.harness`) reaching the engine only
through `rag_wright.api`, and nothing else in the engine importing the harness; a new generic top-level package goes
in the second contract's `source_modules`. `tests/arch/test_import_contracts.py` enforces them.

**The network guard.** `tests/conftest.py` fails any test that resolves a non-local host unless it carries a live
marker (`model`, `store`, `parse`, `embed`, `rerank`, `ner`). Mock model and HTTP calls in unit tests, or
mark the test live.

## Common mistakes

- Adding the slug but forgetting the manifest (slug becomes silently un-discoverable) — the guardrail catches it.
- An impl_ref factory that reaches env/globals instead of the `WorkspaceHandle` — breaks multi-workspace use; build
  everything from `resources`.
- A heavy import at the top of an impl_ref factory module that something light imports (a pack's `register()`
  module, `rag_wright.api`): it inflates the light index; import inside the factory body.
- Declaring `response_bounds` on an `agent_skill` (constructing that `CapabilityManifest` raises `ValueError`: the
  bounds apply only to callable kinds, and a skill is loaded, not called).
- Inventing a kind. If a capability fits none of the five, flag it — do not force-fit.
