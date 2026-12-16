"""RAG-side mirror of GraphWright's ARD `RegistryEntry` schema (GraphWright ADR-0005).

This is a **shared wire-format contract**, mirrored here by **deliberate duplication** (see
docs/adr/0003). RAG_Wright authors Agentic Resource Discovery (ARD) manifests as JSON that
GraphWright's `RegistryStore` consumes; the capability half does not import the compiler half, so
its schema is duplicated rather than imported. A change to GraphWright's ADR-0005 schema is a
**cross-repo coordination point**: this mirror and GraphWright's `src/graphwright/registry/entry.py`
must be updated together, or a manifest that validates on one side fails on the other. The
conformance tests here catch a drift in RAG_Wright's own suite instead of only at GraphWright load.

Field names, shapes, and validators mirror GraphWright's `entry.py` verbatim (ARD v0.9, camelCase on
the wire via `to_camel`, `extra="forbid"`).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

# The ARD identifier scheme (ARD v0.9 section 4.2.1, https://github.com/ards-project/ard-spec):
# urn:air:<publisher>:<namespace>:<name>. Our vertical's publisher is the FQDN dreamai.io and the
# namespace is rag_wright, so every capability we author carries `RAG_URN_PREFIX + <slug>`. The
# generic schema mirror (ArdEnvelope, below) validates only the `urn:air:` prefix, matching
# GraphWright's schema which accepts any publisher; the exact-publisher check is applied where we
# author/write OUR manifests (write_manifest, and the emitter in registry.py).
URN_PUBLISHER = "dreamai.io"
URN_NAMESPACE = "rag_wright"
RAG_URN_PREFIX = f"urn:air:{URN_PUBLISHER}:{URN_NAMESPACE}:"

# The governed kinds (GraphWright FR-5.1, plus `agent`, ADR-0161). `agent_skill` is loaded by an agent node; the
# others are callables that declare response bounds (FR-5.2). An `agent` is more than one model call whose chaining
# is the model's own (a `subgraph` chains deterministically), carrying its boundary (`AgentBoundary`).
EntryKind = Literal["agent_skill", "mcp_tool", "function", "model", "subgraph", "dagster_asset", "agent"]
CALLABLE_KINDS: frozenset[str] = frozenset(
    {"mcp_tool", "function", "model", "subgraph", "dagster_asset", "agent"}
)

# kind -> ARD `type` (an IANA media type). Standard types where one exists, vendor types otherwise.
MEDIA_TYPE_BY_KIND: dict[str, str] = {
    "agent_skill": "application/agent-skills+md",  # ARD v0.91 section 3.3 (v0.9 used application/ai-skill+md)
    "mcp_tool": "application/mcp-server-card+json",
    "function": "application/vnd.dreamai.graphwright.function+json",
    "model": "application/vnd.dreamai.graphwright.model+json",
    "subgraph": "application/vnd.dreamai.graphwright.subgraph+json",
    "dagster_asset": "application/vnd.dreamai.graphwright.dagster-asset+json",
    # ARD v0.91 section 3.3's generic Agent Card: our agents are served over MCP and their own door, not A2A, so
    # not `application/a2a-agent-card+json`
    "agent": "application/agent-card+json",
}


class _ArdModel(BaseModel):
    """Base for the ARD-shaped models: camelCase on the wire, snake_case in Python."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class Attestation(_ArdModel):
    """An ARD trust attestation: a category, where the document lives, and an optional digest."""

    type: str
    uri: str
    digest: Optional[str] = None


class TrustManifest(_ArdModel):
    """ARD trust manifest: a verifiable identity plus attestations. Attestations may be empty for a
    new entry (GraphWright's control-level trust filter rejects an under-attested entry later)."""

    identity: str
    identity_type: str
    attestations: list[Attestation] = Field(default_factory=list)


