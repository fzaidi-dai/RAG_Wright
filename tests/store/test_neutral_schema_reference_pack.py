"""ING-8a: the contract reference pack's schema is created only when asked for, once per store. Moved verbatim from
tests/store/test_neutral_schema.py by RX-2 (ADR-0150); leaves with the pack. Hermetic: a recording store."""
from __future__ import annotations

from rag_wright.store.arcadedb import ArcadeDBStore

# Helpers copied from the engine's test_neutral_schema.py so this file stands alone when it moves (RX-2).
_ENGINE_TYPES = {"Chunk", "Entity", "Relationship", "Mentions", "Span", "Document", "EmbeddedIn", "AttachedTo"}


_CONTRACT_TYPES = {"Clause", "PropertyValue", "Contract", "HasProperty", "IsExceptionTo", "CAPS", "BOUNDED_BY",
                   "GOVERNED_BY", "HAS_FAVORABILITY"}


def _recording(pack_ttl=None):
    store = ArcadeDBStore.__new__(ArcadeDBStore)
    store._client, store._database, store._pack_ttl = None, "scratch", pack_ttl
    cmds: list[str] = []
    store._command = cmds.append
    store.type_names = lambda: set()
    store.index_names = lambda: set()
    return store, cmds


def _created(cmds):
    return {c.split()[3] for c in cmds if c.startswith(("CREATE VERTEX TYPE", "CREATE EDGE TYPE"))}


def test_the_reference_contract_schema_is_created_on_request():
    from rag_wright.packs.contracts.capabilities.contract_kg_store import ContractKGStore

    store, cmds = _recording()
    ContractKGStore(store)  # the reference pack ensures its declared schema + its own typed property edges
    assert _CONTRACT_TYPES <= _created(cmds) and not _created(cmds) & _ENGINE_TYPES


def test_the_reference_pack_ensures_its_own_schema_once_per_store():
    from rag_wright.packs.contracts.capabilities.contract_kg_store import ContractKGStore

    store, cmds = _recording()
    ContractKGStore(store)
    first = len(cmds)
    ContractKGStore(store)  # a second wrapper over the same store: no repeated DDL
    assert first and len(cmds) == first and "Clause" in _created(cmds)
    ContractKGStore(object())  # a store without packs (a test fake) is left alone
