"""What the harness changes in the QuickJS interpreter it runs a worker's programs in.

**A tool's result is handed to a program as one JSON text.** The interpreter library (`langchain_quickjs`) copies a
result into the program one value at a time: 1,941 rows of 29 cells took 5 s, and 164 s in five programs at once. Nor did
the program's time limit see it, because that clock stops while a program waits for a tool. One text crosses at once, and
the program parses it on its own clock.

`packing` is the tool's side and `unpacking` the program's. A program is written the same and gets the same values: what
JSON cannot say (`NaN`, the infinities, a whole number past 2^53) travels beside it and is put back.

**A program stopped by its time limit is told so** (`naming_its_limit`), where the library says it deadlocked.

**Each dispatch of a worker has its own interpreter, closed however its run ends** (`QuickJS`). The library keeps one for
the run, which two dispatches at once broke, and closes it only when a worker ends normally.
"""

from __future__ import annotations

import asyncio
import json
import math
import time
from functools import partial
from typing import Any

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool
from langchain_quickjs import CodeInterpreterMiddleware
from langchain_quickjs._repl import _Registry
from langgraph.config import get_config
from langgraph.types import Command
from pydantic import BaseModel

from rag_wright.harness.opened import dispatch_of, opened

#: The one key of a packed result. Every table and list is packed, so a tool's own value is never mistaken for one.
_PACKED = "packed_json"
#: The largest whole number a JavaScript number holds exactly; past it the program gets a `BigInt`.
_EXACT = 2**53

#: Run before each program: each tool not yet wrapped is wrapped to parse what it is given.
_UNPACK = """
for (const [name, call] of Object.entries(tools)) {
  if (call.unpacks) continue;
  tools[name] = Object.assign(async (...given) => {
    const got = await call(...given);
    if (typeof got?.PACKED !== 'string') return got;
    const {value, beside} = JSON.parse(got.PACKED);
    for (const [path, text, whole] of beside) {
      const last = path.pop();
      path.reduce((at, step) => at[step], value)[last] = whole ? BigInt(text) : Number(text);
    }
    return value;
  }, {unpacks: true});
}
""".replace("PACKED", _PACKED)


class QuickJS(CodeInterpreterMiddleware):
    """The interpreter a worker's programs run in, reaching `tools` (bridged ones) under `acting`'s limits."""

    def __init__(self, tools: list[BaseTool], acting: Any) -> None:
        super().__init__(ptc=[packing(tool) for tool in tools] or None, subagents=False, timeout=acting.timeout_s,
                         memory_limit=acting.memory_mb * 1024 * 1024, max_ptc_calls=acting.calls_per_program)
        self._registry = _OnePerDispatch(**{name: value for name, value in vars(self._registry).items()
                                            if not name.startswith("_")})
        self.tools = [naming_its_limit(unpacking(program), acting.timeout_s) for program in self.tools]

    def _repl_for_eval(self, thread_id: str) -> Any:
        """The library gives an interpreter its tools before a model call, and a resumed run comes straight here."""
        interpreter = super()._repl_for_eval(thread_id)
        if self._ptc:
            interpreter.install_tools(self._ptc)
        return interpreter


class _OnePerDispatch(_Registry):
    """The library's interpreters, kept by dispatch where it keeps them by run."""

    def get(self, thread_id: str) -> Any:
        return super().get(_key(thread_id))

    def get_if_exists(self, thread_id: str) -> Any:
        return super().get_if_exists(_key(thread_id))

    def evict(self, thread_id: str) -> None:
        super().evict(_key(thread_id))

    async def aevict(self, thread_id: str) -> None:
        await super().aevict(_key(thread_id))

    def _build_slot_locked(self, thread_id: str) -> Any:
        run, _ = _here(thread_id)
        # In a thread: closing one waits for the program in it, up to that program's time limit.
        opened(run, partial(asyncio.to_thread, super().evict, thread_id))
        return super()._build_slot_locked(thread_id)