class ArdEnvelope(_ArdModel):
    """The ARD v0.9 publishable face of a capability. Only ARD fields; no internal governance."""

    identifier: str  # domain-anchored URN: urn:air:<publisher>:<namespace>:<name>
    display_name: str
    type: str  # IANA media type; must match MEDIA_TYPE_BY_KIND[kind] (checked on the record)
    representative_queries: list[str] = Field(min_length=2, max_length=5)
    trust_manifest: TrustManifest
    description: Optional[str] = None
    tags: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_identifier_is_urn(self) -> ArdEnvelope:
        if not self.identifier.startswith("urn:air:"):
            raise ValueError(
                "identifier must be a domain-anchored ARD URN "
                f"(urn:air:<publisher>:<namespace>:<name>), got {self.identifier!r}"
            )
        return self


class ResponseBounds(_ArdModel):
    """Internal-only response bounds a callable entry declares (caps tool responses ~25,000 tokens)."""

    max_tokens: int = 25_000
    supports_pagination: bool = False
    supports_filtering: bool = False


class GovernanceBlock(_ArdModel):
    """Internal-only governance the ARD envelope does not carry."""

    owner: str
    control_level_min: Literal["high", "moderate", "low"] = "moderate"


class SkillRuntime(_ArdModel):
    """An agent skill's intrinsic runtime requirements, so the compiler can hydrate an interpreter node
    without fabricating anything (GraphWright RegistryEntry; mirrored per ADR-0003). Internal-only,
    never the ARD envelope; `agent_skill` only (validated like `requires`); absent when a skill has no
    special runtime needs. Intrinsic requirements only — the model is deployment config and stays out."""

    needs_interpreter: bool = False  # the skill runs code in the interpreter
    rlm: bool = False  # the auditable RLM-pattern marker (FR-1.4, FR-4.10)
    granted_subagents: list[str] = Field(default_factory=list)  # sub-agent names it may dispatch to
    # This skill's execution requires the interpreter's code-driven fan-out (task() dispatch) to be
    # triggered. A TYPED flag, NOT the trigger phrasing: the exact word (langchain-quickjs's "workflow")
    # is owned by GraphWright's runtime, which translates this flag into whatever the installed
    # interpreter version expects — so the magic word never enters the wire contract (ADR-0017). Implies
    # `needs_interpreter` (dynamic dispatch is exposed by the interpreter), but kept a distinct field:
    # a future interpreter-using skill might not need dynamic-dispatch triggering.
    requires_dynamic_dispatch: bool = False

    @model_validator(mode="after")
    def _dispatch_implies_interpreter(self) -> SkillRuntime:
        if self.requires_dynamic_dispatch and not self.needs_interpreter:
            raise ValueError(
                "requires_dynamic_dispatch implies needs_interpreter (task() fan-out is exposed by the "
                "interpreter); set needs_interpreter=True"
            )
        return self


