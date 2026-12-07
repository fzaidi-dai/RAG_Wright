"""A worker may run Python in a named sandbox profile (AG-C2, ADR-0161), over a fake backend.

A profile says where code runs and with what (provider, image, CPU, memory, GPU, network, time, outputs); a worker names
only the profile. One sandbox per worker dispatch, shared by its programs, tagged with the run, closed when the
dispatch ends; what a program leaves in `/outputs` goes to the product's store; its seconds are the run's.
"""

from __future__ import annotations

import asyncio
import dataclasses
import uuid
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from rag_wright.harness import (CodeActing, HostCopy, SandboxProfile, WhatTheRunCalled, WhatTheRunSpent,
                                build_chat_agent,
                                register_output_store, register_sandbox_backend, register_sandbox_profile, start_run,
                                worker_spec)
from tests.harness.fabric import FabricFindings, FabricToolSurface, _a_context, _fabric, _resources, _settings
from tests.harness.precedents import recording
from tests.harness.sandboxes import FakeSandboxes, MemoryStore


def _call(name: str, args: dict, ident: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": ident, "type": "tool_call"}])


@pytest.fixture
def sandboxes() -> tuple[FakeSandboxes, MemoryStore]:
    backend, store = FakeSandboxes(gpu=False), MemoryStore()
    register_sandbox_backend("fake", backend)
    register_output_store("test-store", store)
    register_sandbox_profile(SandboxProfile(name="py", provider="fake", outputs=HostCopy(store="test-store",
                                                                                         prefix="runs")))
    return backend, store


def _run(*programs: str, profile: str = "py", mode: str = "codeact", calls: int = 50, seen: Any = None):
    def worker(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("composition_worker", "Lists mills and matches compositions, and runs Python.",
                           "You work in Python.", FabricToolSurface().build(context, resources), FabricFindings,
                           ledger=ledger, definition=_fabric(),
                           code=CodeActing(mode=mode, runtime="sandbox", sandbox=profile, calls_per_program=calls))

    definition = dataclasses.replace(_fabric(), workers=(worker,), routing=None)
    model, offered = recording(
        _call("task", {"description": "Compute it.", "subagent_type": "orchestrator"}, "c1"),
        _call("task", {"description": "Compute it.", "subagent_type": "composition_worker"}, "o1"),
        *[_call("run_python", {"code": code}, f"w{i}") for i, code in enumerate(programs)],
        _call("FabricFindings", {"status": "done", "swatches": []}, "wr"),
        AIMessage(content="done."), AIMessage(content="done."))
    spent = WhatTheRunSpent()
    agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=definition, model=model, spent=spent,
                             seen=seen)
    run = asyncio.run(start_run(agent, _a_context(), message="Compute it.", run_id=uuid.uuid4().hex))
    return run, offered, spent


def test_A_SANDBOXED_WORKER_RUNS_PYTHON_AND_ITS_PROGRAMS_SHARE_ONE_SANDBOX(sandboxes) -> None:
    backend, _store = sandboxes
    _ran, offered, _spent = _run("open('state.txt', 'w').write('kept')", "print(open('state.txt').read())")

    assert any("run_python" in names for names in offered), offered
    assert len(backend.started) == 1, "one sandbox for the dispatch, not one per program"
    (session,) = backend.started
    assert session.closed, "closed when the worker's dispatch ended"


def test_THE_SANDBOX_CARRIES_THE_RUNS_TAGS(sandboxes) -> None:
    backend, _store = sandboxes
    _run("print(1)")

    tags = backend.started[0].tags
    assert tags["worker"] == "composition_worker" and tags["run"] and tags["profile"] == "py", tags


def test_WHAT_A_PROGRAM_LEAVES_IN_OUTPUTS_GOES_TO_THE_STORE(sandboxes) -> None:
    _backend, store = sandboxes
    _run("open('/outputs/chart.txt'.lstrip('/'), 'w').write('a chart')")

    (key,) = store.kept
    assert key.startswith("runs/") and key.endswith("/chart.txt") and store.kept[key] == b"a chart", store.kept


def test_A_PROGRAMS_SECONDS_ARE_THE_RUNS(sandboxes) -> None:
    _ran, _offered, spent = _run("import time; time.sleep(0.2)")

    (run,) = spent.runs.values()
    assert run.tiers["composition_worker"].sandbox_seconds >= 0.2


def test_A_PROFILE_ASKING_FOR_WHAT_ITS_PROVIDER_CANNOT_GIVE_IS_REFUSED(sandboxes) -> None:
    with pytest.raises(ValueError, match="gpu"):
        register_sandbox_profile(SandboxProfile(name="py-gpu", provider="fake", gpu="L4"))


def test_AN_UNKNOWN_PROFILE_OR_PROVIDER_IS_REFUSED_WHEN_THE_WORKER_IS_BUILT(sandboxes) -> None:
    with pytest.raises(ValueError, match="no-such-profile"):
        _run("print(1)", profile="no-such-profile")
    with pytest.raises(ValueError, match="provider"):
        register_sandbox_profile(SandboxProfile(name="nowhere", provider="no-such-provider"))


def test_KEEP_ACROSS_PAUSE_SNAPSHOTS_WHEN_THE_DISPATCH_ENDS(sandboxes) -> None:
    backend, _store = sandboxes
    register_sandbox_profile(SandboxProfile(name="py-kept", provider="fake", keep_across_pause=True,
                                            outputs=HostCopy(store="test-store", prefix="runs")))
    _run("open('state.txt', 'w').write('kept')", profile="py-kept")

    assert backend.snapshots, "the sandbox was snapshotted before it closed"


def test_A_NETWORK_SETTING_IS_BLOCKED_OR_A_DOMAIN_LIST() -> None:
    assert SandboxProfile(name="a").network == "blocked"
    assert SandboxProfile(name="b", network=("pypi.org",)).network == ("pypi.org",)
    with pytest.raises(ValueError, match="network"):
        SandboxProfile(name="c", network="open")  # type: ignore[arg-type]


def test_EACH_DISPATCH_HAS_ITS_OWN_SANDBOX_AND_A_KEPT_ONE_STARTS_FROM_THE_SNAPSHOT(sandboxes) -> None:
    """Two dispatches of one worker in one run: two sandboxes, each closed; with `keep_across_pause` the second starts
    from what the first left, so a person's answer between them does not lose the work."""
    backend, _store = sandboxes
    register_sandbox_profile(SandboxProfile(name="py-kept2", provider="fake", keep_across_pause=True,
                                            outputs=HostCopy(store="test-store", prefix="runs")))

    def worker(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("composition_worker", "Runs Python.", "You work in Python.",
                           FabricToolSurface().build(context, resources), FabricFindings, ledger=ledger,
                           definition=_fabric(), code=CodeActing(mode="codeact", runtime="sandbox", sandbox="py-kept2"))

    definition = dataclasses.replace(_fabric(), workers=(worker,), routing=None)
    model, _offered = recording(
        _call("task", {"description": "Twice.", "subagent_type": "orchestrator"}, "c1"),
        _call("task", {"description": "First.", "subagent_type": "composition_worker"}, "o1"),
        _call("run_python", {"code": "open('state.txt', 'w').write('kept')"}, "w1"),
        _call("FabricFindings", {"status": "done", "swatches": []}, "w2"),
        _call("task", {"description": "Second.", "subagent_type": "composition_worker"}, "o2"),
        _call("run_python", {"code": "assert open('state.txt').read() == 'kept'"}, "w3"),
        _call("FabricFindings", {"status": "done", "swatches": []}, "w4"),
        AIMessage(content="done."), AIMessage(content="done."))
    agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=definition, model=model)
    asyncio.run(start_run(agent, _a_context(), message="Twice.", run_id=uuid.uuid4().hex))

    assert len(backend.started) == 2 and all(s.closed for s in backend.started), backend.started
    assert (backend.started[1].root / "state.txt").exists() is False, "closed sandboxes are removed"
    assert len(backend.snapshots) == 2 and backend.restored == [None, backend.snapshots[0]], backend.restored


@pytest.fixture
def results(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Every program's result, as the worker was given it."""
    from rag_wright.harness import sandbox

    kept: list[dict] = []
    real = sandbox.SandboxedPython.run

    async def keeping(self: Any, code: str, **where: Any) -> dict:
        kept.append(await real(self, code, **where))
        return kept[-1]

    monkeypatch.setattr(sandbox.SandboxedPython, "run", keeping)
    return kept


def _worker_calls(seen: WhatTheRunCalled) -> list[str]:
    return [call.tool for record in seen.tiers.get("composition_worker", {}).values() for call in record.calls
            if call.tool != "run_python"]


def test_SANDBOXED_PYTHON_CALLS_THE_WORKERS_TOOLS_AND_EACH_CALL_IS_THE_RUNS(sandboxes, results) -> None:
    """The Python tool bridge: the program imports the worker's tools; each call runs on the host, through the worker's
    tool middleware, so it is in the run's call record; only what the program prints enters the context."""
    seen = WhatTheRunCalled()
    _run("from tools import list_mills, match_compositions\n"
         "mills = list_mills()\n"
         "print('before'); matched = match_compositions(requirements='poplin')\n"
         "print(len(mills['mills']), sorted(matched))", seen=seen)

    (result,) = results
    assert result["exit_code"] == 0, result
    assert "rw-tool" not in result["stdout"] and result["stdout"].splitlines()[0] == "before", result
    assert _worker_calls(seen) == ["list_mills", "match_compositions"], _worker_calls(seen)


def test_A_TOOL_ERROR_OR_AN_UNKNOWN_TOOL_REACHES_THE_PROGRAM_AS_TOOLERROR(sandboxes, results) -> None:
    _run("import tools\n"
         "try:\n    tools.call('delete_everything')\nexcept tools.ToolError as e:\n    print('refused:', e)\n"
         "try:\n    tools.nothing_here\nexcept AttributeError:\n    print('no such name')")

    (result,) = results
    assert "refused: no tool 'delete_everything'" in result["stdout"] and "no such name" in result["stdout"], result


def test_A_PROGRAM_PAST_ITS_CALL_CAP_IS_REFUSED(sandboxes, results) -> None:
    seen = WhatTheRunCalled()
    _run("import tools\nn = 0\nfor i in range(5):\n    try:\n        tools.match_compositions(requirements=f'r{i}'); n += 1\n"
         "    except tools.ToolError:\n        pass\nprint(n)", calls=3, seen=seen)

    assert results[0]["stdout"].strip() == "3" and len(_worker_calls(seen)) == 3, results


def test_PTC_IN_A_SANDBOX_KEEPS_THE_TOOLS_AND_CODEACT_DOES_NOT(sandboxes) -> None:
    _ran, ptc, _spent = _run("print(1)", mode="ptc")
    _ran, codeact, _spent = _run("print(1)", mode="codeact")

    worker = next(names for names in ptc if "run_python" in names)
    assert {"list_mills", "match_compositions"} <= set(worker), worker
    worker = next(names for names in codeact if "run_python" in names)
    assert not {"list_mills", "match_compositions"} & set(worker), worker


def test_RUN_PYTHON_TELLS_THE_MODEL_ITS_TOOLS(sandboxes) -> None:
    from rag_wright.harness.code import with_its_code

    spec = worker_spec("composition_worker", "Runs Python.", "You work in Python.",
                       FabricToolSurface().build(_a_context(), _resources()), FabricFindings, definition=_fabric(),
                       code=CodeActing(mode="codeact", runtime="sandbox", sandbox="py"))
    (python,) = [t for t in with_its_code(spec, profile=None)["tools"] if t.name == "run_python"]
    assert "from tools import" in python.description and "match_compositions(requirements" in python.description


def test_A_DAYTONA_PROFILE_IS_A_PROVIDER_CHANGE_AND_ITS_LIMITS_ARE_CHECKED_AT_REGISTRATION(sandboxes) -> None:
    """Daytona (AG-C5) takes the same profile as Modal by `provider=` alone; it offers a GPU and snapshots, mounts no
    bucket. The adapter maps the profile without reaching Daytona."""
    from rag_wright.harness import BucketMount
    from rag_wright.sandboxes.daytona import _network, _resources

    register_sandbox_profile(SandboxProfile(name="day", provider="daytona", gpu="L40S", keep_across_pause=True,
                                            outputs=HostCopy(store="test-store")))
    with pytest.raises(ValueError, match="mount"):
        register_sandbox_profile(SandboxProfile(name="day-mount", provider="daytona",
                                                outputs=BucketMount(bucket="b", secret="s")))
    assert _network(SandboxProfile(name="a")) == {"network_block_all": True}
    assert _network(SandboxProfile(name="b", network=("pypi.org", "files.pythonhosted.org"))) == {
        "network_block_all": False, "domain_allow_list": "pypi.org,files.pythonhosted.org"}
    resources = _resources(SandboxProfile(name="c", cpu=1.5, memory_mb=1536, gpu="L40S"))
    assert (resources.cpu, resources.memory, resources.gpu, resources.gpu_type) == (2, 2, 1, "L40S")
