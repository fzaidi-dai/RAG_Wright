"""AG-1 (ADR-0161, ADR-0041 amended): `agent`, the capability kind whose chaining is the model's own.

An agent capability is registered, discovered and invoked by name like a subgraph or a model. Its manifest declares
its boundary: the input and output contracts (Pydantic models, by `module:attr`), whether it may pause for a person,
its degrade value, its entry tier, its code-acting mode and its sandbox profile. Its ARD type is the generic Agent
Card (`application/agent-card+json`, ARD v0.91 section 3.3): it is served over MCP and its own door, not A2A.
"""

from __future__ import annotations

import json

import pytest
from pydantic import BaseModel, ValidationError

from rag_wright.capabilities import manifests as m
from rag_wright.capabilities import registry as r
from rag_wright.capabilities.ard import CALLABLE_KINDS, MEDIA_TYPE_BY_KIND, AgentBoundary
from rag_wright.capabilities.manifests import CapabilityManifest, agent_contracts


class TriageQuestion(BaseModel):
    incident: str


class TriageAnswer(BaseModel):
    severity: str
    reasons: list[str] = []


def triage_agent(resources):
    """What the impl_ref points at: a factory returning the agent's door."""
    return object()


_BOUNDARY = AgentBoundary(input_contract="tests.capabilities.test_agent_kind:TriageQuestion",
                          output_contract="tests.capabilities.test_agent_kind:TriageAnswer",
                          may_pause=True, degrade={"severity": "unknown", "reasons": []})


def _agent(**changes) -> CapabilityManifest:
    fields = dict(slug="incident_triage_agent", kind="agent", display_name="Incident triage agent",
                  description="Investigates an incident with its tools and grades its severity.",
                  representative_queries=("investigate this incident and grade it", "how bad is this outage"),
                  impl_ref="tests.capabilities.test_agent_kind:triage_agent", agent=_BOUNDARY)
    return CapabilityManifest(**{**fields, **changes})


@pytest.fixture
def catalog(monkeypatch):
    monkeypatch.setattr(m, "MANIFEST_SPECS", {})
    monkeypatch.setattr(r, "_canonical_slugs", set(r.ENGINE_CAPABILITY_SLUGS))
    r.register_canonical_slugs(["incident_triage_agent"])
    m.register_capability(_agent())


def test_AGENT_IS_A_CALLABLE_KIND_PUBLISHED_AS_A_GENERIC_AGENT_CARD() -> None:
    assert "agent" in CALLABLE_KINDS
    assert MEDIA_TYPE_BY_KIND["agent"] == "application/agent-card+json"


def test_AN_AGENT_MANIFEST_AUTHORS_ITS_BOUNDARY_ONTO_THE_ARD_ENTRY(catalog) -> None:
    entry = m.author("incident_triage_agent")
    wire = json.loads(entry.model_dump_json(by_alias=True))

    assert wire["kind"] == "agent" and wire["envelope"]["type"] == "application/agent-card+json"
    assert wire["responseBounds"], "an agent is called, so it declares its response bounds"
    assert wire["agent"]["outputContract"].endswith(":TriageAnswer") and wire["agent"]["mayPause"] is True
    assert wire["agent"]["entry"] == "orchestrator" and wire["agent"]["codeMode"] == "react"


def test_AN_AGENT_NEEDS_ITS_BOUNDARY_AND_AN_IMPL_REF() -> None:
    with pytest.raises(ValueError, match="boundary"):
        _agent(agent=None)
    with pytest.raises(ValueError, match="impl_ref"):
        _agent(impl_ref=None)


def test_ONLY_AN_AGENT_CARRIES_A_BOUNDARY() -> None:
    with pytest.raises(ValueError, match="agent"):
        CapabilityManifest(slug="x", kind="model", display_name="X", description="x", representative_queries=("a", "b"),
                           impl_ref="m:x", agent=_BOUNDARY)


def test_A_WORKER_ENTRY_NAMES_ITS_WORKER_AND_ONLY_IT_DOES() -> None:
    contracts = {"input_contract": "a:B", "output_contract": "a:C"}
    assert AgentBoundary(**contracts, entry="worker", worker="report_worker").worker == "report_worker"
    with pytest.raises(ValidationError, match="worker"):
        AgentBoundary(**contracts, entry="worker")
    with pytest.raises(ValidationError, match="worker"):
        AgentBoundary(**contracts, entry="orchestrator", worker="report_worker")


def test_A_SANDBOX_PROFILE_NEEDS_A_MODE_THAT_WRITES_CODE() -> None:
    contracts = {"input_contract": "a:B", "output_contract": "a:C"}
    assert AgentBoundary(**contracts, code_mode="rlm", sandbox_profile="py").sandbox_profile == "py"
    with pytest.raises(ValidationError, match="sandbox"):
        AgentBoundary(**contracts, sandbox_profile="py")
    with pytest.raises(ValidationError):
        AgentBoundary(**contracts, code_mode="freestyle")
    with pytest.raises(ValidationError, match="module:attr"):
        AgentBoundary(input_contract="NoColon", output_contract="a:C")


def test_AN_AGENTS_CONTRACTS_RESOLVE_TO_ITS_MODELS(catalog) -> None:
    assert agent_contracts("incident_triage_agent") == (TriageQuestion, TriageAnswer)


def test_A_PUBLISHED_AGENT_CARD_CARRIES_ITS_CONTRACTS_AS_JSON_SCHEMA(catalog, tmp_path) -> None:
    """AG-4: published to an ARD root, the card says what the agent takes and returns without the product's code."""
    path = m.publish("incident_triage_agent", root=tmp_path)
    card = json.loads(path.read_text())

    assert path.name == "incident_triage_agent.json" and card["envelope"]["type"] == "application/agent-card+json"
    assert card["agent"]["inputSchema"]["properties"]["incident"]["type"] == "string"
    assert set(card["agent"]["outputSchema"]["properties"]) == {"severity", "reasons"}
    assert card["envelope"]["identifier"] == "urn:air:dreamai.io:rag_wright:incident_triage_agent"
