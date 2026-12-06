"""EP-API-4a (ADR-0117) + ING-8d: the options catalog on EngineConfig + its threading through the ingestion adapter.
A product tunes ingest through `EngineConfig.options`, not environment variables. The generic `IngestOptions` holds
only engine knobs (`tuning`); a domain pack's own knobs travel in `EngineOptions.packs[<pack name>]` (ING-8d), so
the engine never names a domain field."""
from __future__ import annotations

import dataclasses

from rag_wright.api import EngineConfig, IngestOptions, StoreConfig


def _store_cfg():
    return StoreConfig(host="h", port="1", user="u", password="p")


def test_generic_ingest_options_hold_only_engine_knobs():
    assert [f.name for f in dataclasses.fields(IngestOptions)] == ["tuning"]
    opts = EngineConfig(store=_store_cfg()).options
    assert opts.ingest.tuning is None
    assert dict(opts.packs) == {}  # no pack configured -> each pack uses its own defaults
