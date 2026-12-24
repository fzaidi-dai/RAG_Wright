"""What the harness changes in the QuickJS interpreter it runs a worker's programs in.

**A tool's result is handed to a program as one JSON text.** The interpreter library (`langchain_quickjs`) copies a result into the program one value at a time: 1,941 rows of 29
cells took 5 s, and 164 s in five programs at once. Nor did the program's time limit see it, because that clock stops
while a program waits for a tool. One text crosses at once, and the program parses it on its own clock.

`packing` is the tool's side and `unpacking` the program's. A program is written the same and gets the same values: what
JSON cannot say (`NaN`, the infinities, a whole number past 2^53) travels beside it and is put back.

**A program stopped by its time limit is told so** (`naming_its_limit`), where the library says it deadlocked.
"""

from __future__ import annotations

import json
import math
import time
from typing import Any

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool
from langgraph.types import Command
from pydantic import BaseModel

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
