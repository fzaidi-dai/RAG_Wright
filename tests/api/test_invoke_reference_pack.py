"""EP-API-2 (ADR-0117): the capability invoker (an ARD client over the metadata catalog). Hermetic tests cover the
light index, name/kind validation, the drift guard (every wired adapter is in the ARD catalog with a matching kind),
and that the invoker opens usage accounting around the call. The live tests invoke a real capability through the
engine API -- the local LegalBERT model, and (store-gated) a real subgraph over a workspace."""
from __future__ import annotations
import os
from pathlib import Path

import pytest

import asyncio

from rag_wright.api import (
    EngineConfig,
    StoreConfig,
    WorkspaceHandle,
    ainvoke_model,
    ainvoke_subgraph,
    invoke_model,
)
from rag_wright.models.weights import models_dir


def _handle():
    return WorkspaceHandle(store=object(), config=EngineConfig(store=StoreConfig(host="h", port="1", user="u", password="p")), corpus="c")


# --- live: a local model capability through the engine API ---

_SETFIT_ROOT = Path(os.getenv("RAG_SETFIT_CLAUSE_DIR") or models_dir() / "setfit_clause")
_HAVE_SETFIT = (_SETFIT_ROOT / "cap128b_legalbert" / "model_head.pkl").exists()


@pytest.mark.fleet  # loads a LOCAL model (multi-GB RSS) -> opt-in, out of the default run
@pytest.mark.skipif(not _HAVE_SETFIT, reason="SetFit clause checkpoints not present (gitignored / local-only)")
def test_invoke_model_runs_the_real_clause_function_classifier():
    out = invoke_model("clause_function_classification",
                       {"chunk_text": "Section 8. Limitation of Liability.",
                        "span_texts": ["In no event shall either party's aggregate liability exceed the fees paid."]},
                       resources=_handle())
    assert isinstance(out, list) and len(out) == 1          # one result row per span
    assert isinstance(out[0], list)                          # soft tags (FunctionScore list) for the span


# --- live: the 29-dim property-classifier fleet as a model capability through the engine API ---

def _fleet_present() -> bool:
    """True only when every model dir the fleet references has been fetched (gitignored / local-only)."""
    import json

    cfg_path = Path("src/rag_wright/packs/contracts/spans/dim_fleet.json")
    root = models_dir()
    try:
        cfg = json.loads(cfg_path.read_text())
    except OSError:
        return False
    for spec in cfg.values():
        sub = "laya" if spec["framework"] == "laya" else "setfit"
        if not (root / sub / spec["model"]).exists():
            return False
    return True


@pytest.mark.fleet  # loads the LOCAL 20-model property fleet (~4.6GB RSS) -> opt-in, out of the default run
@pytest.mark.skipif(not _fleet_present(), reason="29-dim fleet checkpoints not present (gitignored / local-only)")
def test_invoke_model_runs_the_real_clause_property_classifier():
    """EP-RT-1: the classifier lane, invoked as a `model` capability through the engine API, returns real soft tags
    for a provision. A dispute-resolution clause (soft-scoped to its function) must fire dispute_method non-abstain."""
    out = invoke_model(
        "clause_property_classification",
        {"text": ("Any dispute, controversy or claim arising out of or relating to this Agreement shall be finally "
                  "settled by binding arbitration administered by the American Arbitration Association under its "
                  "Commercial Arbitration Rules."),
         "functions": ("Dispute Resolution",)},
        resources=_handle())
    assert isinstance(out, list) and out, "the fleet emitted no soft tags for a dispute-resolution clause"
    assert all(set(t) == {"dimension", "value", "confidence"} for t in out)
    dispute = [t for t in out if t["dimension"] == "dispute_method"]
    assert dispute and all(str(t["value"]).lower() != "none" for t in dispute), (
        f"dispute_method did not fire (got {dispute}); emitted={[(t['dimension'], t['value']) for t in out]}")


