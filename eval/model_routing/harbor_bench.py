"""The two benchmarks Harbor runs: Terminal-Bench 2.0 on Modal, SpreadsheetBench 2 Verified in local Docker.

Each task is one `harbor run` in Harbor's own environment: it starts the task's container, lets our worker act in it
(`harbor_env/engine_agent.py`) and grades the result with the benchmark's own tests.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import time
import tomllib
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import atif

from rag_wright.harness import FileTrajectories, RunVerdict, record_verdict

from eval.model_routing.ledger import Ledger
from eval.model_routing.worker import BROKE, Row, Scope

HERE = Path(__file__).resolve().parent
#: Modal's sandbox prices in dollars an hour for a core and for a GiB, read on 2026-12-24.
CORE_HOUR, GIB_HOUR = 0.1419, 0.024
#: Whose charges they are in the ledger: not the run's own, which `run_limit_usd` holds to its model.
CONTAINERS = "containers"
#: Starting a container and fetching its image, on top of the task's own clocks.
STARTING_S = 600


@dataclass(frozen=True)
class Bench:
    name: str
    folder: Path
    #: Harbor's environment type; only `modal` is paid for.
    where: str
    #: Shortens the task's own time limit for the worker.
    clock: float = 1.0

    @property
    def tasks(self) -> dict[str, dict[str, Any]]:
        return _tasks(self.folder)

    def most_usd(self, task: str) -> float:
        """What its containers cost if every clock runs out."""
        said = self.tasks[task]
        return self.usd(task, STARTING_S + said["agent"]["timeout_sec"] * self.clock + said["verifier"]["timeout_sec"])

    def usd(self, task: str, seconds: float) -> float:
        if self.where != "modal":
            return 0.0
        box = self.tasks[task]["environment"]
        return seconds / 3600 * (box["cpus"] * CORE_HOUR + box["memory_mb"] / 1024 * GIB_HOUR)


@cache
def _tasks(folder: Path) -> dict[str, dict[str, Any]]:
    return {path.parent.name: tomllib.loads(path.read_text()) for path in sorted(folder.glob("*/task.toml"))}


TERMINAL = Bench("terminal", Path("data/model_routing/tb2").resolve(), "modal")
SHEETS = Bench("sheets", Path("data/model_routing/ssb2_code/tasks").resolve(), "docker", clock=1 / 6)


def source(task: str) -> str:
    """Terminal tasks are each their own; a spreadsheet's tasks share a project (`debugging-01-02` is of `debugging-01`)."""
    shared = re.fullmatch(r"((?:debugging|template|financial-model)-\d+)-\d+", task)
    return shared[1] if shared else task


async def run(row: Row, ledger: Ledger, bench: Bench, jobs: Path, *, run_limit_usd: float | None = None,
              agent: str | None = None, script: Path | None = None, solution: str | None = None) -> Row:
    """One task, graded. `agent` runs one of Harbor's own instead of ours (`oracle` hands in the known answer, `nop`
    does nothing; `solution` picks among a task's known answers); `script` has our worker send a file's commands."""
    charge = ledger.hold(CONTAINERS, f"{row.task} {row.run}", bench.most_usd(row.task))
    began = time.monotonic()
    ours = ["-a", "engine_agent:EngineWorker", "--ak", f"row={json.dumps(row.record())}", "--ak", f"ledger={ledger.path.resolve()}"]
    if run_limit_usd is not None:
        ours += ["--ak", f"run_limit_usd={run_limit_usd}"]
    if script is not None:
        ours += ["--ak", f"script={script.resolve()}"]
    if agent is not None:
        ours = ["-a", agent] + (["--ae", f"SOLUTION={solution}"] if solution else [])
    folder = jobs.resolve() / row.run
    shutil.rmtree(folder, ignore_errors=True)
    harbor = await asyncio.create_subprocess_exec(
        "uv", "run", "--no-sync", "harbor", "run", "-y", "-q", "-p", str(bench.folder / row.task), "-e", bench.where, *ours,
        "-n", "1", "--agent-timeout-multiplier", str(bench.clock), "--jobs-dir", str(jobs.resolve()), "--job-name", row.run,
        cwd=HERE / "harbor_env", env=_environment(), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    said, _ = await harbor.communicate()
    ledger.settle(charge, bench.usd(row.task, time.monotonic() - began))
    row = read(row, folder, said.decode(errors="replace")[-1500:])
    if not row.calls:  # its worker was stopped before it could say; what it spent is in the ledger
        row.calls, row.usd = ledger.calls(row.run), ledger.spent(row.run)
    return row


def _environment() -> dict[str, str]:
    """Harbor reports what it is used for unless told not to; a workspace's default image builder can be too old for its
    Modal client; and the worker's process must find its own environment."""
    kept = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    return kept | {"HARBOR_TELEMETRY": "0", "PYTHONPATH": ".", "MODAL_IMAGE_BUILDER_VERSION": "2025.06"}


def read(row: Row, folder: Path, said: str = "") -> Row:
    """What Harbor kept of the run. No verdict (a container that did not start, a grader that broke) leaves it ungraded."""
    trials = list(folder.glob("*/result.json"))
    if not trials:
        row.outcome, row.detail = f"{BROKE}Harbor did not run it", {"said": said}
        return row
    result = json.loads(trials[0].read_text())
    kept = trials[0].parent / "agent" / "row.json"
    if kept.exists():
        row = Row(**json.loads(kept.read_text()))
    trouble = result.get("exception_info") or {}
    timed_out = trouble.get("exception_type") == "AgentTimeoutError"
    if timed_out:
        row.outcome = "stopped: the task's time ran out"
    elif trouble:
        row.outcome = f"{BROKE}{trouble.get('exception_type')}: {trouble.get('exception_message')}"[:400]
    rewards = (result.get("verifier_result") or {}).get("rewards")
    if rewards and not row.broke:
        row.score = float(rewards["reward"])
        row.passed = row.score >= 1.0
    elif not row.broke:
        row.outcome = f"{BROKE}no verdict from the grader"
    row.detail |= {"rewards": rewards, "trial": str(trials[0].parent)}
    try:
        _finish_the_record(row, trials[0].parent / "agent")
    except Exception as error:  # noqa: BLE001 - its record must not cost a graded run, which is paid for
        row.detail["record"] = f"{type(error).__name__}: {error}"[:400]
    return row


def _finish_the_record(row: Row, agent: Path) -> None:
    """Put the grader's verdict on the run's ATIF record, and a copy of the record in ATIF v1.8 where Harbor's own tools
    look for one: Harbor 0.31.0 reads no later version."""
    store, scope = FileTrajectories(agent / "trajectories"), Scope(row.bench).scope
    path = store.folder(scope, row.run) / "events.atif-e.jsonl"
    if not path.exists():
        return  # the worker was stopped before it began
    if row.passed is not None:
        record_verdict(scope, row.run, RunVerdict(row.passed, "the benchmark's own tests", row.score), store=store)
    (run,) = atif.downgrade_to_v1(atif.consolidate(atif.load(path)))
    (agent / "trajectory.json").write_text(json.dumps(run.to_json_dict(), ensure_ascii=False))
