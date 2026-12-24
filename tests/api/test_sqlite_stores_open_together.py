"""Servers started together open one new SQLite file at the same moment, and none may fail.

SQLite's change to write-ahead mode does not wait for the lock as other statements do: about half of 8 processes opening a
new store together ended with "database is locked".
"""

from __future__ import annotations

import subprocess
import sys

import pytest

_OPEN = """
import sys
from rag_wright.api import SqliteLedger, SqliteSpend
make = {"ledger": SqliteLedger, "spend": SqliteSpend}[sys.argv[1]]
print("ready", flush=True)
sys.stdin.readline()
for n in range(25):
    make(f"{sys.argv[2]}/{n}.db")
"""


@pytest.mark.parametrize("store", ["ledger", "spend"])
def test_PROCESSES_THAT_OPEN_A_NEW_STORE_TOGETHER_ALL_SUCCEED(store: str, tmp_path) -> None:
    script = tmp_path / "opens.py"
    script.write_text(_OPEN)
    procs = [subprocess.Popen([sys.executable, "-I", str(script), store, str(tmp_path)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(4)]
    for proc in procs:
        assert proc.stdout.readline() == "ready\n"
    for proc in procs:
        proc.stdin.write("go\n")
        proc.stdin.flush()
    failed = [err.strip().splitlines()[-1] for proc in procs for err in [proc.communicate()[1]] if proc.returncode]
    assert not failed, failed
