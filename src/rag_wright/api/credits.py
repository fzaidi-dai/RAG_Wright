"""CR-4 (ADR-0162): the credit ledger a product's paid capabilities are charged from.

An account's credits (the account is the paying tenant) move four ways:

- `grant` adds credits: a purchase on the product's portal, a top-up.
- `hold` reserves credits before a call runs, the most it can be charged (`Pricing.hold`). A hold is refused with
  `InsufficientCredits` when the account's available credits (its balance less its open holds) cannot cover it, so a
  call never runs on credits that are not there, however many calls ask at once.
- `settle` charges a hold what the call cost, never more than was held, and frees the rest; its `run_id`, when given,
  names the run the charge belongs to (a call learns the run it started only as it ends).
- `release` frees a hold without charging it (the call did not run, or cost nothing).

**Every write is idempotent on its key.** A grant's key is the purchase (a Stripe event id), a hold's key is the call
or run it reserves for; repeating a write with a key already used changes nothing and answers as the first did. A
retried call or a redelivered purchase is never charged or credited twice.

**Credits are whole numbers**, never floats: a ledger sums them.

`InMemoryLedger` is for tests and one process. `SqliteLedger` is the reference durable ledger (stdlib `sqlite3`,
each write one `BEGIN IMMEDIATE` transaction, so several processes sharing one file never overdraw between them). A
product with its own database implements `CreditLedger` there and runs `check_ledger` on it.
"""

from __future__ import annotations

import asyncio
import json
import math
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable


class InsufficientCredits(Exception):
    """A hold the account's available credits cannot cover."""

    def __init__(self, account: str, available: int, needed: int) -> None:
        super().__init__(f"account {account!r} has {available} credits available; this call needs {needed}")
        self.account, self.available, self.needed = account, available, needed


@dataclass(frozen=True)
class Balance:
    """An account's credits: all it has, what open holds reserve, and what is left to hold."""

    credits: int
    held: int

    @property
    def available(self) -> int:
        return self.credits - self.held


@dataclass(frozen=True)
class Entry:
    """One movement on an account: a grant, or a settled charge."""

    account: str
    kind: Literal["grant", "charge"]
    credits: int
    key: str
    at: datetime
    run_id: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class CreditLedger(Protocol):
    """Where an account's credits are kept. See the module docstring for the rules every implementation keeps."""

    async def balance(self, account: str) -> Balance: ...

    async def grant(self, account: str, credits: int, *, key: str, detail: dict | None = None) -> Balance: ...

    async def hold(self, account: str, credits: int, *, key: str, run_id: str | None = None) -> None: ...

    async def settle(self, key: str, credits: int, *, run_id: str | None = None, detail: dict | None = None) -> int: ...

    async def release(self, key: str) -> None: ...

    async def history(self, account: str, *, limit: int = 100) -> list[Entry]: ...


def _whole(credits: int) -> int:
    if isinstance(credits, bool) or not isinstance(credits, int) or credits < 0:
        raise ValueError(f"credits are a whole number, zero or more; got {credits!r}")
    return credits


# --- in memory --------------------------------------------------------------------------------------------


@dataclass
class _Hold:
    account: str
    credits: int
    run_id: str | None
    state: Literal["open", "settled", "released"] = "open"
    charged: int = 0


