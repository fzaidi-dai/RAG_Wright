"""A run paused in one process is answered in another, over PostgreSQL (PS-117).

Opt-in (`-m postgres`): the local server `test_harness_trajectory_postgres` describes. The first process asks and exits;
the second builds the door from nothing but the database. Each test has a database of its own, dropped after it.

LangGraph has two stores for PostgreSQL. The harness reads one from a thread, so both are tried.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import uuid
from collections.abc import Iterator
from contextlib import nullcontext
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from rag_wright.harness import SandboxProfile, register_sandbox_backend, register_sandbox_profile
from tests.harness.fabric import _a_context
from tests.harness.sandboxes import FakeSandboxes
from tests.harness.test_harness_across_a_pause import ASK, KEEPS, READ, WRITE, ReadsWhatItWasShown
from tests.harness.test_harness_patterns import _metered
from tests.harness.test_harness_run_closes import QUICKJS, REPORT, _call, _door, _programs, _results

pytestmark = pytest.mark.postgres

URL = os.environ.get("RAG_TEST_POSTGRES_URL", "postgresql://postgres@127.0.0.1:5544/postgres")


def _task(ident: str) -> AIMessage:
    return _call("task", {"description": ident, "subagent_type": "reader"}, ident)


#: By case: how the worker acts, the tier the run opens with, and what the model says before and after the pause.
CASES: dict[str, tuple[Any, str, list, list]] = {
    "files": (KEEPS, "orchestrator",
              [_task("first"), *_programs("run_python", WRITE), REPORT, _call("ask_the_user", {"question": "which?"}, "q")],
              [_task("second"), *_programs("run_python", READ), REPORT, AIMessage(content="done.")]),
    "python": (KEEPS, "worker", _programs("run_python", WRITE, ASK), [_call("run_python", {"code": READ}, "read"), REPORT]),
    "quickjs": (QUICKJS, "worker", _programs("eval", "'answered ' + await tools.ask({})"), [REPORT]),
    "held": (QUICKJS, "orchestrator", [], []),
}


async def _segment(case: str, step: str, store: str, url: str) -> None:
    """One process's part of the run, told as one line of JSON."""
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from langgraph.store.postgres import PostgresStore
    from langgraph.store.postgres.aio import AsyncPostgresStore

    sandboxes = FakeSandboxes(gpu=False)
    register_sandbox_backend("fake", sandboxes)
    register_sandbox_profile(SandboxProfile(name="keeps", provider="fake", keep_across_pause=True))
    code, entry, before, after = CASES[case]
    model = (ReadsWhatItWasShown(disable_streaming=True) if case == "held"
             else _metered(tuple(before if step == "ask" else after)))
    door = _door(model, code, entry=entry)
    opened = PostgresStore.from_conn_string(url) if store == "sync" else None
    with opened or nullcontext() as sync_store:
        async with (AsyncPostgresSaver.from_conn_string(url) as saver, AsyncPostgresStore.from_conn_string(url) as async_store):
            door.checkpointer, door.store = saver, sync_store or async_store
            if step == "ask":
                await saver.setup()
                await async_store.setup()
                run = await door.ask(_a_context(), "Go.", run_id="r")
            else:
                run = await door.answer(_a_context(), "r", "red")
    print(json.dumps({"outcome": str(run.outcome), "results": _results(run), "restored": sandboxes.restored,
                      "snapshots": sandboxes.snapshots, "closed": [s.closed for s in sandboxes.started],
                      "read": getattr(model, "read", [])}))


@pytest.fixture
def database() -> Iterator[str]:
    import psycopg
    from psycopg.conninfo import make_conninfo

    name = f"rw_test_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name}")
        try:
            yield make_conninfo(URL, dbname=name)
        finally:
            admin.execute(f"DROP DATABASE {name} WITH (FORCE)")


def _in_a_process(*args: str) -> dict[str, Any]:
    ended = subprocess.run([sys.executable, "-m", __name__, *args], capture_output=True, text=True, timeout=60, check=False)
    assert ended.returncode == 0, ended.stderr[-3000:]
    return json.loads(ended.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("store", ["async", "sync"])
@pytest.mark.parametrize("case", list(CASES))
def test_A_RUN_PAUSED_IN_ONE_PROCESS_IS_ANSWERED_IN_ANOTHER(case: str, store: str, database: str) -> None:
    asked = _in_a_process(case, "ask", store, database)
    answered = _in_a_process(case, "answer", store, database)

    assert (asked["outcome"], answered["outcome"]) == ("waiting_on_a_person", "complete")
    assert all(asked["closed"] + answered["closed"])
    if case == "held":
        assert answered["read"] == ['"swatch 3 ' + "y" * 60 + '"']
    elif case != "quickjs":
        assert answered["restored"][0] == asked["snapshots"][-1]
    if case in ("python", "quickjs"):
        assert any("answered red" in result for result in answered["results"])
    if case == "python":
        assert "kept" in answered["results"][-1]


if __name__ == "__main__":
    asyncio.run(_segment(*sys.argv[1:]))
