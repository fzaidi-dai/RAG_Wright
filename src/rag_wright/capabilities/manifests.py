"""Per-capability ARD manifest authoring (the committed source; T15 onward).

Every discoverable capability (FR-C / FR-I / FR-Q) authors one ARD manifest, written to the shared
registry root as `<slug>.json` under `urn:air:dreamai.io:rag_wright:<slug>`. The authoring data that
cannot be derived at registration — above all the 2-5 representative queries discovery ranks on — is
committed here, one `CapabilityManifest` per capability, added at that capability's own task. The
registry root itself is regenerable (outside the repo, `~/.air/registry`); this module is the durable
source, and `scripts/publish_manifests.py` writes every spec into the root.

Authoring reuses the T6 seam: the canonical-slug set and URN emitter (`registry.py`), the media-type
map and callable-bounds rule (`ard.py`), and `ManifestSkeleton.author(...)` for the validated
`RegistryEntry`. A live `RegistryStore` load is a GraphWright-side step, not done here.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from rag_wright.capabilities.ard import (
    CALLABLE_KINDS,
    AgentBoundary,
    Pricing,
    MEDIA_TYPE_BY_KIND,
    CapabilityInterface,
    EntryKind,
    RegistryEntry,
    ResponseBounds,
    SkillRuntime,
    write_manifest,
)
from rag_wright.capabilities.registry import (
    ManifestSkeleton,
    canonical_capability_slugs,
    capability_urn,
)
from rag_wright.skills.rlm.agent import GRANTED_SUBAGENTS

# The RLM sub-agent roster the three RLM skills dispatch to, as the skill itself declares them
# (single source of truth in `skills/rlm/agent.py`). Since the recursive rebuild (T15/T17/T28) these are
# real Deep Agents sub-agents, so `grantedSubagents` is populated (ADR-0015; was `[]` pre-rebuild). Bound
# from `GRANTED_SUBAGENTS` so the manifest roster cannot drift from the names the skill actually declares
# and dispatches — a conformance test asserts the two are identical (drift passes here, fails GraphWright's
# bind).
RLM_GRANTED_SUBAGENTS = list(GRANTED_SUBAGENTS)


@dataclass(frozen=True)
class CapabilityManifest:
    """The committed ARD authoring data for one capability (what registration cannot derive)."""

    slug: str
    kind: EntryKind
    display_name: str
    description: str
    representative_queries: tuple[str, ...]  # 2-5; the field discovery ranks on
    tags: tuple[str, ...] = ()
    requires: tuple[str, ...] = ()  # closure; agent_skill only
    skill_runtime: Optional[SkillRuntime] = None  # intrinsic runtime; agent_skill only
    golden_eval_ref: Optional[str] = None
    response_bounds: Optional[ResponseBounds] = None  # callable kinds only; defaults if omitted
    # GraphWright vendor extension (ADR-0030): the governed typed I/O. Declared only for the query-graph
    # capabilities GraphWright's checker verifies (the 5 + graph_query + generation); None elsewhere.
    capability_interface: Optional[CapabilityInterface] = None
    # EP-CORE-2 vendor extension (ADR-0118): the invoke factory for an INVOKABLE capability (subgraph/model), as a
    # "module:attr" import pointer to a `(resources, inputs) -> result` callable (model factories ignore resources).
    # ARD stays metadata-only (ADR-0003): this is a STRING pointer, not a callable. The invoker resolves + imports it
    # lazily, so there is no central engine-owned adapter dict — a developer registering a cap with an impl_ref makes
    # it invocable with zero engine edits. A function may declare one (ADR-0166); none for agent_skill/mcp_tool + reserved.
    impl_ref: Optional[str] = None
    # ADR-0161: an `agent`'s boundary -- its contracts, pausing, degrade value, entry, mode and sandbox profile.
    # Required on an agent, refused on any other kind.
    agent: Optional[AgentBoundary] = None
    # ADR-0162: what a call costs in the product's credits. Optional: a capability with none is served free.
    pricing: Optional[Pricing] = None
    # CR-7: a `subgraph`/`model`'s input contract, a "module:attr" pointer to a Pydantic model. Optional: with one,
    # its MCP tool takes typed inputs (the contract's JSON Schema) and refuses inputs that do not fit.
    input_contract: Optional[str] = None
    # ADR-0166: an `agent_skill`'s SKILL.md, as "package:relative/path" (read with `importlib.resources`), so it can be
    # served over MCP as a prompt and a resource. Optional: a skill with none is catalogued but not served.
    skill_ref: Optional[str] = None

    def __post_init__(self) -> None:
        # ING-5: fail where the manifest is written; `author()` would otherwise drop the bounds silently
        if self.response_bounds is not None and self.kind not in CALLABLE_KINDS:
            raise ValueError(f"{self.slug!r}: response_bounds apply only to callable kinds "
                             f"({', '.join(sorted(CALLABLE_KINDS))}); a {self.kind} is loaded, not called")
        if self.kind == "agent" and self.agent is None:
            raise ValueError(f"{self.slug!r}: an agent declares its boundary (agent=AgentBoundary(...)): its "
                             "contracts, whether it may pause, its degrade value and its entry")
        if self.kind == "agent" and not self.impl_ref:
            raise ValueError(f"{self.slug!r}: an agent is invoked by name, so it declares an impl_ref, a factory "
                             "`(resources) -> door`")
        if self.agent is not None and self.kind != "agent":
            raise ValueError(f"{self.slug!r}: only an agent carries a boundary (agent=...), not a {self.kind}")
        if self.pricing is not None and self.kind not in CALLABLE_KINDS:
            raise ValueError(f"{self.slug!r}: only a kind that is called carries a price; a {self.kind} is loaded")
        if self.input_contract is not None and self.kind not in ("subgraph", "model", "function"):
            raise ValueError(f"{self.slug!r}: input_contract is for a subgraph, a model or a function; an agent "
                             f"declares its contracts on its boundary, and a {self.kind} takes no inputs from the invoker")
        if self.skill_ref is not None and self.kind != "agent_skill":
            raise ValueError(f"{self.slug!r}: skill_ref names an agent_skill's SKILL.md, not a {self.kind}'s")


# One entry per capability, added at that capability's task. T15 registers the shared RLM method
# skill; the two RLM capabilities (rlm_chunking T17, rlm_synthesis T28) will `require` it.
_ENGINE_SPECS: tuple[CapabilityManifest, ...] = (
    CapabilityManifest(
        slug="rlm_method",
        kind="agent_skill",
        skill_ref="rag_wright.skills.rlm:SKILL.md",
        display_name="RLM divide-and-conquer method",
        description=(
            "The general recursive-language-model method (FR-C.10): load a working set into an "
            "interpreter, slice and dispatch the work in code, and synthesize the results, so the "
            "model never attends over the full volume. A shared skill required by the RLM chunking "
            "and RLM synthesis capabilities; it carries no determinism, boundary, or gating behavior "
            "of its own (those belong to the applying capability)."
        ),
        representative_queries=(
            "divide and conquer over a working set too large for a single prompt",
            "load a large working set into an interpreter and dispatch the work in code",
            "recursively call sub-models on small focused slices instead of the whole volume",
            "synthesize an answer from many partitioned sub-calls",
        ),
        tags=("rlm", "method", "divide-and-conquer"),
        # No capability_interface (T44): rlm_method is a shared METHOD skill `require`d by rlm_chunking and
        # rlm_synthesis (loaded knowledge), never bound as a data-processing node in a graph — it has no
        # pipeline data I/O of its own. The applying capability (chunking / synthesis) is what carries the
        # governed interface; governing the method here would be a type with no producer or consumer.
        # Intrinsic RLM runtime: the interpreter holds the working set and runs the code-side recursive
        # decompose(), dispatching the two real sub-agents (ADR-0015). granted_subagents is bound from the
        # skill's own roster so it cannot drift from what the skill declares/dispatches.
        skill_runtime=SkillRuntime(
            needs_interpreter=True, rlm=True, requires_dynamic_dispatch=True, granted_subagents=RLM_GRANTED_SUBAGENTS
        ),
    ),
    CapabilityManifest(
        slug="rlm_chunking",
        kind="agent_skill",  # applies the RLM method; loaded knowledge, requires rlm_method
        display_name="RLM chunking",
        description=(
            "Read a whole parsed document through an interpreter using the RLM method, split it along "
            "topic/section/chapter boundaries into semantically coherent chunks (capped ~20,000 "
            "tokens), and write a summary per chunk with a per-document manifest and stable "
            "chunk_ids. Deterministic and content-hash gated (FR-I.1)."
        ),
        representative_queries=(
            "chunk a long parsed document into semantically coherent sections",
            "split a document along topic and section boundaries within a token cap",
            "produce a summary per chunk and stable chunk ids",
            "re-chunk a document only when its content changes",
        ),
        requires=("rlm_method",),
        tags=("chunking", "rlm", "ingestion"),
        skill_runtime=SkillRuntime(  # LLM boundary discovery via the recursive machinery; real sub-agents
            needs_interpreter=True, rlm=True, requires_dynamic_dispatch=True, granted_subagents=RLM_GRANTED_SUBAGENTS
        ),
        capability_interface=CapabilityInterface(
            # Emits the ingestion `chunk` (id + text + summary + index) — NOT the query-side chunk_with_text;
            # embedding and graph_extraction consume this same `chunk`.
            inputs={"parsed": "parsed_doc"},
            outputs={"chunks": "chunk"},
            success_criterion="split a parsed document into semantically coherent, capped, summarized chunks with stable ids",
        ),
    ),
    # EP-CORE-1b-iii (ADR-0118): graph_extraction / entity_disambiguation / entity_resolution are INTERNAL steps a
    # pack's ingestion composes by direct import (no impl_ref, never invoked by ARD name), not agent/product-facing
    # standalone caps -- so no manifest publishes them. They remain canonical
    # FR-C slugs (`canonical_capability_slugs()`) and reserved-without-manifest, like `ontology_registry_derivation`.
    # DD-3/4/5 first removed their domain-vocab coupling (EntityId/EntityResolver seam; the entity/edge taxonomy).
    CapabilityManifest(
        slug="rlm_synthesis",
        kind="agent_skill",  # applies the RLM method; loaded knowledge, requires rlm_method
        display_name="RLM synthesis",
        description=(
            "Apply the RLM divide-and-conquer method to the retrieved candidate chunks: load them into "
            "an interpreter as data, slice in code (one focused unit per chunk), sub-call a model once "
            "per unit, and combine the outputs in a recursive code-side reduce — so synthesis never "
            "attends over the full chunk volume (FR-Q.5)."
        ),
        representative_queries=(
            "synthesize an answer from many retrieved chunks without attending over all at once",
            "divide-and-conquer synthesis over a large candidate set",
            "reduce retrieved passages into a focused synthesis for a query",
            "recursively combine per-chunk extracts into one answer",
        ),
        requires=("rlm_method",),
        tags=("rlm", "synthesis", "query"),
        skill_runtime=SkillRuntime(  # recursive descent (real sub-agents) + kept _reduce ascent
            needs_interpreter=True, rlm=True, requires_dynamic_dispatch=True, granted_subagents=RLM_GRANTED_SUBAGENTS
        ),
        capability_interface=CapabilityInterface(
            # Takes chunk_with_text (already rehydrated; does not fetch text). Emits the answer AND the
            # citations: cited_chunk_ids (the cited set) + cited_extracts (per-slice extract, each cited).
            inputs={"query": "text", "chunks": "chunk_with_text"},
            outputs={"answer": "text", "cited_chunk_ids": "chunk_id", "cited_extracts": "cited_extract"},
            success_criterion="recursively extract per-slice then reduce the chunks into a cited synthesis",
        ),
    ),
    CapabilityManifest(
        slug="generation",
        kind="agent_skill",  # a single grounded/cited LLM act; loaded, not called (CAP-REG-1)
        skill_ref="rag_wright.skills.generation:SKILL.md",
        display_name="Answer generation (grounded, cited, abstains)",
        description=(
            "Produce a grounded, cited answer from the retrieved evidence — no claim without a citation, "
            "confidence-aware, abstaining when the context does not support an answer (FR-C.9, FR-Q.6). "
            "Split from vision-to-text so discovery ranks it only on answer-generation intents (ADR-0014)."
        ),
        representative_queries=(
            "answer a question grounded in the retrieved evidence with citations",
            "abstain when the retrieved context does not support an answer",
            "generate a confidence-aware cited answer from document evidence",
            "produce a cited answer or an abstention from retrieved passages",
        ),
        tags=("generation", "answer", "grounded", "cited", "abstention"),
        capability_interface=CapabilityInterface(
            # Alt answer step to rlm_synthesis; also consumes chunk_with_text (evidence, already rehydrated).
            # Abstain is a boolean `abstained` flag on the answer record (empty citations), not a distinct
            # typed channel and nothing downstream gates on it — so it stays in the payload, noted here.
            inputs={"query": "text", "evidence": "chunk_with_text"},
            outputs={"answer": "text", "cited_chunk_ids": "chunk_id"},
            success_criterion="produce a grounded cited answer, or abstain (abstained flag, empty citations) when evidence does not support one",
        ),
    ),
    CapabilityManifest(
        slug="vision_to_text",
        kind="agent_skill",  # a single grounded vision-language act; SKILL.md, applied via the seam (SKILL-SPLIT)
        skill_ref="rag_wright.skills.vision_to_text:SKILL.md",
        display_name="Vision-to-text (scanned-image transcription; authored skill)",
        description=(
            "Transcribe a scanned filing's images to text at ingestion on the GENERAL-role model (FR-C.9), "
            "authored as skills/vision_to_text/SKILL.md: transcribe all visible text exactly, preserving "
            "reading order, output only the text. A single grounded vision-language act -- the ingestion-side "
            "twin of answer generation (also an agent_skill). Split from generation (ADR-0014): different "
            "inputs (an image, not evidence), different failure modes, a different caller (ingestion). "
            "Model-neutral through the seam (the model is whatever the GENERAL role resolves to)."
        ),
        representative_queries=(
            "transcribe a scanned filing image to text",
            "extract the text from a scanned or image-only document",
            "convert a document page image into machine-readable text at ingestion",
            "read text off a rasterized document image",
        ),
        tags=("vision-to-text", "ocr", "transcription", "ingestion"),
        capability_interface=CapabilityInterface(
            inputs={"image": "image"},
            outputs={"text": "text"},  # standalone ingestion transcription for image-only sources
            success_criterion="transcribe a scanned image to text at ingestion (image-only filings)",
        ),
    ),
    CapabilityManifest(
        slug="span_relevance_judgment",
        kind="agent_skill",  # a single grounded LLM relevance judgement; SKILL.md, applied via the seam (issue 0023)
        skill_ref="rag_wright.skills.span_relevance_judgment:SKILL.md",
        display_name="Span relevance judgment (span x condition -> verdict; authored skill)",
        description=(
            "Decide whether ONE retrieved span (a passage of a document) actually addresses ONE structured "
            "condition being searched for (a category, optionally a specific condition, with the question as "
            "context) -- returning a VERDICT (relevant | not_relevant | uncertain), not a similarity score, so no "
            "caller chooses a threshold (issue 0023, ADR-0088). The retrieval analog of answer abstention. Applied "
            "by a retrieval leg over its returned spans; domain-neutral (a domain adds its own guidance); the "
            "applying capability owns the verdict vocab + conservative default, this skill teaches only the reading."
        ),
        representative_queries=(
            "decide whether a retrieved passage actually addresses the searched condition",
            "judge a span as relevant, not_relevant, or uncertain for a category + specific condition",
            "return a relevance verdict for a retrieved span instead of a similarity score",
            "filter retrieved spans by whether they truly address the query condition",
        ),
        tags=("relevance", "judge", "retrieval", "verdict", "skill"),
    ),
    CapabilityManifest(
        slug="jev_decision",
        impl_ref="rag_wright.capabilities.jev_decision:jev_decision",
        kind="model",
        display_name="Jev typed-decision model (TypeSafe System-1, via OpenRouter)",
        description=(
            "A calibrated TYPED-DECISION model (ADR-0119): given a `state` and typed `questions` -- a yes/no "
            "(`noul`), a `choice` from a set, or a `score` -- it returns calibrated typed answers with no text in "
            "~70-500 ms. Used for a domain's closed-set decisions, routing, tagging and screening. "
            "I/O-bound -> ASYNC: invoke via `ainvoke_model`. Laya is the open-weight / on-prem fallback."
        ),
        representative_queries=(
            "make a calibrated yes/no decision about a sentence",
            "classify text into a closed set of options with probabilities",
            "route or tag an input with a fast typed-decision model, no training",
        ),
        tags=("decision", "jev", "typesafe", "model"),
    ),
    CapabilityManifest(
        slug="ontology_registry_derivation",
        impl_ref="rag_wright.subgraphs.ontology_registry_derivation:ainvoke",
        input_contract="rag_wright.contracts.ontology_derivation:DerivationRequest",
        kind="subgraph",
        display_name="Ontology derivation (augment a seed pack from a corpus)",
        description=(
            "Derive ontology ADDITIONS from a corpus's extraction units or an OKF bundle's concepts (and, without a "
            "model, a SQL DDL script) "
            "against a read-only seed pack (FR-C.8, ADR-0163): Propose (a model, each term with a verbatim quote), "
            "Ground (the quote must be in its unit), Consolidate, Judge (termhood), Link (covered, uncertain or new; "
            "new classes and values placed under their seed parent) and Emit. Returns the proposal, an additions "
            "`.ttl` under the run's own namespace that loads as a pack (with proposed store vertex types), and the "
            "items a person reviews. Never edits the seed."
        ),
        representative_queries=(
            "propose new ontology classes, properties and values this corpus uses that the pack lacks",
            "augment a domain ontology from documents with evidence for every new term",
            "import a database schema into the ontology as proposed classes and properties",
            "which terms in these documents are synonyms of existing ontology terms",
        ),
        tags=("ontology", "derivation", "augment", "subgraph"),
    ),
    CapabilityManifest(
        slug="ontology_flags",
        impl_ref="rag_wright.subgraphs.ontology_review:ainvoke_flags",
        input_contract="rag_wright.contracts.ontology_derivation:FlagsRequest",
        kind="subgraph",
        display_name="Ontology review queue (list)",
        description=(
            "List the workspace's ontology review queue (FR-C.8, ADR-0163 decision 6): the terms its documents use "
            "that the pack does not cover, flagged during ingestion or by an agent, each with its kind, wordings, "
            "the documents naming it, verbatim quotes with their chunks, and ranked parent candidates from the pack. "
            "Filter by status (pending, accepted, rejected); most supported first."
        ),
        representative_queries=(
            "which terms in the ingested documents are missing from the ontology",
            "list the pending ontology review queue with evidence",
            "show the ontology terms a reviewer has rejected or accepted",
        ),
        tags=("ontology", "review", "queue", "subgraph"),
    ),
    CapabilityManifest(
        slug="ontology_flag",
        impl_ref="rag_wright.subgraphs.ontology_review:ainvoke_flag",
        input_contract="rag_wright.contracts.ontology_derivation:FlagRequest",
        kind="subgraph",
        display_name="Ontology review queue (flag a term)",
        description=(
            "Put a term the ontology lacks into the workspace's review queue (FR-C.8, ADR-0163 decision 6): a "
            "mention a resolver could not place in the ontology, or a term an agent noticed, with its quotes. A flag "
            "joins the pending entry for the same term (same lemma key, or judged the same), adding its documents "
            "and quotes; a term already rejected or accepted takes no more flags."
        ),
        representative_queries=(
            "flag this term for the ontology review queue",
            "this mention does not resolve to any ontology entity, queue it for review",
            "report a domain term the ontology is missing, with the quote it appears in",
        ),
        tags=("ontology", "review", "flag", "subgraph"),
    ),
    CapabilityManifest(
        slug="ontology_question_coverage",
        impl_ref="rag_wright.subgraphs.ontology_review:ainvoke_coverage",
        input_contract="rag_wright.contracts.ontology_derivation:CoverageRequest",
        kind="subgraph",
        display_name="Ontology coverage of a question",
        description=(
            "Check how much of a user's question the ontology covers (FR-C.8, ADR-0163 decision 6): the terms the "
            "question names are matched against the pack and its accepted review decisions; each the pack lacks is "
            "put in the workspace's review queue with the question as its evidence, and the share covered is "
            "returned. What users ask about and the ontology does not name."
        ),
        representative_queries=(
            "does the ontology cover the terms in this question",
            "which concepts in this user question are missing from the ontology",
            "score ontology coverage of a question and queue the missing terms for review",
        ),
        tags=("ontology", "review", "coverage", "subgraph"),
    ),
    CapabilityManifest(
        slug="ontology_term_update",
        impl_ref="rag_wright.subgraphs.ontology_review:ainvoke_update",
        input_contract="rag_wright.contracts.ontology_derivation:TermUpdateRequest",
        kind="subgraph",
        display_name="Ontology one-term update (apply a review decision)",
        description=(
            "Apply a reviewer's decision on one review-queue entry (FR-C.8, ADR-0163 decision 6): accept it as a new "
            "term (with a parent and kind, or placed among the pack's terms by the decision model following the "
            "reviewer's direction), make it a synonym of a pack term, or reject it. The result is a numbered "
            "additions delta (`.ttl`) checked to load with the pack; the spans citing the term are tagged with it; "
            "the decision is kept as labelled data. The pack files are never written."
        ),
        representative_queries=(
            "accept this flagged term into the ontology under its parent",
            "make this queued term a synonym of an existing ontology term",
            "reject this ontology review queue entry",
            "apply a reviewer's decision on an ontology term and tag the chunks that cite it",
        ),
        tags=("ontology", "review", "update", "subgraph"),
    ),
)

# EP-CORE-3 (ADR-0118): the engine ships an EMPTY ARD catalog. `MANIFEST_SPECS` is the runtime registry the
# DEVELOPER populates with their product's capabilities (via `register_capability`); the invoker + `capability_impl`
# read it live. The committed `_ENGINE_SPECS` above are the engine's GENERIC capabilities (`engine_capabilities()`);
# a domain's manifests live in its own pack, in its own repo (ADR-0150). Both are OPT-IN: nothing is registered until
# a pack is loaded (`load_pack(module)`) or `register_capability` is called.
MANIFEST_SPECS: dict[str, CapabilityManifest] = {}


def register_capability(manifest: CapabilityManifest) -> None:
    """Register (or replace) one capability in the runtime ARD catalog. A product calls this for each of its
    domain capabilities (with an `impl_ref`); the invoker then resolves it by name with zero engine edits. The catalog
    starts EMPTY: the engine's own capabilities (e.g. `jev_decision`, `generation`) are registered the same way when a
    product uses them (their manifests are `capabilities.manifests.engine_capabilities()`)."""
    MANIFEST_SPECS[manifest.slug] = manifest


def engine_capabilities() -> tuple[CapabilityManifest, ...]:
    """The manifests of the engine's GENERIC capabilities (generation, the RLM skills, vision-to-text, the
    decision model, span relevance judgment, ontology derivation and its review loop). Opt-in, like every capability: the engine ships an empty catalog."""
    return _ENGINE_SPECS


def load_pack(module_name: str) -> None:
    """Load a capability PACK by module name -- the module's `register()` adds its canonical slugs and
    registers its manifests (+ any engine capabilities it builds on). A product's own pack plugs in the same way."""
    import importlib

    importlib.import_module(module_name).register()


