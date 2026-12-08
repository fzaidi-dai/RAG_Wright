"""CR-3 (ADR-0162): a capability may carry a price, in the product's credits, published on its ARD card.

A price is optional: a capability with none is valid, publishes a card with no `pricing`, and is served free. A
price is a fixed number of credits per call, the metered cost converted by the product (`metered`), or both; a
metered price names the most a call may be held for (`maximum`), so a call can be held before it runs. Only a kind
that is called carries one.
"""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from rag_wright.capabilities import manifests as m
from rag_wright.capabilities import registry as r
from rag_wright.pack_sdk import Pricing
from tests.capabilities.test_agent_kind import _agent


@pytest.fixture
def catalog(monkeypatch):
    monkeypatch.setattr(m, "MANIFEST_SPECS", {})
    monkeypatch.setattr(r, "_canonical_slugs", set(r.ENGINE_CAPABILITY_SLUGS))
    r.register_canonical_slugs(["incident_triage_agent"])


def _published(tmp_path, **changes) -> dict:
    m.register_capability(_agent(**changes))
    return json.loads(m.publish("incident_triage_agent", root=tmp_path).read_text())


def test_A_CAPABILITY_WITH_NO_PRICE_IS_VALID_AND_ITS_CARD_CARRIES_NONE(catalog, tmp_path) -> None:
    card = _published(tmp_path)
    assert card.get("pricing") is None and m.MANIFEST_SPECS["incident_triage_agent"].pricing is None


def test_A_PRICE_IS_PUBLISHED_ON_THE_CARD(catalog, tmp_path) -> None:
    card = _published(tmp_path, pricing=Pricing(per_call=5, metered=True, minimum=10, maximum=500))
    assert card["pricing"] == {"perCall": 5, "metered": True, "minimum": 10, "maximum": 500, "unit": "credit",
                               "inputPer1K": 0, "outputPer1K": 0}


def test_A_PRICE_THAT_CANNOT_BE_CHARGED_IS_REFUSED_WHEN_WRITTEN() -> None:
    with pytest.raises(ValidationError):
        Pricing(per_call=-1)
    with pytest.raises(ValidationError, match="maximum"):
        Pricing(metered=True)
    with pytest.raises(ValidationError, match="minimum"):
        Pricing(metered=True, minimum=50, maximum=10)
    with pytest.raises(ValidationError, match="maximum"):
        Pricing(per_call=5, maximum=10)  # a fixed price holds itself; a maximum is for a metered one
    with pytest.raises(ValidationError):
        Pricing(per_call=1.5)  # credits are whole numbers
    with pytest.raises(ValidationError, match="token"):
        Pricing(per_call=1, input_per_1k=2)  # token rates are part of a metered price


def test_ONLY_A_KIND_THAT_IS_CALLED_CARRIES_A_PRICE() -> None:
    with pytest.raises(ValueError, match="price"):
        m.CapabilityManifest(slug="a_method", kind="agent_skill", display_name="A method", description="A method.",
                             representative_queries=("do a thing", "do another"), pricing=Pricing(per_call=1))


def test_THE_MOST_A_CALL_IS_HELD_FOR() -> None:
    assert Pricing(per_call=5).hold == 5
    assert Pricing(per_call=5, metered=True, maximum=100).hold == 105
    assert Pricing(metered=True, minimum=10, maximum=100).hold == 100


def test_THE_PLATE_DESK_PRICED_IS_PUBLISHED_AND_READ_BACK_BY_A_REGISTRY_READER(monkeypatch, tmp_path) -> None:
    """The worked example, priced, published to an ARD root, and read back as `RegistryEntry` as a reader would."""
    import dataclasses

    import examples.agent_quickstart as desk
    from rag_wright.capabilities.ard import RegistryEntry

    monkeypatch.setattr(m, "MANIFEST_SPECS", {})
    monkeypatch.setattr(r, "_canonical_slugs", set(r.ENGINE_CAPABILITY_SLUGS))
    desk.register()
    priced = dataclasses.replace(m.MANIFEST_SPECS[desk.SLUG], pricing=Pricing(metered=True, minimum=1, maximum=200))
    m.MANIFEST_SPECS[desk.SLUG] = priced

    entry = RegistryEntry.model_validate_json(m.publish(desk.SLUG, root=tmp_path).read_text())
    assert entry.pricing == Pricing(metered=True, minimum=1, maximum=200) and entry.pricing.hold == 200
