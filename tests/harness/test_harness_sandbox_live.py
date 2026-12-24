"""AG-C2 live: sandbox profiles on Modal, outputs to GCS (ADR-0161). They use the account of the Modal key in
`.env`, never the one `~/.modal.toml` names.

A worker's `run_python` is driven by a scripted model, so the only spend is Modal time: a minimal profile (network
blocked, outputs copied to the bucket), a profile built from a Dockerfile (plotting), a one-minute L4 GPU, and a
sandbox kept across a pause by its snapshot, and a Python `ptc` program calling the worker's tools through the bridge. Each prints `[sandbox] i/N` progress: an image's first build takes minutes.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from rag_wright.harness import (CodeActing, HostCopy, SandboxProfile, WhatTheRunCalled, WhatTheRunSpent,
                                build_chat_agent,
                                register_output_store, register_sandbox_profile, start_run, worker_spec)
from tests.harness.fabric import FabricFindings, FabricToolSurface, _a_context, _fabric, _resources, _settings
from tests.harness.modal_account import require_the_env_account
from tests.harness.precedents import recording

pytestmark = pytest.mark.sandbox

BUCKET = os.environ.get("RAG_TEST_SANDBOX_BUCKET", "dreamai-pocs-ragwright-ingest")
PREFIX = f"sandbox-tests/{time.strftime('%Y%m%d-%H%M%S')}"
IMAGES = Path(__file__).with_name("sandbox_images")


class GcsStore:
    """The product's output store, here a GCS bucket, written with the host's own credentials."""

    def __init__(self, bucket: str) -> None:
        from google.cloud import storage

        self.bucket = storage.Client().bucket(bucket)

    async def put(self, key: str, data: bytes) -> str:
        await asyncio.to_thread(self.bucket.blob(key).upload_from_string, data)
        return f"gs://{self.bucket.name}/{key}"

    def read(self, uri: str) -> bytes:
        return self.bucket.blob(uri.removeprefix(f"gs://{self.bucket.name}/")).download_as_bytes()


@pytest.fixture(scope="module")
def store() -> GcsStore:
    gcs = GcsStore(BUCKET)
    register_output_store("gcs-test", gcs)
    return gcs


@pytest.fixture(scope="module", autouse=True)
def nothing_left_running():
    """After the module: no sandbox of these tests is still running under the app (each is terminated when its
    dispatch ends). The app itself stays, empty: `App.lookup` makes a deployed app record sandboxes attach to."""
    require_the_env_account()
    yield
    import modal

    from rag_wright.sandboxes.modal import APP

    async def running() -> list[str]:
        app = await modal.App.lookup.aio(APP, create_if_missing=True)
        left = []
        async for sandbox in modal.Sandbox.list.aio(app_id=app.app_id):
            tags = await sandbox.get_tags.aio()
            if tags.get("profile", "").startswith("live-") and await sandbox.poll.aio() is None:
                left.append(f"{sandbox.object_id} ({tags.get('profile')})")
        return left

    left = asyncio.run(running())
    assert not left, f"sandboxes still running after the tests: {left}"
    _say("cleanup: no sandbox left running")


def _say(step: str) -> None:
    print(f"[sandbox] {step}", flush=True)


def _call(name: str, args: dict, ident: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": ident, "type": "tool_call"}])


def _run(profile: str, dispatches: list[list[str]], *, mode: str = "codeact",
         seen: Any = None) -> tuple[list[dict], WhatTheRunSpent]:
    """One run whose orchestrator dispatches the worker once per entry of `dispatches`, each running its programs.
    Returns every program's result, read off the worker's tool replies, and the run's tally."""
    results: list[dict] = []

    def worker(context: Any, resources: Any, ledger: Any = None) -> dict:
        spec = worker_spec("composition_worker", "Runs Python.", "You work in Python.",
                           FabricToolSurface().build(context, resources), FabricFindings, ledger=ledger,
                           definition=_fabric(), code=CodeActing(mode=mode, runtime="sandbox", sandbox=profile))
        return spec

    script: list[AIMessage] = [_call("task", {"description": "Run.", "subagent_type": "orchestrator"}, "c1")]
    for d, programs in enumerate(dispatches):
        script.append(_call("task", {"description": f"Run {d}.", "subagent_type": "composition_worker"}, f"o{d}"))
        script += [_call("run_python", {"code": code}, f"w{d}-{i}") for i, code in enumerate(programs)]
        script.append(_call("FabricFindings", {"status": "done", "swatches": []}, f"r{d}"))
    script += [AIMessage(content="done."), AIMessage(content="done.")]
    model, _offered = recording(*script)

    from rag_wright.harness import sandbox as code_module

    real = code_module.SandboxedPython.run

    async def kept(self: Any, code: str, **where: Any) -> dict:
        result = await real(self, code, **where)
        results.append(result)
        _say(f"program {len(results)}: exit {result['exit_code']}, outputs {result['outputs']}"
             + (f", stderr {result['stderr'][-300:]!r}" if result["exit_code"] else ""))
        return result

    code_module.SandboxedPython.run = kept
    try:
        spent = WhatTheRunSpent()
        definition = dataclasses.replace(_fabric(), workers=(worker,), routing=None)
        agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=definition, model=model,
                                 spent=spent, seen=seen)
        asyncio.run(start_run(agent, _a_context(), message="Run.", run_id=uuid.uuid4().hex))
    finally:
        code_module.SandboxedPython.run = real
    return results, spent


def _seconds(spent: WhatTheRunSpent) -> float:
    (run,) = spent.runs.values()
    return run.tiers["composition_worker"].sandbox_seconds