def author(slug: str) -> RegistryEntry:
    """Author a capability's committed spec into a complete, validated `RegistryEntry`."""
    if slug not in MANIFEST_SPECS:
        raise KeyError(f"no ARD manifest registered for {slug!r}; register one with register_capability() "
                       "or load the pack that provides it (load_pack)")
    spec = MANIFEST_SPECS[slug]
    if slug not in canonical_capability_slugs():
        raise ValueError(f"{slug!r} is not a canonical capability slug, so it cannot be published to ARD: add it with "
                         "register_canonical_slugs([...]) in your pack's register() before publishing "
                         "(canonical_capability_slugs() lists the current set)")

    # callable kinds must declare response bounds; agent_skill is loaded, not called (carries none).
    bounds = (spec.response_bounds or ResponseBounds()) if spec.kind in CALLABLE_KINDS else None

    skeleton = ManifestSkeleton(
        name=spec.slug,
        kind=spec.kind,
        identifier=capability_urn(spec.slug),
        media_type=MEDIA_TYPE_BY_KIND[spec.kind],
        display_name=spec.display_name,
        response_bounds=bounds,
        description=spec.description,
        tags=list(spec.tags),
    )
    return skeleton.author(
        list(spec.representative_queries),
        requires=list(spec.requires) or None,
        skill_runtime=spec.skill_runtime,
        capability_interface=spec.capability_interface,
        agent=_with_schemas(slug, spec.agent),
        pricing=spec.pricing,
        golden_eval_ref=spec.golden_eval_ref,
    )


