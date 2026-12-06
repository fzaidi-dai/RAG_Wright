"""PS-7 (G15): `pack_store(ws, cls, *args, **kwargs)` is the one public way to build a pack store extension (or any
object wrapping the workspace store) -- `ws._store` stays private, and nothing a product copies from uses it.
The reference pack's part: its seam builds its stores through `pack_store`, and its source never reaches `ws._store`."""
from __future__ import annotations

from pathlib import Path

from rag_wright.api import EngineConfig, StoreConfig
from rag_wright.api.workspace import WorkspaceHandle

_STORE = object()


def _ws():
    return WorkspaceHandle(_STORE, EngineConfig(store=StoreConfig("localhost", 2480, "u", "p")), "t")


def test_the_reference_seam_builds_its_pack_stores_through_pack_store(monkeypatch):
    import rag_wright.packs.reference_seam as seam_mod

    built = []

    class _FakeContracts:
        def __init__(self, store):
            built.append(store)

        def contract_terms(self, contract_id):
            return [contract_id]

    monkeypatch.setattr(seam_mod, "ContractKGStore", _FakeContracts)
    monkeypatch.setattr(seam_mod, "load_reference_pack", lambda: None)
    assert seam_mod.ContractComplianceSeam(config=object()).contract_terms(_ws(), "C1") == ["C1"]
    assert built == [_STORE]


def test_the_reference_pack_source_never_reaches_ws_store():
    # The pack's half of test_pack_store.py::test_nothing_a_product_copies_from_reaches_ws_store (RX-2 split).
    import rag_wright.packs

    root = Path(rag_wright.packs.__file__).resolve().parent  # wherever the pack is installed, not the engine's tree
    files = sorted(root.rglob("*.py"))
    assert files, root  # an empty scan would pass with nothing checked
    offenders = [str(f.relative_to(root)) for f in files if "ws._store" in f.read_text(errors="ignore")]
    assert offenders == []