class InMemoryLedger:
    """A `CreditLedger` in this process's memory: for tests and a single process."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._entries: list[Entry] = []
        self._holds: dict[str, _Hold] = {}

    def _balance(self, account: str) -> Balance:
        credits = sum(e.credits if e.kind == "grant" else -e.credits for e in self._entries if e.account == account)
        held = sum(h.credits for h in self._holds.values() if h.account == account and h.state == "open")
        return Balance(credits, held)

    async def balance(self, account: str) -> Balance:
        return self._balance(account)

    async def grant(self, account: str, credits: int, *, key: str, detail: dict | None = None) -> Balance:
        _whole(credits)
        async with self._lock:
            if not any(e.kind == "grant" and e.key == key for e in self._entries):
                self._entries.append(Entry(account, "grant", credits, key, datetime.now(UTC), detail=detail or {}))
            return self._balance(account)

    async def hold(self, account: str, credits: int, *, key: str, run_id: str | None = None) -> None:
        _whole(credits)
        async with self._lock:
            if key in self._holds:
                return
            available = self._balance(account).available
            if credits > available:
                raise InsufficientCredits(account, available, credits)
            self._holds[key] = _Hold(account, credits, run_id)

    async def settle(self, key: str, credits: int, *, run_id: str | None = None, detail: dict | None = None) -> int:
        _whole(credits)
        async with self._lock:
            hold = self._holds[key]
            if hold.state != "open":
                return hold.charged
            hold.state, hold.charged = "settled", min(credits, hold.credits)
            if hold.charged:
                self._entries.append(Entry(hold.account, "charge", hold.charged, key, datetime.now(UTC),
                                           run_id=run_id or hold.run_id, detail=detail or {}))
            return hold.charged

    async def release(self, key: str) -> None:
        async with self._lock:
            hold = self._holds.get(key)
            if hold is not None and hold.state == "open":
                hold.state = "released"

    async def history(self, account: str, *, limit: int = 100) -> list[Entry]:
        return [e for e in reversed(self._entries) if e.account == account][:limit]


# --- SQLite ----------------------------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT, account TEXT NOT NULL, kind TEXT NOT NULL, credits INTEGER NOT NULL,
    key TEXT NOT NULL, at TEXT NOT NULL, run_id TEXT, detail TEXT NOT NULL, UNIQUE (kind, key));
CREATE INDEX IF NOT EXISTS entries_account ON entries (account);
CREATE TABLE IF NOT EXISTS holds (
    key TEXT PRIMARY KEY, account TEXT NOT NULL, credits INTEGER NOT NULL, run_id TEXT,
    state TEXT NOT NULL, charged INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS holds_open ON holds (account, state);
"""


