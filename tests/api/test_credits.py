"""CR-4 (ADR-0162): the credit ledger.

A `CreditLedger` holds each account's credits (the account is the paying tenant). Credits are granted (a purchase),
held before a call runs, and the hold is settled for what the call cost (the rest released) or released. No hold
is ever granted past what is available, however many calls ask at once, and every write is idempotent on its key:
a retried call or a redelivered purchase changes nothing twice.

`check_ledger` is the conformance suite: the engine runs it on its in-memory and SQLite ledgers, and a product runs
it on its own.
"""

from __future__ import annotations

import asyncio

import pytest

from rag_wright.api import InMemoryLedger, InsufficientCredits, SqliteLedger, check_ledger


async def test_THE_IN_MEMORY_LEDGER_CONFORMS() -> None:
    await check_ledger(InMemoryLedger)


async def test_THE_SQLITE_LEDGER_CONFORMS(tmp_path) -> None:
    paths = iter(range(1000))
    await check_ledger(lambda: SqliteLedger(tmp_path / f"ledger-{next(paths)}.db"))


async def test_TWO_SQLITE_LEDGERS_ON_ONE_FILE_NEVER_OVERDRAW_BETWEEN_THEM(tmp_path) -> None:
    """Two server processes share one database: their concurrent holds still never pass the balance."""
    path = tmp_path / "shared.db"
    first, second = SqliteLedger(path), SqliteLedger(path)
    await first.grant("acme", 100, key="buy-1")

    async def hold(ledger, n):
        try:
            await ledger.hold("acme", 10, key=f"h{n}")
            return True
        except InsufficientCredits:
            return False

    held = await asyncio.gather(*(hold(first if n % 2 else second, n) for n in range(40)))
    assert sum(held) == 10
    assert (await first.balance("acme")).available == 0


async def test_A_HOLD_PAST_THE_BALANCE_SAYS_WHAT_IS_AVAILABLE_AND_WHAT_WAS_NEEDED() -> None:
    ledger = InMemoryLedger()
    await ledger.grant("acme", 30, key="buy-1")
    with pytest.raises(InsufficientCredits) as refused:
        await ledger.hold("acme", 50, key="h1")
    assert (refused.value.available, refused.value.needed) == (30, 50)


async def test_THE_CONFORMANCE_SUITE_CATCHES_A_LEDGER_THAT_OVERDRAWS() -> None:
    class Overdraws(InMemoryLedger):
        async def hold(self, account, credits, *, key, run_id=None):
            from rag_wright.api.credits import _Hold, _whole

            _whole(credits)
            available = (await self.balance(account)).available
            await asyncio.sleep(0)  # checks, yields, then writes: the race a ledger must not have
            if credits > available:
                raise InsufficientCredits(account, available, credits)
            self._holds.setdefault(key, _Hold(account, credits, run_id))

    with pytest.raises(AssertionError, match="concurrent"):
        await check_ledger(Overdraws)


_HOLDER = """
import asyncio, sys
from rag_wright.api import InsufficientCredits, SqliteLedger

async def main(path, name):
    ledger = SqliteLedger(path)
    async def one(n):
        try:
            await ledger.hold("acme", 10, key=f"{name}-{n}")
            return 1
        except InsufficientCredits:
            return 0
    print(sum(await asyncio.gather(*(one(n) for n in range(30)))))

asyncio.run(main(sys.argv[1], sys.argv[2]))
"""


async def test_TWO_PROCESSES_ON_ONE_SQLITE_FILE_NEVER_OVERDRAW(tmp_path) -> None:
    import sys

    path = tmp_path / "shared.db"
    await SqliteLedger(path).grant("acme", 200, key="buy-1")
    script = tmp_path / "holder.py"
    script.write_text(_HOLDER)
    procs = [await asyncio.create_subprocess_exec(sys.executable, "-I", str(script), str(path), name,
                                                  stdout=asyncio.subprocess.PIPE) for name in ("a", "b")]
    won = [int((await p.communicate())[0]) for p in procs]

    assert sum(won) == 20, won
    assert (await SqliteLedger(path).balance("acme")).available == 0
