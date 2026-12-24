"""EP-CORE-3 (ADR-0118): the engine ships an EMPTY ARD catalog -- a developer registers their product's
capabilities at runtime. The engine's own suite registers the engine's generic capabilities here, at conftest IMPORT
time (before any test module is collected -- some tests parametrize over `MANIFEST_SPECS` at collection). A test
that needs a domain capability registers a neutral one itself, into a copy of the catalog. The contract/compliance
reference pack the suite once loaded left the engine (ADR-0150).

Network guard (ING-9): a test that is not marked live (`model`, `store`, `parse`, `embed`, `rerank`, `ner`)
must not reach the network. Unmocked model calls in the default suite cost real money twice (a vision-OCR
escalation on a synthetic PDF), so any non-local lookup is blocked AND fails the test, naming the host.
"""
import functools
import os
import re
import socket

import pytest

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")  # litellm's bundled price table, not a GitHub fetch
# Cached Hugging Face models (docling layout, tokenizers) load without a hub freshness check. The hub reads this at
# import, so it is set here; a live run that must download a model first sets HF_HUB_OFFLINE=0.
os.environ.setdefault("HF_HUB_OFFLINE", "1")

from rag_wright.capabilities.manifests import engine_capabilities, register_capability  # noqa: E402

for _manifest in engine_capabilities():
    register_capability(_manifest)

_LIVE_MARKERS = {"model", "store", "parse", "embed", "rerank", "ner", "valkey", "oauth", "sandbox", "postgres"}
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0", ""}


@pytest.fixture(autouse=True)
def _no_network_unless_live(request, monkeypatch):
    if _LIVE_MARKERS & {m.name for m in request.node.iter_markers()}:
        yield
        return
    # PS-99: a hermetic test's scripted turns are not a run anyone needs to read, so tracing is off for it even when
    # `.env` turns tracing on for the live runs (a test of tracing patches the emitter itself).
    monkeypatch.setenv("RAG_TRACE_LEVEL", "off")
    attempts: list[str] = []
    real_getaddrinfo = socket.getaddrinfo

    def guarded(host, *args, **kwargs):
        name = host.decode() if isinstance(host, bytes) else str(host)
        if name in _LOCAL_HOSTS or name.startswith("127."):
            return real_getaddrinfo(host, *args, **kwargs)
        attempts.append(name)
        raise OSError(f"test network guard: lookup of {name} blocked (mock it, or mark the test live)")

    monkeypatch.setattr(socket, "getaddrinfo", guarded)
    yield
    if attempts:
        pytest.fail(f"this test tried to reach {sorted(set(attempts))}: mock the call, or mark the test live")


# ADR-0146: the harness registers and calls its decision model itself, so any hermetic test that starts an agent run
# (the harness's own, and the MCP server's long runs, tenancy, metering and paywall tests) would really call it when
# a key is set. Here the real capability's call fails and the decider routes as before, as for a deployment without
# the credentials. A test that wants the router patches `ainvoke_model` or stubs the capability itself; a live test
# (`model`) keeps the real one.
@pytest.fixture(autouse=True)
def _no_decision_model_unless_asked(request, monkeypatch):
    if request.node.get_closest_marker("model"):
        return
    import rag_wright.api
    import rag_wright.capabilities.jev_decision as jev

    invoke, real = rag_wright.api.ainvoke_model, jev.jev_decision

    @functools.wraps(invoke)  # the public surface still reads as itself (the API reference test)
    async def no_decision_model(name: str, inputs: dict, **kwargs: object) -> object:
        if name == "jev_decision" and jev.jev_decision is real:
            raise RuntimeError("the decision model is not called in a hermetic test")
        return await invoke(name, inputs, **kwargs)

    monkeypatch.setattr(rag_wright.api, "ainvoke_model", no_decision_model)


# ING-CLEAN: a live store test leaves no database behind. The databases created DURING a `store` test whose names
# follow the test convention are dropped after it; anything that existed before the test is never touched.
_TEST_DB = re.compile(r"^(ragwright_test_\w+|ragwright_doccheck_\w+|\w+_live)$")


def _database_names() -> set[str] | None:
    import base64
    import json
    import urllib.request

    host, port = os.environ.get("ARCADEDB_HOST", "localhost"), os.environ.get("ARCADEDB_PORT", "2480")
    user, password = os.environ.get("ARCADEDB_USER"), os.environ.get("ARCADEDB_PASSWORD")
    if not (user and password):
        return None
    req = urllib.request.Request(f"http://{host}:{port}/api/v1/databases")
    req.add_header("Authorization", "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode())
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310 - the local test ArcadeDB
            return set(json.load(resp)["result"])
    except Exception:  # noqa: BLE001 - no store reachable: nothing to clean
        return None


@pytest.fixture(autouse=True)
def _drop_test_databases(request):
    if not request.node.get_closest_marker("store"):
        yield
        return
    from dotenv import load_dotenv

    load_dotenv(".env")
    before = _database_names()
    yield
    after = _database_names()
    if before is None or after is None:
        return
    from rag_wright.store.arcadedb import ArcadeDBStore

    for name in sorted(after - before):
        if _TEST_DB.match(name):
            store = ArcadeDBStore.from_env(database=name)
            store.drop()
            store.close()
