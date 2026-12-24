"""The engine's half of a Harbor task: a worker with one tool, `terminal`, whose commands are run by the process that
started this one (`harbor_env/engine_agent.py`). They talk in lines of JSON over stdin and stdout.

    in   {"instruction", "row", "ledger", "run_limit_usd", "trajectories"}, then {"id", "stdout", "stderr", "code"} for each command
    out  {"id", "command", "timeout_s"} for each command, and {"row"} last

What was run and what came back is also printed, which `engine_agent.py` keeps in the task's `worker.log`. The run's ATIF
record goes to the folder `trajectories`, as it happens, so a worker that is stopped leaves what it did.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from rag_wright.harness import FileTrajectories, register_trajectory_store

from eval.model_routing.ledger import Ledger
from eval.model_routing.worker import Row, Worker

#: What a command may return to the model; the middle of a longer output is cut.
SHOWN = 12_000
LONGEST_S = 600
PROMPT = ("You complete a task in a Linux container, using the `terminal` tool. Look before you act, work in small steps, "
          "and check your result the way the task describes before you report. Nobody can answer questions, so decide "
          "sensibly and finish. When the task names tools such as `view_xlsx` or `submit`, you do not have them: use the "
          "terminal (python3 with openpyxl for workbooks) instead, and report when the work is done.")
NOTE = ("Your own filesystem (`ls`, `read_file`, `write_file`, ...) is for notes and is not the container. Every file of the "
        "task is reached through `terminal`.")


def cut(text: str) -> str:
    half = SHOWN // 2
    return text if len(text) <= SHOWN else f"{text[:half]}\n... {len(text) - SHOWN} characters cut ...\n{text[-half:]}"


class Container:
    """The task's container, reached through the parent process."""

    def __init__(self, read: Any, write: Any) -> None:
        self.read, self.write = read, write
        self._ids, self._waiting = itertools.count(1), {}

    async def listen(self) -> None:
        while line := await self.read():
            told = json.loads(line)
            self._waiting.pop(told["id"]).set_result(told)
        for left in self._waiting.values():  # the parent is gone
            left.cancel()

    async def run(self, command: str, timeout_s: int) -> str:
        ident = next(self._ids)
        self._waiting[ident] = asyncio.get_running_loop().create_future()
        self.write({"id": ident, "command": command, "timeout_s": timeout_s})
        told = await self._waiting[ident]
        shown = cut("\n".join(filter(None, [told["stdout"].rstrip(), told["stderr"].rstrip(), f"[exit code {told['code']}]"])))
        print(f"$ {command}\n{shown}", file=sys.stderr, flush=True)
        return shown


async def do(asked: dict[str, Any], container: Container, *, model: Any = None) -> Row:
    row = Row(**asked["row"])

    @tool
    async def terminal(command: str, timeout_s: int = 120) -> str:
        """Run a bash command in the task's container and return what it printed and its exit code. Each call is a new
        shell: `cd` and variables do not carry over, files do. `timeout_s` is at most 600; start anything longer in the
        background."""
        return await container.run(command, max(1, min(timeout_s, LONGEST_S)))

    worker = Worker(row, Ledger(Path(asked["ledger"])), prompt=PROMPT, tools=[terminal], note=NOTE, calls=60,
                    run_limit_usd=asked.get("run_limit_usd"), model=model)
    report = await worker.ask(asked["instruction"])
    row.detail = {"report": report.answer if report else ""}
    return row


def scripted_model(*messages: Any) -> Any:
    """A model that says these, for a run without a paid call. It tells callbacks its output limit, as a real one does."""
    from tests.harness.fabric import scripted

    base = scripted(*messages)

    class Limited(type(base)):
        max_tokens: int = 1

        @property
        def _identifying_params(self) -> dict:
            return {"max_tokens": self.max_tokens}

    return Limited(messages=base.messages, disable_streaming=True)


def _from_file(path: str) -> Any:
    """A model that sends the commands of a file, one a line, and then reports."""
    calls = [("terminal", {"command": line}) for line in Path(path).read_text().splitlines()]
    calls.append(("Report", {"status": "done", "answer": "scripted"}))
    return scripted_model(*(AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"c{n}"}])
                            for n, (name, args) in enumerate(calls)))


async def main() -> None:
    load_dotenv()
    out, sys.stdout = sys.stdout, sys.stderr  # nothing else may print on the line to the parent

    def write(what: dict[str, Any]) -> None:
        out.write(json.dumps(what) + "\n")
        out.flush()

    lines = asyncio.StreamReader(limit=2**24)  # not a thread reading stdin: one left waiting would keep the process alive
    await asyncio.get_running_loop().connect_read_pipe(lambda: asyncio.StreamReaderProtocol(lines), sys.stdin)
    asked = json.loads(await lines.readline())
    register_trajectory_store(FileTrajectories(asked["trajectories"]))
    container = Container(lines.readline, write)
    listening = asyncio.create_task(container.listen())
    row = await do(asked, container, model=_from_file(asked["script"]) if asked.get("script") else None)
    write({"row": row.record()})
    listening.cancel()


if __name__ == "__main__":
    asyncio.run(main())