def _key(thread_id: str) -> str:
    return "|".join(_here(thread_id))


def _here(thread_id: str) -> tuple[str, str]:
    """The run and the dispatch this is called in; the library's own key outside a run."""
    try:
        return dispatch_of(get_config())
    except RuntimeError:
        return thread_id, ""


def _calling(tool: BaseTool, call: Any) -> BaseTool:
    """`tool`, calling `call` in place of its own coroutine; its annotations say what LangChain injects."""
    call.__annotations__ = dict(tool.coroutine.__annotations__)  # type: ignore[attr-defined]
    return tool.model_copy(update={"coroutine": call})


def packing(tool: BaseTool) -> BaseTool:
    """`tool`, a bridged one, giving a table or a list as one JSON text."""
    run = tool.coroutine  # type: ignore[attr-defined]

    async def packed(**given: Any) -> Any:
        return _pack(await run(**given))

    return _calling(tool, packed)


def unpacking(program: BaseTool) -> BaseTool:
    """The interpreter's `eval`, whose programs get what `packing` packed as values."""
    run = program.coroutine  # type: ignore[attr-defined]

    async def unpacked(runtime: Any, code: str) -> Any:
        await run(runtime=runtime, code=_UNPACK)  # on its own, so the program's errors keep their line numbers
        return await run(runtime=runtime, code=code)

    return _calling(program, unpacked)


def naming_its_limit(program: BaseTool, timeout_s: float) -> BaseTool:
    """The interpreter's `eval`, which tells the model when its program ran out of time.

    The library calls a program stopped by its limit after an `await` a deadlock, and says to look for a missing
    resolver. A real deadlock before the limit has passed keeps the library's words. One after it, behind a slow tool,
    cannot be told from the limit, so the message names both.
    """
    run = program.coroutine  # type: ignore[attr-defined]

    async def timed(runtime: Any, code: str) -> Any:
        began = time.monotonic()
        message = await run(runtime=runtime, code=code)
        # The error comes last and its text is escaped, so the last of these is its own, whatever the program printed.
        printed, _, error = message.content.rpartition('<error type="')
        deadlocked = error.startswith('Deadlock">') and error.endswith("</error>")
        if not deadlocked or time.monotonic() - began < timeout_s:
            return message
        return message.model_copy(update={"content": (
            f'{printed}<error type="Timeout">The program was stopped: it ran past its limit of {timeout_s:g} s, not '
            "counting its waits for tools. Do less in one program. (If it cannot have run that long, it awaits a "
            "promise that nothing resolves.)</error>")})

    return _calling(program, timed)


def _pack(result: Any) -> Any:
    """`result` as one JSON text, or as it is when it is one value or a message the library unwraps itself."""
    if isinstance(result, ToolMessage) or not isinstance(result, (dict, list, tuple, BaseModel)):
        return result
    if isinstance(result, list) and any(isinstance(item, (ToolMessage, Command)) for item in result):
        return result
    beside: list[tuple[tuple, str, bool]] = []
    value = _plain(result, (), beside)
    return {_PACKED: json.dumps({"value": value, "beside": beside})}


def _plain(value: Any, path: tuple, beside: list[tuple[tuple, str, bool]]) -> Any:
    """`value` as JSON can say it, by the library's own rules: a model is its fields, and what is no JavaScript value is
    its text. What JSON cannot say goes in `beside`, with its path."""
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _plain(item, (*path, str(key)), beside) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item, (*path, place), beside) for place, item in enumerate(value)]
    if isinstance(value, BaseModel):
        return _plain(value.model_dump(), path, beside)
    if isinstance(value, float):
        if math.isfinite(value):
            return value
        beside.append((path, "NaN" if math.isnan(value) else "Infinity" if value > 0 else "-Infinity", False))
        return None
    if isinstance(value, int):
        if -_EXACT <= value <= _EXACT:
            return value
        beside.append((path, str(int(value)), True))
        return None
    return str(value)