class SqliteLedger:
    """A durable `CreditLedger` in one SQLite file. Each write is one `BEGIN IMMEDIATE` transaction, which takes the
    file's write lock before it reads, so ledgers in several processes sharing the file never overdraw."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        with self._connect() as db:
            db.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.execute("PRAGMA journal_mode=WAL")
        return db

    def _write(self, work: Callable[[sqlite3.Connection], Any]) -> Any:
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            try:
                result = work(db)
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")
            return result
        finally:
            db.close()

    @staticmethod
    def _balance(db: sqlite3.Connection, account: str) -> Balance:
        credits = db.execute("SELECT COALESCE(SUM(CASE kind WHEN 'grant' THEN credits ELSE -credits END), 0) "
                             "FROM entries WHERE account = ?", (account,)).fetchone()[0]
        held = db.execute("SELECT COALESCE(SUM(credits), 0) FROM holds WHERE account = ? AND state = 'open'",
                          (account,)).fetchone()[0]
        return Balance(credits, held)

    async def balance(self, account: str) -> Balance:
        def read() -> Balance:
            db = self._connect()
            try:
                return self._balance(db, account)
            finally:
                db.close()

        return await asyncio.to_thread(read)

    async def grant(self, account: str, credits: int, *, key: str, detail: dict | None = None) -> Balance:
        _whole(credits)

        def work(db: sqlite3.Connection) -> Balance:
            db.execute("INSERT OR IGNORE INTO entries (account, kind, credits, key, at, detail) "
                       "VALUES (?, 'grant', ?, ?, ?, ?)",
                       (account, credits, key, datetime.now(UTC).isoformat(), json.dumps(detail or {})))
            return self._balance(db, account)

        return await asyncio.to_thread(self._write, work)

    async def hold(self, account: str, credits: int, *, key: str, run_id: str | None = None) -> None:
        _whole(credits)

        def work(db: sqlite3.Connection) -> None:
            if db.execute("SELECT 1 FROM holds WHERE key = ?", (key,)).fetchone():
                return
            available = self._balance(db, account).available
            if credits > available:
                raise InsufficientCredits(account, available, credits)
            db.execute("INSERT INTO holds (key, account, credits, run_id, state) VALUES (?, ?, ?, ?, 'open')",
                       (key, account, credits, run_id))

        await asyncio.to_thread(self._write, work)

    async def settle(self, key: str, credits: int, *, run_id: str | None = None, detail: dict | None = None) -> int:
        _whole(credits)

        def work(db: sqlite3.Connection) -> int:
            row = db.execute("SELECT account, credits, run_id, state, charged FROM holds WHERE key = ?",
                             (key,)).fetchone()
            if row is None:
                raise KeyError(f"no hold {key!r}")
            account, held, held_run, state, charged = row
            if state != "open":
                return charged
            charged = min(credits, held)
            db.execute("UPDATE holds SET state = 'settled', charged = ? WHERE key = ?", (charged, key))
            if charged:
                db.execute("INSERT INTO entries (account, kind, credits, key, at, run_id, detail) "
                           "VALUES (?, 'charge', ?, ?, ?, ?, ?)",
                           (account, charged, key, datetime.now(UTC).isoformat(), run_id or held_run,
                            json.dumps(detail or {})))
            return charged

        return await asyncio.to_thread(self._write, work)

    async def release(self, key: str) -> None:
        await asyncio.to_thread(self._write, lambda db: db.execute(
            "UPDATE holds SET state = 'released' WHERE key = ? AND state = 'open'", (key,)))

    async def history(self, account: str, *, limit: int = 100) -> list[Entry]:
        def read() -> list[Entry]:
            db = self._connect()
            try:
                rows = db.execute("SELECT account, kind, credits, key, at, run_id, detail FROM entries "
                                  "WHERE account = ? ORDER BY id DESC LIMIT ?", (account, limit)).fetchall()
            finally:
                db.close()
            return [Entry(a, k, c, key, datetime.fromisoformat(at), run_id, json.loads(d))
                    for a, k, c, key, at, run_id, d in rows]

        return await asyncio.to_thread(read)


# --- conformance ------------------------------------------------------------------------------------------


async def check_ledger(make: Callable[[], CreditLedger]) -> None:
    """The rules every `CreditLedger` keeps, checked on fresh ledgers from `make`. Raises `AssertionError` naming the
    rule a ledger breaks; a product runs it on its own ledger in its tests."""
    ledger = make()
    assert (await ledger.balance("acme")).credits == 0, "a new account has no credits"
    assert (await ledger.grant("acme", 100, key="buy-1")).credits == 100, "a grant adds its credits"
    assert (await ledger.grant("acme", 100, key="buy-1")).credits == 100, "a grant repeated on its key adds nothing"
    await ledger.grant("globex", 7, key="buy-g")
    assert (await ledger.balance("acme")).credits == 100, "accounts are separate"

    await ledger.hold("acme", 40, key="call-1", run_id="run-1")
    await ledger.hold("acme", 40, key="call-1", run_id="run-1")
    balance = await ledger.balance("acme")
    assert (balance.credits, balance.held, balance.available) == (100, 40, 60), \
        "a hold reserves credits without charging them, once per key"
    try:
        await ledger.hold("acme", 61, key="call-2")
        raise AssertionError("a hold past the available credits must be refused")
    except InsufficientCredits as refused:
        assert (refused.available, refused.needed) == (60, 61), "a refusal says what is available and needed"

    assert await ledger.settle("call-1", 25, detail={"capability": "desk"}) == 25, "a settle charges what it is told"
    assert await ledger.settle("call-1", 99) == 25, "a settle repeated on its key charges nothing more"
    balance = await ledger.balance("acme")
    assert (balance.credits, balance.held) == (75, 0), "a settle frees what it did not charge"

    await ledger.hold("acme", 10, key="call-3")
    assert await ledger.settle("call-3", 50, run_id="run-3") == 10, "a settle never charges more than was held"
    await ledger.hold("acme", 10, key="call-4")
    await ledger.release("call-4")
    await ledger.release("call-4")
    assert await ledger.settle("call-4", 10) == 0, "a released hold is never charged"
    assert (await ledger.balance("acme")).credits == 65

    (latest, *_) = await ledger.history("acme")
    assert (latest.kind, latest.credits, latest.key) == ("charge", 10, "call-3"), "history is newest first"
    assert latest.run_id == "run-3", "a settle names the run its call started"
    charge = next(e for e in await ledger.history("acme") if e.key == "call-1")
    assert charge.run_id == "run-1" and charge.detail == {"capability": "desk"}, "a charge keeps its run and detail"

    for bad in (-1, 1.5):
        try:
            await ledger.hold("acme", bad, key=f"bad-{bad}")
            raise AssertionError(f"credits must be whole and not negative; {bad!r} was accepted")
        except ValueError:
            pass

    crowded = make()
    await crowded.grant("acme", 100, key="buy-1")

    async def try_hold(n: int) -> bool:
        try:
            await crowded.hold("acme", 10, key=f"crowd-{n}")
            return True
        except InsufficientCredits:
            return False

    held = await asyncio.gather(*(try_hold(n) for n in range(50)))
    assert sum(held) == 10, f"50 concurrent holds of 10 against 100 credits granted {sum(held)}; exactly 10 may be"


# --- charging ------------------------------------------------------------------------------------------------


class PaymentRequired(Exception):
    """A priced call refused because the paying account cannot cover what it may cost."""

    def __init__(self, refused: InsufficientCredits, top_up_url: str) -> None:
        super().__init__(f"Not enough credits for this call: {refused.available} available, up to {refused.needed} "
                         f"needed. Top up at {top_up_url}")
        self.available, self.needed, self.top_up_url = refused.available, refused.needed, top_up_url

    def as_data(self) -> dict[str, Any]:
        return {"available": self.available, "needed": self.needed, "top_up_url": self.top_up_url}


def _tenant(scope: Any) -> str:
    """The paying account by default: the tenant, the first part of the run's scope (a `RunScope` or its tuple)."""
    return getattr(scope, "scope", scope)[0]


