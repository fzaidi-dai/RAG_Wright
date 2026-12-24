"""PS-114: a program is handed a tool's result whole, as one JSON text, and gets the same values as before.

The interpreter library copies a result into the program value by value: 1,941 rows of 29 cells took 5 s, and 164 s in
five programs at once, none of it counted against the program's time limit.
"""

from __future__ import annotations

import asyncio
import dataclasses
import time
from datetime import date
from typing import Any

import pytest
from langchain_core.messages import ToolMessage
from langchain_core.tools import tool
from pydantic import BaseModel

from rag_wright.harness import AgentDoor, CodeActing, worker_spec
from tests.harness.fabric import FabricFindings, _a_context, _fabric, _resources, _settings
from tests.harness.test_harness_code_acting import _call
from tests.harness.test_harness_patterns import _metered

ROWS = [{"id": number, **{f"cell_{cell}": number * cell / 7 for cell in range(28)}} for number in range(1_941)]


async def _programs(value: Any, *programs: str, timeout_s: float = 10.0) -> list[str]:
    """What each program, run in turn by one worker whose `read` tool gives `value`, sent back to the model."""
    @tool
    def read() -> Any:
        """Read the records."""
        if isinstance(value, Exception):
            raise value
        return value

    def reader(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("reader", "Reads records.", "You work in code.", [read], FabricFindings, ledger=ledger,
                           definition=_fabric(), code=CodeActing(mode="codeact", timeout_s=timeout_s))

    door = AgentDoor(definition=dataclasses.replace(_fabric(), workers=(reader,), routing=None), settings=_settings(),
                     resources_for=lambda _context: _resources(), entry="worker", worker="reader")
    door.model = _metered((*(_call("eval", {"code": code}, f"e{n}") for n, code in enumerate(programs)),
                           _call("FabricFindings", {"status": "done", "swatches": []}, "r1")))
    run = await door.ask(_a_context(), "Read them.", run_id="run-1")
    return [str(message.content) for message in run.state["messages"]
            if message.type == "tool" and message.name == "eval"]


def _program(value: Any, code: str, **how: Any) -> str:
    return asyncio.run(_programs(value, code, **how))[0]


class Mill(BaseModel):
    name: str
    opened: date


@pytest.mark.parametrize(("value", "code", "gives"), [
    ({"a": [1, 2.5, "x", None, True]}, "JSON.stringify(await tools.read({}))", '{"a":[1,2.5,"x",null,true]}'),
    ([], "const r = await tools.read({}); Array.isArray(r) && r.length === 0", "true"),
    ("plain", "await tools.read({})", "plain"),
    (float("nan"), "Number.isNaN(await tools.read({}))", "true"),
    (ToolMessage(content="said", tool_call_id="t"), "await tools.read({})", "said"),
    ([ToolMessage(content="said", tool_call_id="t")], "await tools.read({})", "said"),
    ('{"a": 1}', "typeof (await tools.read({}))", "string"),
    ({"packed": "{}"}, "(await tools.read({})).packed", "{}"),
    ({"é\u2028'\"\\": "\u0000\n</"}, "const [[k, v]] = Object.entries(await tools.read({})); `${k.length} ${v.length}`", "5 4"),
    ({"x": [float("nan"), float("inf"), float("-inf")]},
     "const {x} = await tools.read({}); `${Number.isNaN(x[0])} ${x[1]} ${x[2]}`", "true Infinity -Infinity"),
    ([{"n": 2**60}, 2**53], "const r = await tools.read({}); `${typeof r[0].n} ${r[0].n} ${typeof r[1]}`",
     f"bigint {2**60} number"),
    ({"b": b"ab"}, "(await tools.read({})).b", "b'ab'"),
    ({"m": Mill(name="a", opened=date(2026, 1, 2)), 7: (1, 2)}, "JSON.stringify(await tools.read({}))",
     '{"7":[1,2],"m":{"name":"a","opened":"2026-01-02"}}'),
])
def test_A_PROGRAM_GETS_THE_SAME_VALUES(value: Any, code: str, gives: str) -> None:
    assert f"<result>{gives}</result>" in _program(value, code)


def test_A_TOOL_THAT_FAILS_CAN_STILL_BE_CAUGHT_IN_THE_PROGRAM() -> None:
    code = "try { await tools.read({}) } catch (error) { 'caught ' + (error instanceof Error) }"

    assert "<result>caught true</result>" in _program(ValueError("no"), code)


def test_ONE_PROGRAMS_DATA_IS_THERE_FOR_THE_NEXT() -> None:
    results = asyncio.run(_programs([{"n": 4}], "globalThis.kept = await tools.read({}); 1",
                                    "kept[0].n + (await tools.read({})).length"))

    assert "<result>5</result>" in results[1]


def test_A_PROGRAMS_ERROR_NAMES_ITS_OWN_LINE() -> None:
    assert "eval_script:1:1)" in _program([], "missing.name")


def test_FIVE_PROGRAMS_READING_MANY_ROWS_AT_ONCE_ARE_QUICK() -> None:
    async def five() -> list[list[str]]:
        return await asyncio.gather(*(_programs(ROWS, "(await tools.read({})).length") for _ in range(5)))

    began = time.monotonic()
    results = asyncio.run(five())
    assert all("<result>1941</result>" in result for (result,) in results)
    assert time.monotonic() - began < 5


def test_THE_TIME_LIMIT_COVERS_READING_THE_RESULT() -> None:
    """The library calls a limit reached after an `await` a deadlock; either way the program is stopped."""
    looped = "const rows = await tools.read({}); let n = 0; for (const row of rows) { for (const key in row) n++; } n"

    assert "<error" in _program(ROWS * 12, looped, timeout_s=0.15)