class Pricing(_ArdModel):
    """What one call of a capability costs, in the product's credits (ADR-0162). Optional on every capability: one
    with no price is served free. A call is charged `per_call`, plus, when `metered`, what it used: its providers'
    cost converted by the product (`credits_per_usd`) and its tokens at `input_per_1k` and `output_per_1k` credits per
    thousand (for a model that reports no cost, such as a self-hosted one), held between `minimum` and `maximum`.
    Before it runs a call is held for `hold`, the most it can be charged, so it never overdraws."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid", strict=True)

    unit: Literal["credit"] = "credit"
    per_call: int = Field(default=0, ge=0)
    metered: bool = False
    #: Credits per thousand input and output tokens, charged as part of a metered price.
    input_per_1k: int = Field(default=0, ge=0)
    output_per_1k: int = Field(default=0, ge=0)
    #: The least a metered call is charged for its metered part.
    minimum: int = Field(default=0, ge=0)
    #: The most a metered call is charged for its metered part: what it is held for before it runs.
    maximum: Optional[int] = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _chargeable(self) -> Pricing:
        if self.metered and self.maximum is None:
            raise ValueError("a metered price names its maximum, the most a call is held for before it runs")
        if not self.metered and (self.maximum is not None or self.minimum or self.input_per_1k or self.output_per_1k):
            raise ValueError("minimum, maximum and token rates belong to a metered price; a fixed price is its per_call")
        if self.maximum is not None and self.minimum > self.maximum:
            raise ValueError(f"minimum {self.minimum} is more than maximum {self.maximum}")
        return self

    @property
    def hold(self) -> int:
        """The most one call can be charged."""
        return self.per_call + (self.maximum or 0)


class AgentBoundary(_ArdModel):
    """An agent capability's boundary (ADR-0161): what it takes and returns, and how it runs. Internal-only, never
    the ARD envelope; `agent` only (validated like `skill_runtime`). Contracts are `module:attr` pointers to Pydantic
    models, strings like `impl_ref`, so the registry stays metadata (ADR-0003)."""

    input_contract: str
    output_contract: str
    #: May the agent stop to ask a person, returning a suspended result that is resumed with the answer?
    may_pause: bool = False
    #: The output contract's value when the agent produces none (the graceful-degrade rule); `None` reports none.
    degrade: Optional[dict] = None
    #: The tier the agent is entered at: one named worker, the orchestrator (planning plus workers) or the whole
    #: assistant.
    entry: Literal["worker", "orchestrator", "chat_manager"] = "orchestrator"
    worker: Optional[str] = None
    #: How it acts (ADR-0161's modes), and the sandbox profile its code runs in, if any.
    code_mode: Literal["react", "ptc", "codeact", "rlm"] = "react"
    sandbox_profile: Optional[str] = None
    #: The contracts as JSON Schema, filled when the manifest is published, so a reader of the card knows what the
    #: agent takes and returns without the product's code.
    input_schema: Optional[dict] = None
    output_schema: Optional[dict] = None

    @model_validator(mode="after")
    def _check_boundary(self) -> AgentBoundary:
        for role, ref in (("input_contract", self.input_contract), ("output_contract", self.output_contract)):
            module, _, attr = ref.partition(":")
            if not module or not attr:
                raise ValueError(f"{role} {ref!r} must be a 'module:attr' pointer to a Pydantic model")
        if (self.entry == "worker") != bool(self.worker):
            raise ValueError("a worker entry names its worker (worker=...), and only a worker entry does")
        if self.sandbox_profile and self.code_mode == "react":
            raise ValueError("a sandbox profile runs code, so the agent needs a mode that writes it (ptc, codeact, "
                             "rlm), not react")
        return self


# The nominal type vocabulary GraphWright's lowering checker keys on (GraphWright ADR-0030 section 3). A
# MIRROR of a shared cross-repo contract, like the RegistryEntry schema above and the canonical-slug set in
# registry.py: the checker compares a port's type as an OPAQUE NAME string (two ports chain iff their type
# names are equal, no field-level reasoning), so the producer and the consumer of a chain-compatible shape
# MUST use the same name, and a typo silently breaks a chain check on GraphWright's side. We validate every
# declared type name against this set so the drift is caught in our own suite (the same discipline as the ARD
# schema mirror). Changing this set is a cross-repo coordination point with GraphWright's checker vocabulary.
NOMINAL_TYPE_VOCABULARY: frozenset[str] = frozenset(
    {
        # --- retrieval -> answer (T43) ---
        "text",  # a natural-language string (a query, an answer)
        "chunk_id",  # a chunk reference WITHOUT its text (id, plus provenance like source_doc_id)
        "chunk_with_text",  # a chunk reference WITH its text attached (only chunk_read produces it)
        "scored_chunk",  # a chunk reference carrying a relevance score (reranking's output)
        "graph_answer",  # the graph leg's cited answer ({answer?, evidence:[{entity_id, chunk_ids[]}]})
        "cited_extract",  # a citation: a chunk reference paired with the cited extract text ({chunk_id, extract})
        # --- ingestion -> graph (T44); the ingestion data shapes the retrieval names don't cover ---
        "document",  # a raw source document (a file/scan to parse) — parsing's input
        "parsed_doc",  # a handle to the cached structured parse (DoclingDocument) — parsing out -> chunking in
        "chunk",  # the ingestion chunk: id + full text + SUMMARY + index (distinct from chunk_with_text,
        # which is the query-side rehydrated id+text; embedding needs the summary this carries)
        "embedding",  # a chunk's dense+sparse vector record — embedding's output
        "extraction",  # chunk-anchored extracted facts (entity mentions + relationship facts) — graph_extraction out
        "entity_cluster",  # canonical mention clusters (human-verifiable proposals) — disambiguation's output
        "resolved_entity",  # entities + relationships linked to a canonical id (the knowledge graph) — resolution out
        "image",  # a raw image/scan (bytes) — vision_to_text's input
    }
)


class CapabilityInterface(BaseModel):
    """The governed typed I/O interface GraphWright's lowering checker verifies a realization against
    (GraphWright ADR-0030; our T43). A GraphWright VENDOR EXTENSION, not part of the ARD envelope: it rides
    on the `RegistryEntry` beside the internal governance blocks, so ARD-standard consumers ignore it. It is
    the DATA that flows between orchestration steps as named channels (the query, chunk references, the
    answer) — NOT the callable's config (model, keys, thresholds, top-k), which is deployment config.

    Nominal typing: the checker compares the SET of input/output type NAMES (opaque strings from
    `NOMINAL_TYPE_VOCABULARY`); port names are for readability only. So `inputs`/`outputs` are flat
    `port -> typeName` maps, and cardinality (list vs scalar) is NOT encoded — a port carrying many
    candidates and one carrying a single value both use the element name (`chunk_id`, never `chunk_id[]`).

    Plain `BaseModel`, NOT `_ArdModel`: the inner keys stay snake_case (`success_criterion`) even though the
    surrounding manifest is camelCase, because GraphWright's mirror (`TypedInterface`) carries no ARD alias
    and its `extra="forbid"` loader rejects camelCased inner keys. `extra="forbid"` here mirrors that —
    exactly the three keys, nothing else (GraphWright ADR-0030 section 2).
    """

    model_config = ConfigDict(extra="forbid")

    inputs: dict[str, str]
    outputs: dict[str, str]
    success_criterion: str

    @model_validator(mode="after")
    def _check_ports(self) -> CapabilityInterface:
        if not self.success_criterion.strip():
            raise ValueError("success_criterion must be a non-empty one-line purpose")
        for role, ports in (("inputs", self.inputs), ("outputs", self.outputs)):
            for port, type_name in ports.items():
                if not port.strip():
                    raise ValueError(f"{role} contains a blank port name")
                if type_name not in NOMINAL_TYPE_VOCABULARY:
                    raise ValueError(
                        f"{role} port {port!r} has type {type_name!r}, not in the agreed nominal type "
                        f"vocabulary {sorted(NOMINAL_TYPE_VOCABULARY)} (GraphWright ADR-0030 section 3); "
                        "strip any list sugar like '[]' and use the agreed element name"
                    )
        return self


class RegistryEntry(_ArdModel):
    """A governed registry record: the ARD envelope plus internal-only governance and eval fields.

    `kind` is the internal discriminator; the envelope's ARD `type` media-type is the interoperable
    face, kept consistent with `kind` here.
    """

    kind: EntryKind
    envelope: ArdEnvelope
    golden_eval_ref: Optional[str] = None
    response_bounds: Optional[ResponseBounds] = None  # required for callable kinds
    requires: list[str] = Field(default_factory=list)  # closure; agent_skill only
    skill_runtime: Optional[SkillRuntime] = None  # intrinsic runtime; agent_skill only (like requires)
    # GraphWright vendor extension (ADR-0030), optional: the governed typed I/O the compiler's lowering
    # checker verifies a realization against. `capability_interface` -> `capabilityInterface` on the wire
    # (to_camel), while the nested block keeps its snake_case keys (CapabilityInterface has no alias).
    capability_interface: Optional[CapabilityInterface] = None
    agent: Optional[AgentBoundary] = None  # the agent's boundary; agent only (ADR-0161)
    pricing: Optional[Pricing] = None  # what a call costs in credits; optional, callable kinds only (ADR-0162)
    governance: GovernanceBlock

    @model_validator(mode="after")
    def _check_record_invariants(self) -> RegistryEntry:
        if self.envelope.type != MEDIA_TYPE_BY_KIND[self.kind]:
            raise ValueError(
                f"envelope type {self.envelope.type!r} does not match kind {self.kind!r} "
                f"(expected {MEDIA_TYPE_BY_KIND[self.kind]!r})"
            )
        if self.kind in CALLABLE_KINDS:
            if self.response_bounds is None:
                raise ValueError(f"callable kind {self.kind!r} requires response_bounds")
        elif self.response_bounds is not None:
            raise ValueError(f"kind {self.kind!r} is not callable and carries no response_bounds")
        if self.requires and self.kind != "agent_skill":
            raise ValueError(f"a requires closure is only valid on an agent_skill, not {self.kind!r}")
        if self.skill_runtime is not None and self.kind != "agent_skill":
            raise ValueError(f"skill_runtime is only valid on an agent_skill, not {self.kind!r}")
        if (self.agent is not None) != (self.kind == "agent"):
            raise ValueError(f"an agent carries its boundary (agent=...), and only an agent does; this is {self.kind!r}")
        if self.pricing is not None and self.kind not in CALLABLE_KINDS:
            raise ValueError(f"only a kind that is called carries a price; a {self.kind!r} is not called")
        return self


# --- the shared ARD registry root (GraphWright docs/authoring/registry-root.md) ------------------
#
# One shared registry root, config-addressed by the ARD_REGISTRY_ROOT env var that GraphWright's
# RegistryStore also reads. RAG_Wright writes its manifests here; the compiler discovers them from
# the same directory. We never create a second or project-local root and never hardcode a path.

_DEFAULT_REGISTRY_ROOT = Path("~/.air/registry")  # `.air` mirrors the urn:air: scheme (registry-root.md)


def registry_root() -> Path:
    """Resolve the shared ARD registry root from `ARD_REGISTRY_ROOT`, creating it if absent.

    Defaults to `~/.air/registry` when the env var is unset (same default as GraphWright). A leading
    `~` is expanded; no absolute path is baked into source. An empty root is a valid, zero-entry
    catalog, so this always returns a usable directory.
    """
    raw = os.environ.get("ARD_REGISTRY_ROOT", "").strip()
    root = Path(raw).expanduser() if raw else _DEFAULT_REGISTRY_ROOT.expanduser()
    root.mkdir(parents=True, exist_ok=True)
    return root


def write_manifest(entry: RegistryEntry, *, root: Optional[Path] = None) -> Path:
    """Write an authored manifest to `<root>/<slug>.json`, the flat top-level ARD layout.

    The identifier must be one of our own URNs (`urn:air:dreamai.io:rag_wright:<slug>`) — this is the
    exact-publisher check for what we author, distinct from `ArdEnvelope`'s generic `urn:air:` schema
    mirror. The file is named after the URN's final segment; identity is the `identifier` field
    inside. Serialized ARD-shaped (camelCase on the wire) per ADR-0005.
    """
    identifier = entry.envelope.identifier
    if not identifier.startswith(RAG_URN_PREFIX):
        raise ValueError(
            f"manifest identifier {identifier!r} is not one of ours; expected it to start with "
            f"{RAG_URN_PREFIX!r} (urn:air:dreamai.io:rag_wright:<slug>)"
        )
    slug = identifier.rsplit(":", 1)[-1]
    target = (root if root is not None else registry_root()) / f"{slug}.json"
    target.write_text(entry.model_dump_json(by_alias=True, indent=2), encoding="utf-8")
    return target