@dataclass(frozen=True)
class Paywall:
    """How a server or a door charges priced calls (ADR-0162). The product's settings, with no engine defaults:

    - `ledger` (one for every tenant) or `ledger_for(scope)` (each tenant's own, in its own database);
    - `credits_per_usd`: what one US dollar of metered cost is charged in credits;
    - `top_up_url`: where a caller who has run out buys more (its portal), said in every refusal;
    - `account_for(scope)`: the paying account, by default the tenant (`scope.scope[0]`).

    A cost the providers did not report (`calls_without_cost`, a self-hosted model) is not charged in dollars: price
    such capabilities by their tokens (`input_per_1k`, `output_per_1k`) or `per_call`."""

    credits_per_usd: float
    top_up_url: str
    ledger: CreditLedger | None = None
    ledger_for: Callable[[Any], CreditLedger] | None = None
    account_for: Callable[[Any], str] = _tenant

    def __post_init__(self) -> None:
        if (self.ledger is None) == (self.ledger_for is None):
            raise ValueError("a paywall takes ledger (one for every tenant) or ledger_for (each tenant's own)")
        if self.credits_per_usd <= 0:
            raise ValueError("credits_per_usd is how many credits a dollar of metered cost is charged; it must be > 0")

    def ledger_of(self, scope: Any) -> CreditLedger:
        return self.ledger if self.ledger is not None else self.ledger_for(scope)

    def charge(self, pricing: Any, used: Any, *, starts: bool, ok: bool) -> int:
        """What a call is charged: `per_call` when it starts a run and succeeds, plus, when metered, what it `used` (a
        `UsageRecord`) in credits -- its cost at `credits_per_usd` and its tokens at the price's rates, rounded up --
        between `minimum` (on a start) and `maximum`."""
        fixed = pricing.per_call if starts and ok else 0
        if not pricing.metered:
            return fixed
        metered = math.ceil(used.cost_usd * self.credits_per_usd + used.input_tokens * pricing.input_per_1k / 1000
                            + used.output_tokens * pricing.output_per_1k / 1000)
        return fixed + min(max(metered, pricing.minimum if starts else 0), pricing.maximum)


def hold_for(pricing: Any, *, starts: bool) -> int:
    """The most one call (a start) or one resume can be charged."""
    return (pricing.per_call if starts else 0) + (pricing.maximum or 0)