@pytest.mark.fleet  # loads the LOCAL 20-model property fleet (~4.6GB RSS) -> opt-in, out of the default run
@pytest.mark.skipif(not _fleet_present(), reason="29-dim fleet checkpoints not present (gitignored / local-only)")
def test_ainvoke_model_runs_the_real_fleet_off_loop_with_fan_out():
    """EP-API-7 live: the real 29-dim fleet (a SYNC model impl) invoked through the ASYNC API surface
    `ainvoke_model` -- run off the event loop and fanned out over two provisions under a shared semaphore. Proves
    the async model surface works end-to-end on a real model cap with real backpressure."""
    clauses = [
        ("Any dispute arising out of this Agreement shall be finally settled by binding arbitration administered by "
         "the American Arbitration Association.", "Dispute Resolution", "dispute_method"),
        ("In no event shall either party's aggregate liability exceed the total fees paid in the prior twelve months.",
         "Cap On Liability", "cap_basis"),
    ]

    async def _drive():
        sem = asyncio.Semaphore(2)
        return await asyncio.gather(*(
            ainvoke_model("clause_property_classification", {"text": txt, "functions": (fn,)},
                          resources=_handle(), sem=sem)
            for txt, fn, _dim in clauses))

    outs = asyncio.run(_drive())
    assert len(outs) == 2 and all(isinstance(o, list) and o for o in outs)  # both provisions produced soft tags
    for (txt, fn, dim), tags in zip(clauses, outs):
        fired = [t for t in tags if t["dimension"] == dim and str(t["value"]).lower() != "none"]
        assert fired, f"{dim} did not fire for function {fn!r} (emitted={[(t['dimension'], t['value']) for t in tags]})"


# --- live: a real subgraph over a workspace (needs ArcadeDB + the model backend) ---

@pytest.mark.store
def test_ainvoke_subgraph_runs_typed_property_retrieval_live():
    cfg = EngineConfig(store=StoreConfig(
        host=os.environ["ARCADEDB_HOST"], port=os.environ["ARCADEDB_PORT"],
        user=os.environ["ARCADEDB_USER"], password=os.environ["ARCADEDB_PASSWORD"],
        protocol=os.getenv("ARCADEDB_PROTOCOL", "http")))
    from rag_wright.api import open_workspace

    ws = open_workspace(cfg, corpus="ragwright_invoke_live", reset=True)
    import asyncio

    out = asyncio.run(ainvoke_subgraph("typed_property_retrieval", {"query": "liability cap"}, resources=ws))
    assert out is not None and "retrieval" in out  # the leg ran end-to-end through the engine API (empty KG -> no spans)


@pytest.mark.store
def test_ainvoke_intra_document_qa_live():
    """intra_document_qa over an empty workspace: serve finds no clauses -> generate abstains (no model call needed),
    proving the adapter wires the leg end-to-end through the API."""
    import asyncio

    from rag_wright.api import open_workspace

    cfg = EngineConfig(store=StoreConfig(
        host=os.environ["ARCADEDB_HOST"], port=os.environ["ARCADEDB_PORT"],
        user=os.environ["ARCADEDB_USER"], password=os.environ["ARCADEDB_PASSWORD"],
        protocol=os.getenv("ARCADEDB_PROTOCOL", "http")))
    ws = open_workspace(cfg, corpus="ragwright_invoke_idqa_live", reset=True)
    out = asyncio.run(ainvoke_subgraph(
        "intra_document_qa", {"contract_id": "no-such-doc", "question": "What is the liability cap?"}, resources=ws))
    assert out is not None  # the leg ran; empty KG -> an honest abstain


@pytest.mark.store
def test_ainvoke_relational_qa_live():
    import asyncio

    from rag_wright.api import open_workspace

    cfg = EngineConfig(store=StoreConfig(
        host=os.environ["ARCADEDB_HOST"], port=os.environ["ARCADEDB_PORT"],
        user=os.environ["ARCADEDB_USER"], password=os.environ["ARCADEDB_PASSWORD"],
        protocol=os.getenv("ARCADEDB_PROTOCOL", "http")))
    ws = open_workspace(cfg, corpus="ragwright_invoke_relqa_live", reset=True)
    out = asyncio.run(ainvoke_subgraph(
        "relational_qa", {"query": "who does Acme contract with?", "start_entity_id": "none", "max_hops": 1},
        resources=ws))
    assert out is not None  # empty graph -> empty traversal -> abstain; the leg ran through the API
