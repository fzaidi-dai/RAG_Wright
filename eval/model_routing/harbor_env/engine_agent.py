"""Harbor's agent for the engine's worker. It runs in Harbor's environment, which cannot hold the engine (they need
different `fastmcp` versions), so the worker is a process of its own (`eval.model_routing.terminal`): it sends each command
as a line of JSON, and this class runs the command in the task's container and writes back what it printed.

The worker stays on this machine, so no key and no engine code ever enters a container.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
from pathlib import Path
from typing import override

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

REPO = Path(__file__).resolve().parents[3]


class EngineWorker(BaseAgent):
    """`--ak row='{...}' --ak ledger=<path>`: which model does the task, and the campaign that pays for it."""

    def __init__(self, *args: object, row: dict, ledger: str, run_limit_usd: float | None = None,
                 script: str | None = None, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self.asked = {"row": row, "ledger": ledger, "run_limit_usd": run_limit_usd, "script": script}

    @staticmethod
    @override
    def name() -> str:
        return "engine-worker"

    @override
    def version(self) -> str:
        return "1"

    @override
    async def setup(self, environment: BaseEnvironment) -> None:
        return

    @override
    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        inherited = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "PYTHONPATH", "UV_ENV_FILE")}
        with (self.logs_dir / "worker.log").open("wb") as log:
            worker = await asyncio.create_subprocess_exec(
                "uv", "run", "--no-sync", "python", "-m", "eval.model_routing.terminal", cwd=REPO, env=inherited,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=log, limit=2**24,
                start_new_session=True)
            try:
                await self._talk(worker, instruction, environment, context)
            finally:  # also when Harbor's own clock ends the task
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(worker.pid, signal.SIGKILL)  # the group: `uv` starts the worker as its child
                await worker.wait()

    async def _talk(self, worker: asyncio.subprocess.Process, instruction: str, environment: BaseEnvironment,
                    context: AgentContext) -> None:
        async def tell(what: dict) -> None:
            worker.stdin.write(json.dumps(what).encode() + b"\n")
            await worker.stdin.drain()

        async def carry_out(asked: dict) -> None:
            try:
                ran = await environment.exec(asked["command"], timeout_sec=asked["timeout_s"])
                told = {"stdout": ran.stdout or "", "stderr": ran.stderr or "", "code": ran.return_code}
            except Exception as error:  # noqa: BLE001 - a command that times out is the worker's to handle
                told = {"stdout": "", "stderr": f"{type(error).__name__}: {error}", "code": -1}
            await tell({"id": asked["id"], **told})

        await tell({**self.asked, "instruction": instruction, "trajectories": str(self.logs_dir / "trajectories")})
        running: set[asyncio.Task] = set()
        async for line in worker.stdout:
            said = json.loads(line)
            if "row" in said:
                (self.logs_dir / "row.json").write_text(json.dumps(said["row"], indent=1))
                context.n_input_tokens, context.n_output_tokens = said["row"]["input_tokens"], said["row"]["output_tokens"]
                context.n_cache_tokens, context.cost_usd = said["row"]["cached_tokens"], said["row"]["usd"]
                return
            task = asyncio.create_task(carry_out(said))
            running.add(task)
            task.add_done_callback(running.discard)
        raise RuntimeError(f"the worker's process ended early: see {self.logs_dir / 'worker.log'}")
