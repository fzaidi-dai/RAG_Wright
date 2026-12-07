"""EP-RT-3 (ADR-0117): the capability-authoring contract, pinned as a conformance guardrail.

These invariants are exactly what `.claude/skills/authoring-a-capability/SKILL.md` teaches, so the skill cannot
silently drift from the code: a canonical slug is either ARD-published (has a `CapabilityManifest`) or reserved/
internal (no manifest); no manifest exists for a non-canonical slug; every manifest kind is a real ARD kind; and
every wired invoker adapter is a canonical slug whose manifest declares the matching kind (the authoring-level
counterpart of the invoker's own drift guard).

The catalog checked is the engine's own capabilities plus two a product registers (a neutral `model` with an
`impl_ref` and a neutral `function`), each with its slug added to the canonical whitelist the way a pack's `register()`
adds it; both go into copies of the runtime catalog and the whitelist, so the checks do not depend on what the conftest
registered."""
from __future__ import annotations

import pytest
from pydantic import BaseModel

from rag_wright.api import invoke as _invoke
from rag_wright.capabilities import manifests as m
from rag_wright.capabilities import registry as r
from rag_wright.capabilities.ard import MEDIA_TYPE_BY_KIND, AgentBoundary
from rag_wright.capabilities.manifests import CapabilityManifest, engine_capabilities
from rag_wright.capabilities.registry import canonical_capability_slugs


def incident_triage(resources, inputs):
    """The neutral model capability's implementation (what its `impl_ref` points at)."""
    return {"severity": "high"}


class IncidentQuestion(BaseModel):
    incident: str


class IncidentFindings(BaseModel):
    severity: str
    causes: list[str] = []


def incident_investigator(resources):
    """The neutral agent capability's factory (what its `impl_ref` points at): `(resources) -> door`."""
    return object()


_PRODUCT_CAPABILITIES = (
    CapabilityManifest(
        slug="incident_triage", kind="model", display_name="Incident triage",
        description="Grade an incident report's severity.",
        representative_queries=("how severe is this incident", "triage an incident report"),
        impl_ref="tests.capabilities.test_authoring_contract:incident_triage"),
    CapabilityManifest(
        slug="incident_lookup", kind="function", display_name="Incident lookup",
        description="Look up the incidents recorded against a system.",
        representative_queries=("which incidents affected the billing system", "list the open incidents for a system")),
    CapabilityManifest(
        slug="incident_investigation", kind="agent", display_name="Incident investigation",
        description="Investigates an incident with its tools and reports its severity and causes.",
        representative_queries=("investigate why the billing system went down", "find the causes of this incident"),
        impl_ref="tests.capabilities.test_authoring_contract:incident_investigator",
        agent=AgentBoundary(input_contract="tests.capabilities.test_authoring_contract:IncidentQuestion",
                            output_contract="tests.capabilities.test_authoring_contract:IncidentFindings",
                            degrade={"severity": "unknown"})),
)


@pytest.fixture(autouse=True)
def _catalog(monkeypatch):
    monkeypatch.setattr(m, "MANIFEST_SPECS", {})
    monkeypatch.setattr(r, "_canonical_slugs", set(r.ENGINE_CAPABILITY_SLUGS))
    r.register_canonical_slugs(c.slug for c in _PRODUCT_CAPABILITIES)  # what a pack's register() does
    for manifest in (*engine_capabilities(), *_PRODUCT_CAPABILITIES):
        m.register_capability(manifest)

# Canonical slugs that are deliberately NOT ARD-published (reserved / internal-only; no CapabilityManifest).
# `ontology_registry_derivation` is an FR "foundation derivation" slug -- a reserved name with no standalone
# invocation (the FR-C.8 placeholder with no implementation yet; OKF's okf_compile was retired, ADR-0127). Pinning this set means adding a NEW canonical slug without its manifest fails here -- the
# exact authoring mistake the skill warns about. (EP-RT-1b published span_relevance_judgment.)
_RESERVED_WITHOUT_MANIFEST = {
    "ontology_registry_derivation",
    # EP-CORE-1b-iii: internal ingestion-pipeline steps, composed by direct import (not agent-facing ARD
    # caps), de-registered from the reference pack after DD-3/4/5 removed their domain-vocab coupling.
    "graph_extraction",
    "entity_disambiguation",
    "entity_resolution",
}


