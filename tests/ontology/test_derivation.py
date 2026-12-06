"""Tests for the entity registry (T8, FR-C.8 / FR-C.7, RAC-8).

The registry is the closed set entity resolution resolves against: lookup is by canonical name, ticker or alias,
case- and punctuation-insensitive, and closed-world (unknown surface forms resolve to None, never fabricated) --
this is what prevents the graph from fragmenting. The registry here is hand-built with the engine's default
surface normalizer; the reference pack's ontology reconciliation and its registry builder are tested in
the reference project (RX-2, ADR-0150).
"""


from rag_wright.contracts.identifiers import EntityId
from rag_wright.ontology.registry import EntityRegistry, RegistryRecord


# --- entity registry: canonical id + closed-world lookup (RAC-8, FR-C.7) -------------------


def _registry():
    registry = EntityRegistry()
    registry.add(RegistryRecord(entity_id=EntityId.of("org-0001"), canonical_name="Northwind Robotics Inc.",
                                ticker="NWR", aliases=["Northwind Automation, Inc."]))  # former-name alias
    registry.add(RegistryRecord(entity_id=EntityId.of("org-0002"), canonical_name="Cascade Analytics Corporation",
                                ticker="CSCA"))
    registry.add(RegistryRecord(entity_id=EntityId.of("org-0003"), canonical_name="HARBOR FREIGHT LINES",
                                ticker="HFL"))
    return registry


def test_registry_resolves_by_ticker_and_alias():
    reg = _registry()
    assert reg.resolve("NWR") == EntityId.of("org-0001")
    assert reg.resolve("Northwind Automation, Inc.") == EntityId.of("org-0001")  # former-name alias


def test_registry_lookup_is_case_and_punctuation_insensitive():
    reg = _registry()
    assert reg.resolve("northwind robotics inc") == EntityId.of("org-0001")


def test_registry_is_closed_world_unknown_resolves_to_none():
    reg = _registry()
    assert reg.resolve("Nonpublic Family Holdings LLC") is None  # not fabricated


def test_registry_get_by_canonical_id():
    reg = _registry()
    record = reg.get(EntityId.of("org-0001"))
    assert isinstance(record, RegistryRecord)
    assert record.canonical_name == "Northwind Robotics Inc."
    assert record.ticker == "NWR"