def _with_schemas(slug: str, boundary: Optional[AgentBoundary]) -> Optional[AgentBoundary]:
    """An agent's boundary as published: its contracts' JSON Schemas beside their pointers."""
    if boundary is None:
        return None
    given, returned = agent_contracts(slug)
    return boundary.model_copy(update={"input_schema": given.model_json_schema(),
                                       "output_schema": returned.model_json_schema()})


def input_contract(slug: str) -> type | None:
    """A `subgraph`/`model` capability's input contract, imported from its manifest's pointer (`None` for none)."""
    ref = MANIFEST_SPECS[slug].input_contract
    return None if ref is None else _contract(slug, ref)


def agent_contracts(slug: str) -> tuple[type, type]:
    """An agent capability's input and output contracts, imported from its manifest's `module:attr` pointers."""
    spec = MANIFEST_SPECS.get(slug)
    if spec is None or spec.agent is None:
        raise KeyError(f"{slug!r} is not a registered agent capability")
    return _contract(slug, spec.agent.input_contract), _contract(slug, spec.agent.output_contract)


def _contract(slug: str, ref: str) -> type:
    from importlib import import_module

    from pydantic import BaseModel

    module, _, attr = ref.partition(":")
    contract = getattr(import_module(module), attr)
    if not (isinstance(contract, type) and issubclass(contract, BaseModel)):
        raise TypeError(f"{slug!r}: {ref!r} is not a Pydantic model")
    return contract


def publish(slug: str, *, root: Optional[Path] = None) -> Path:
    """Author `slug` and write its manifest to `<root>/<slug>.json` (default: the shared root)."""
    return write_manifest(author(slug), root=root)


def publish_all(*, root: Optional[Path] = None) -> list[Path]:
    """Author and write every specified manifest into the root. Returns the written paths."""
    return [publish(slug, root=root) for slug in MANIFEST_SPECS]


def skill_text(manifest: CapabilityManifest) -> str:
    """An `agent_skill`'s SKILL.md, from its `skill_ref` (ADR-0166). Raises `ValueError` for a skill with none."""
    from importlib.resources import files

    if not manifest.skill_ref:
        raise ValueError(f"{manifest.slug!r} declares no skill_ref, the SKILL.md it is served from")
    package, _, path = manifest.skill_ref.partition(":")
    return files(package).joinpath(path).read_text(encoding="utf-8")