def test_no_manifest_authored_for_a_non_canonical_slug():
    assert set(m.MANIFEST_SPECS) <= set(canonical_capability_slugs()), (
        f"manifest(s) authored under non-canonical slug(s): {sorted(set(m.MANIFEST_SPECS) - set(canonical_capability_slugs()))}")


def test_reserved_without_manifest_is_the_known_allowlist():
    """A canonical slug is ARD-published (manifest) OR reserved/internal (no manifest) -- and the reserved set is
    fixed, so a newly-added slug without its manifest surfaces here."""
    unpublished = set(canonical_capability_slugs()) - set(m.MANIFEST_SPECS)
    assert unpublished == _RESERVED_WITHOUT_MANIFEST, (
        f"unexpected unpublished slug(s) {sorted(unpublished - _RESERVED_WITHOUT_MANIFEST)} "
        f"(author a manifest, or add to the reserved allowlist); "
        f"stale reserved entries {sorted(_RESERVED_WITHOUT_MANIFEST - unpublished)}")


def test_every_manifest_declares_a_real_ard_kind():
    for slug, spec in m.MANIFEST_SPECS.items():
        assert spec.kind in MEDIA_TYPE_BY_KIND, f"{slug}: kind {spec.kind!r} is not an ARD kind"


def test_every_invoker_adapter_is_a_canonical_slug_with_matching_manifest_kind():
    """Authoring-level drift guard: an adapter wired in the invoker must name a published capability whose manifest
    kind matches the invoker that dispatches it."""
    for name, kind in _invoke._invocable_names().items():
        assert name in canonical_capability_slugs(), f"adapter {name!r} is not a canonical slug"
        assert name in m.MANIFEST_SPECS, f"adapter {name!r} has no ARD manifest"
        assert m.MANIFEST_SPECS[name].kind == kind, (
            f"adapter {name!r} dispatched as {kind!r} but its manifest declares {m.MANIFEST_SPECS[name].kind!r}")


def test_every_registered_impl_ref_resolves_to_a_callable():
    # ING-5: the kind check above reads the kind from the same manifest, so it cannot catch a broken `impl_ref`;
    # this resolves each one (`module:attr`) the way the invoker will
    from rag_wright.capabilities.invoke import capability_impl

    broken = []
    for slug, manifest in m.MANIFEST_SPECS.items():
        if not manifest.impl_ref:
            continue
        try:
            impl = capability_impl(slug)
        except Exception as exc:  # noqa: BLE001 - report every broken ref, not the first
            broken.append(f"{slug}: {manifest.impl_ref} -> {type(exc).__name__}: {exc}")
            continue
        if not callable(impl):
            broken.append(f"{slug}: {manifest.impl_ref} is not callable")
    assert not broken, "\n".join(broken)


def test_every_agent_declares_contracts_that_resolve_and_a_degrade_that_fits_them():
    """AG-1 (ADR-0161): an agent's boundary is code the catalog can check -- its contracts import as Pydantic models,
    and its degrade value is an instance of its output contract -- so a broken pointer fails here, not mid-run."""
    broken = []
    for slug, manifest in m.MANIFEST_SPECS.items():
        if manifest.kind != "agent":
            continue
        try:
            _given, returned = m.agent_contracts(slug)
            if manifest.agent.degrade is not None:
                returned.model_validate(manifest.agent.degrade)
        except Exception as exc:  # noqa: BLE001 - report every broken agent, not the first
            broken.append(f"{slug}: {type(exc).__name__}: {exc}")
    assert not broken, "\n".join(broken)