def test_A_MINIMAL_PROFILE_RUNS_PYTHON_WITH_NO_NETWORK_AND_ITS_OUTPUTS_LAND_IN_THE_BUCKET(store: GcsStore) -> None:
    register_sandbox_profile(SandboxProfile(name="live-py", outputs=HostCopy(store="gcs-test", prefix=PREFIX)))
    _say("1/5 minimal profile: starting")
    results, spent = _run("live-py", [[
        "import json; json.dump({'sum': sum(range(10))}, open('/outputs/result.json', 'w'))",
        "import urllib.request\ntry:\n    urllib.request.urlopen('https://example.com', timeout=10)\n    print('REACHED')\n"
        "except Exception as e:\n    print('BLOCKED', type(e).__name__)",
    ]])

    (uri,) = results[0]["outputs"]
    assert json.loads(store.read(uri)) == {"sum": 45}, uri
    assert "BLOCKED" in results[1]["stdout"] and "REACHED" not in results[1]["stdout"], results[1]
    assert _seconds(spent) > 0
    _say(f"1/5 done: {uri}; network blocked; {_seconds(spent):.1f}s in the sandbox")


def test_A_PROFILE_BUILT_FROM_A_DOCKERFILE_HAS_ITS_LIBRARIES(store: GcsStore) -> None:
    register_sandbox_profile(SandboxProfile(name="live-plots", dockerfile=str(IMAGES / "plots.Dockerfile"),
                                            outputs=HostCopy(store="gcs-test", prefix=PREFIX)))
    _say("2/5 Dockerfile profile (matplotlib): starting; the first build takes a few minutes")
    results, _spent = _run("live-plots", [[
        "import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt\n"
        "plt.plot([1, 3, 2]); plt.savefig('/outputs/plot.png'); print(matplotlib.__version__)",
    ]])

    (uri,) = results[0]["outputs"]
    assert results[0]["exit_code"] == 0 and results[0]["stdout"].startswith("3.10"), results[0]
    assert store.read(uri)[:8] == b"\x89PNG\r\n\x1a\n", uri
    _say(f"2/5 done: matplotlib {results[0]['stdout'].strip()}, {uri}")


def test_A_GPU_PROFILE_SEES_ITS_GPU(store: GcsStore) -> None:
    register_sandbox_profile(SandboxProfile(name="live-gpu", gpu="L4", timeout_s=180,
                                            outputs=HostCopy(store="gcs-test", prefix=PREFIX)))
    _say("3/5 L4 GPU profile: starting")
    results, spent = _run("live-gpu", [[
        "import subprocess, time\n"
        "print(subprocess.run(['nvidia-smi', '--query-gpu=name,memory.total', '--format=csv,noheader'],"
        " capture_output=True, text=True).stdout)\n"
        "time.sleep(45)",
    ]])

    assert "L4" in results[0]["stdout"], results[0]
    _say(f"3/5 done: {results[0]['stdout'].strip()}; {_seconds(spent):.1f}s in the sandbox")


def test_A_KEPT_SANDBOX_STARTS_ITS_NEXT_DISPATCH_FROM_ITS_SNAPSHOT(store: GcsStore) -> None:
    register_sandbox_profile(SandboxProfile(name="live-kept", keep_across_pause=True,
                                            outputs=HostCopy(store="gcs-test", prefix=PREFIX)))
    _say("4/5 keep across a pause: starting (two dispatches, a snapshot between)")
    results, _spent = _run("live-kept", [
        ["open('/work/state.txt', 'w').write('kept across the pause')"],
        ["print(open('/work/state.txt').read())"],
    ])

    assert results[1]["stdout"].strip() == "kept across the pause", results[1]
    _say("4/5 done: the second dispatch read what the first left")


def test_SANDBOXED_PYTHON_CALLS_THE_WORKERS_TOOLS_WITH_NO_NETWORK_AND_NO_SECRET(store: GcsStore) -> None:
    """AG-C3: the Python tool bridge on Modal. The program calls two of the worker's tools, each run on the host and
    recorded as the run's; none of the host's settings (`.env`) is in its environment."""
    register_sandbox_profile(SandboxProfile(name="live-bridge", outputs=HostCopy(store="gcs-test", prefix=PREFIX)))
    _say("5/5 Python tool bridge (ptc): starting")
    seen = WhatTheRunCalled()
    results, _spent = _run("live-bridge", [[
        "import os, json\nfrom tools import list_mills, match_compositions\n"
        "mills = list_mills()\nmatched = match_compositions(requirements='poplin')\n"
        "json.dump({'mills': len(mills['mills']), 'matched': sorted(matched)}, open('/outputs/bridge.json', 'w'))\n"
        "print('MILLS', len(mills['mills']))\n"
        "print('ENV', json.dumps(sorted(os.environ)))",
    ]], mode="ptc", seen=seen)

    (result,) = results
    calls = [c.tool for record in seen.tiers["composition_worker"].values() for c in record.calls
             if c.tool != "run_python"]
    assert result["exit_code"] == 0 and "MILLS" in result["stdout"], result
    assert calls == ["list_mills", "match_compositions"], calls
    inside = set(json.loads(result["stdout"].split("ENV ", 1)[1]))
    ours = {line.split("=", 1)[0].removeprefix("export ").strip() for line in Path(".env").read_text().splitlines()
            if "=" in line and not line.lstrip().startswith("#")}
    assert not inside & ours, f"the sandbox holds the host's settings: {sorted(inside & ours)}"
    (uri,) = result["outputs"]
    assert json.loads(store.read(uri))["mills"] >= 1, uri
    _say(f"5/5 done: {result['stdout'].splitlines()[0]}; none of .env's {len(ours)} names inside; calls {calls}; {uri}")
