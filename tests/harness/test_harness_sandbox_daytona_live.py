"""AG-C5 live: the same sandbox profiles on a second provider, Daytona (ADR-0161).

Switching provider is a profile change: these are the Modal live tests' profiles with `provider="daytona"`, driven by
the same scripted model, so the only spend is Daytona time. Outputs go to the same GCS bucket; the GPU is an L40S, one
of Daytona's types. Prints `[sandbox] i/N` progress; an image's first build takes
minutes.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from rag_wright.harness import HostCopy, SandboxProfile, WhatTheRunCalled, register_sandbox_profile
from tests.harness.test_harness_sandbox_live import IMAGES, PREFIX, GcsStore, _run, _say, _seconds
from tests.harness.test_harness_sandbox_live import store as store  # noqa: F401  (the module's fixture)

pytestmark = pytest.mark.sandbox

N = 5


@pytest.fixture(scope="module", autouse=True)
def nothing_left_running():
    """After the module: no sandbox of these tests is still running on Daytona (each is deleted when its dispatch
    ends, and is ephemeral besides)."""
    yield

    async def running() -> list[str]:
        from daytona import AsyncDaytona
        from daytona.v0 import DaytonaNotFoundError

        async with AsyncDaytona() as client:
            listed = [sandbox async for sandbox in client.v0.list()
                      if (sandbox.labels or {}).get("profile", "").startswith("day-")]
            left = []
            # `list()` lags a delete (a just-deleted sandbox can still be listed as started); `get` is current
            for sandbox in listed:
                try:
                    state = str((await client.v0.get(sandbox.id)).state).lower()
                except DaytonaNotFoundError:
                    continue
                if state.endswith(("started", "starting")):
                    left.append(f"{sandbox.id} ({sandbox.labels.get('profile')}, {state})")
            return left

    left = asyncio.run(running())
    assert not left, f"sandboxes still running after the tests: {left}"
    _say("cleanup: no sandbox left running")


def _profile(name: str, **settings) -> SandboxProfile:
    return SandboxProfile(name=name, provider="daytona", outputs=HostCopy(store="gcs-test", prefix=f"{PREFIX}-daytona"),
                          **settings)


def test_DAYTONA_A_MINIMAL_PROFILE_RUNS_PYTHON_WITH_NO_NETWORK_AND_ITS_OUTPUTS_LAND_IN_THE_BUCKET(
        store: GcsStore) -> None:
    register_sandbox_profile(_profile("day-py"))
    _say(f"1/{N} Daytona minimal profile: starting")
    results, spent = _run("day-py", [[
        "import json; json.dump({'sum': sum(range(10))}, open('/outputs/result.json', 'w'))",
        "import urllib.request\ntry:\n    urllib.request.urlopen('https://example.com', timeout=10)\n    print('REACHED')\n"
        "except Exception as e:\n    print('BLOCKED', type(e).__name__)",
    ]])

    (uri,) = results[0]["outputs"]
    assert json.loads(store.read(uri)) == {"sum": 45}, uri
    assert "BLOCKED" in results[1]["stdout"] and "REACHED" not in results[1]["stdout"], results[1]
    _say(f"1/{N} done: {uri}; network blocked; {_seconds(spent):.1f}s in the sandbox")


def test_DAYTONA_A_PROFILE_BUILT_FROM_A_DOCKERFILE_HAS_ITS_LIBRARIES(store: GcsStore) -> None:
    register_sandbox_profile(_profile("day-plots", dockerfile=str(IMAGES / "plots.Dockerfile")))
    _say(f"2/{N} Daytona Dockerfile profile (matplotlib): starting; the first build takes a few minutes")
    results, _spent = _run("day-plots", [[
        "import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt\n"
        "plt.plot([1, 3, 2]); plt.savefig('/outputs/plot.png'); print(matplotlib.__version__)",
    ]])

    (uri,) = results[0]["outputs"]
    assert results[0]["exit_code"] == 0 and results[0]["stdout"].startswith("3.10"), results[0]
    assert store.read(uri)[:8] == b"\x89PNG\r\n\x1a\n", uri
    _say(f"2/{N} done: matplotlib {results[0]['stdout'].strip()}, {uri}")


def test_DAYTONA_A_GPU_PROFILE_SEES_ITS_GPU(store: GcsStore) -> None:
    register_sandbox_profile(_profile("day-gpu", gpu="L40S", timeout_s=300))
    _say(f"3/{N} Daytona L40S GPU profile: starting")
    try:
        results, spent = _gpu_run()
    except Exception as error:  # the account, not the code: Daytona sells GPU time separately from its free credits
        if "GPU credits" not in str(error):
            raise
        pytest.skip(f"Daytona refused the GPU: {str(error).split('Failed to create sandbox: ')[-1][:120]}")

    assert "L40S" in results[0]["stdout"], results[0]
    _say(f"3/{N} done: {results[0]['stdout'].strip()}; {_seconds(spent):.1f}s in the sandbox")


def _gpu_run():
    return _run("day-gpu", [[
        "import subprocess, time\n"
        "print(subprocess.run(['nvidia-smi', '--query-gpu=name,memory.total', '--format=csv,noheader'],"
        " capture_output=True, text=True).stdout)\n"
        "time.sleep(45)",
    ]])


def test_DAYTONA_A_KEPT_SANDBOX_STARTS_ITS_NEXT_DISPATCH_FROM_ITS_SNAPSHOT(store: GcsStore) -> None:
    register_sandbox_profile(_profile("day-kept", keep_across_pause=True))
    _say(f"4/{N} Daytona keep across a pause: starting (two dispatches, a snapshot between)")
    results, _spent = _run("day-kept", [
        ["open('/work/state.txt', 'w').write('kept across the pause')"],
        ["print(open('/work/state.txt').read())"],
    ])

    assert results[1]["stdout"].strip() == "kept across the pause", results[1]
    _say(f"4/{N} done: the second dispatch read what the first left")


def test_DAYTONA_SANDBOXED_PYTHON_CALLS_THE_WORKERS_TOOLS_WITH_NO_HOST_SETTINGS_INSIDE(store: GcsStore) -> None:
    register_sandbox_profile(_profile("day-bridge"))
    _say(f"5/{N} Daytona Python tool bridge (ptc): starting")
    seen = WhatTheRunCalled()
    results, _spent = _run("day-bridge", [[
        "import os, json\nfrom tools import list_mills, match_compositions\n"
        "mills = list_mills()\nmatched = match_compositions(requirements='poplin')\n"
        "print('MILLS', len(mills['mills']))\nprint('ENV', json.dumps(sorted(os.environ)))",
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
    _say(f"5/{N} done: calls {calls}; none of .env's {len(ours)} names inside")
