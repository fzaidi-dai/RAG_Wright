"""Spend caps: how much money model calls may cost in a day, a week or a month (model routing, MR-7).

A `SpendCap` is an amount in US dollars for a period, on one model or all of them, for the whole deployment or for each
tenant. `spend_scope(limits, scope)` puts the caps in force for the work inside it, and every model the engine builds
keeps to them there, whoever calls it: an agent's tiers, its tools, a program's sub-calls, the decision model.

**A cap reserves before the call; it does not count afterwards.** Counted afterwards, calls made together each see the
money still there, and all of them take it. So a call first holds the most it can cost, against every cap that applies, in
one step; then it settles at what the provider says it cost, and the rest is free again. A call that does not fit is never
sent, and `SpendCapReached` names the cap.

**The most a call can cost** is its input, over-counted, and its output limit, at the profile's `price`. So a call needs a
limit (`SpendLimits.max_output_tokens`, where it sets none) and a price; one with no price is refused, because unknown is
not free. The bound is as good as the price: where one model is sold at many, give the profile's routing the same ceiling.

**A call that never came back** (a crash, a timeout) may have been billed, so its hold counts until `lease_s` is up, and is
then freed. It is not charged in full for good: a hold is many times what a call costs, and a few timeouts would use up a
month. What such calls did cost is therefore not in the record; a spending limit on the provider's key covers it.

**Periods are UTC**: a day from midnight, a week from Monday, a month from the 1st. A call counts on the day it began.
"""

from __future__ import annotations

import contextvars
import json
import logging
import math
import sqlite3
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from langchain_core.callbacks import BaseCallbackHandler

from rag_wright.util.sqlite_wal import connect_shared

logger = logging.getLogger(__name__)

#: Amounts are whole billionths of a dollar: a call can cost less than a millionth, and a store sums them exactly.
NANO = 1_000_000_000
#: UTF-8 bytes per token, low on purpose: a hold must not be smaller than the call.
BYTES_PER_TOKEN = 2.5
#: Tokens a request adds around each message, and an image's, generously.
PER_MESSAGE, PER_IMAGE = 20, 5_000


@dataclass(frozen=True, slots=True)
class SpendCap:
    """At most `usd` per `per`."""

    usd: float
    per: Literal["day", "week", "month"]
    #: One model's id; `None`: every model together.
    model: str | None = None
    #: The whole deployment's, or the same amount for each tenant (the first part of a run's `scope`).
    of: Literal["deployment", "tenant"] = "deployment"

    def __post_init__(self) -> None:
        if not (math.isfinite(self.usd) and self.usd > 0):
            raise ValueError(f"usd={self.usd!r}: a cap is an amount above zero")
        if self.per not in ("day", "week", "month"):
            raise ValueError(f"per={self.per!r} is not a day, a week or a month")
        if self.of not in ("deployment", "tenant"):
            raise ValueError(f"of={self.of!r} is neither the deployment's nor a tenant's")

    @property
    def nano(self) -> int:
        return round(self.usd * NANO)

    def covers(self, model: str) -> bool:
        return self.model in (None, model)

    def since(self, today: date) -> date:
        """The first day of the period `today` is in."""
        if self.per == "week":
            return today - timedelta(days=today.weekday())
        return today.replace(day=1) if self.per == "month" else today

    def __str__(self) -> str:
        whose = "each tenant" if self.of == "tenant" else "the deployment"
        usd = f"{self.usd:,.2f}" if self.usd >= 0.01 else f"{self.usd:g}"
        return f"the cap of ${usd} a {self.per} on {self.model or 'all models'} for {whose}"


class SpendCapReached(RuntimeError):
    """A call that could pass a cap, so it was not sent. Its text names the cap and not what is left: a run passes it on
    to its reader, and what the deployment has left tells one tenant of the others. The figures are its fields."""

    def __init__(self, cap: SpendCap, *, needed_usd: float, left_usd: float) -> None:
        super().__init__(f"{cap} has too little left for this call")
        self.cap, self.needed_usd, self.left_usd = cap, needed_usd, left_usd


# --- where spending is kept ---------------------------------------------------------------------------------------


@runtime_checkable
class SpendStore(Protocol):
    """Where spending is kept, for every process that shares the caps. Called from worker threads, so it may block.

    What is settled is kept per day, tenant and model, whatever the caps are, so a cap added later counts what was already
    spent. Amounts are billionths of a dollar. `check_spend_store` checks these rules.
    """

    def hold(self, key: str, nano: int, *, tenant: str, model: str, caps: tuple[SpendCap, ...], now: datetime,
             lease_s: float) -> tuple[SpendCap, int] | None:
        """Hold `nano` for the call `key` until `lease_s` from `now`, or hold nothing and return the first of `caps` it
        would pass and what that cap has left. Checking and holding are one step, across every process."""
        ...

    def settle(self, key: str, nano: int) -> None:
        """Replace the call's hold, lapsed or not, by what it cost. A key with no hold changes nothing."""
        ...

    def counted(self, cap: SpendCap, *, tenant: str, now: datetime) -> tuple[int, int]:
        """What counts against `cap` in the period `now` is in: settled, and held."""
        ...


def _whose(cap: SpendCap, tenant: str) -> tuple[str, str]:
    """The tenant and the model a cap sums over; empty for all."""
    return (tenant if cap.of == "tenant" else ""), cap.model or ""


@dataclass
class _Hold:
    day: str
    tenant: str
    model: str
    nano: int
    until: float


class InMemorySpend:
    """One process's `SpendStore`, for tests: a restart forgets it."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._settled: dict[tuple[str, str, str], int] = {}
        self._holds: dict[str, _Hold] = {}

    def _counted(self, cap: SpendCap, tenant: str, now: datetime) -> tuple[int, int]:
        since, (who, what) = cap.since(now.date()).isoformat(), _whose(cap, tenant)

        def mine(day: str, of: str, model: str) -> bool:
            return day >= since and who in ("", of) and what in ("", model)

        return (sum(nano for key, nano in self._settled.items() if mine(*key)),
                sum(h.nano for h in self._holds.values() if h.until > now.timestamp() and mine(h.day, h.tenant, h.model)))

    def counted(self, cap: SpendCap, *, tenant: str, now: datetime) -> tuple[int, int]:
        with self._lock:
            return self._counted(cap, tenant, now)

    def hold(self, key: str, nano: int, *, tenant: str, model: str, caps: tuple[SpendCap, ...], now: datetime,
             lease_s: float) -> tuple[SpendCap, int] | None:
        with self._lock:
            if key in self._holds:
                return None
            for cap in caps:
                left = cap.nano - sum(self._counted(cap, tenant, now))
                if nano > left:
                    return cap, left
            self._holds[key] = _Hold(now.date().isoformat(), tenant, model, nano, now.timestamp() + lease_s)
            return None

    def settle(self, key: str, nano: int) -> None:
        with self._lock:
            held = self._holds.pop(key, None)
            if held is not None:
                of = (held.day, held.tenant, held.model)
                self._settled[of] = self._settled.get(of, 0) + nano


#: A settled call is added to four totals of its day (its tenant's and everyone's, on its model and on all), so a cap sums
#: at most one row a day however many tenants, models and calls there are.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS settled (tenant TEXT NOT NULL, model TEXT NOT NULL, day TEXT NOT NULL, nano INTEGER NOT NULL,
    PRIMARY KEY (tenant, model, day)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS holds (key TEXT PRIMARY KEY, day TEXT NOT NULL, tenant TEXT NOT NULL, model TEXT NOT NULL,
    nano INTEGER NOT NULL, until REAL NOT NULL);
CREATE INDEX IF NOT EXISTS holds_until ON holds (until);
"""
#: How long a lapsed hold's row is kept, for a call that comes back late.
_LATE_S = 24 * 3600


class SqliteSpend:
    """A durable `SpendStore` in one SQLite file, shared by the processes of one machine. Each write is one
    `BEGIN IMMEDIATE` transaction, which takes the file's write lock before it reads. Servers on several machines need a
    store in a database they share: implement `SpendStore` there."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        with closing(self._connect()) as db:
            db.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        return connect_shared(self.path)

    @contextmanager
    def _writing(self) -> Iterator[sqlite3.Connection]:
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")

    @staticmethod
    def _counted(db: sqlite3.Connection, cap: SpendCap, tenant: str, now: datetime) -> tuple[int, int]:
        since, (who, what) = cap.since(now.date()).isoformat(), _whose(cap, tenant)
        settled = db.execute("SELECT COALESCE(SUM(nano), 0) FROM settled WHERE tenant = ? AND model = ? AND day >= ?",
                             (who, what, since)).fetchone()[0]
        held = db.execute("SELECT COALESCE(SUM(nano), 0) FROM holds WHERE until > ? AND day >= ? AND ? IN ('', tenant) "
                          "AND ? IN ('', model)", (now.timestamp(), since, who, what)).fetchone()[0]
        return settled, held

    def counted(self, cap: SpendCap, *, tenant: str, now: datetime) -> tuple[int, int]:
        with closing(self._connect()) as db:
            return self._counted(db, cap, tenant, now)

    def hold(self, key: str, nano: int, *, tenant: str, model: str, caps: tuple[SpendCap, ...], now: datetime,
             lease_s: float) -> tuple[SpendCap, int] | None:
        with self._writing() as db:
            if db.execute("SELECT 1 FROM holds WHERE key = ?", (key,)).fetchone():
                return None
            for cap in caps:
                left = cap.nano - sum(self._counted(db, cap, tenant, now))
                if nano > left:
                    return cap, left
            db.execute("DELETE FROM holds WHERE until < ?", (now.timestamp() - _LATE_S,))
            db.execute("INSERT INTO holds VALUES (?, ?, ?, ?, ?, ?)",
                       (key, now.date().isoformat(), tenant, model, nano, now.timestamp() + lease_s))
        return None

    def settle(self, key: str, nano: int) -> None:
        with self._writing() as db:
            held = db.execute("DELETE FROM holds WHERE key = ? RETURNING day, tenant, model", (key,)).fetchone()
            if held is None:
                return
            day, tenant, model = held
            db.executemany("INSERT INTO settled VALUES (?, ?, ?, ?) ON CONFLICT DO UPDATE SET nano = nano + excluded.nano",
                           [(of, on, day, nano) for of in (tenant, "") for on in (model, "")])


def check_spend_store(make: Callable[[], SpendStore]) -> None:
    """The rules every `SpendStore` keeps, checked on fresh stores from `make`. Raises `AssertionError` naming the rule a
    store breaks; a product runs it on its own store in its tests."""
    from concurrent.futures import ThreadPoolExecutor

    now = datetime(2026, 12, 23, 12, tzinfo=UTC)  # a Wednesday
    day, week, month = (SpendCap(100 / NANO, per) for per in ("day", "week", "month"))
    store = make()

    def hold(key: str, nano: int, *caps: SpendCap, tenant: str = "acme", model: str = "m", at: datetime = now,
             of: SpendStore | None = None) -> Any:
        return (of or store).hold(key, nano, tenant=tenant, model=model, caps=caps or (day,), now=at, lease_s=60)

    def counted(cap: SpendCap, tenant: str = "acme", at: datetime = now) -> tuple[int, int]:
        return store.counted(cap, tenant=tenant, now=at)

    assert counted(day) == (0, 0), "a new store has nothing spent"
    assert hold("1", 60) is None and counted(day) == (0, 60), "a hold counts at once"
    assert hold("1", 60) is None and counted(day) == (0, 60), "a hold repeated on its key holds nothing more"
    assert hold("2", 41) == (day, 40), "a hold that would pass a cap is refused, naming the cap and what it has left"
    assert hold("2", 40, week, day) is None, "a hold may use all that is left"
    assert hold("3", 1, SpendCap(1, "day"), month) == (month, 0), "the first cap that would be passed is named"
    store.settle("1", 25)
    store.settle("1", 25)
    assert counted(day) == (25, 40), "a settle replaces the hold by the cost, once"
    store.settle("never held", 5)
    store.settle("2", 0)
    assert counted(day) == (25, 0), "a settle of nothing frees the hold; one with no hold changes nothing"

    assert hold("4", 10, tenant="globex", model="n") is None
    store.settle("4", 10)
    assert counted(day) == (35, 0), "a deployment's cap counts every tenant and model"
    assert counted(SpendCap(1, "day", of="tenant")) == (25, 0), "a tenant's cap counts its own"
    assert counted(SpendCap(1, "day", model="n")) == (10, 0), "a model's cap counts its own"
    assert counted(SpendCap(1, "day", model="n", of="tenant")) == (0, 0)

    assert hold("5", 65) is None and hold("6", 1) is not None
    later = now + timedelta(seconds=61)
    assert counted(day, at=later) == (35, 0) and hold("7", 65, at=later) is None, "a hold is freed when its lease ends"
    store.settle("5", 3)
    assert counted(day, at=later) == (38, 65), "a call that comes back after its lease is still charged"

    for cap, inside, outside in ((day, 11, 12), (week, 4 * 24, 4 * 24 + 12), (month, 8 * 24, 8 * 24 + 12)):
        assert counted(cap, at=now + timedelta(hours=inside))[0] == 38, f"a {cap.per} counts all of its {cap.per}"
        assert counted(cap, at=now + timedelta(hours=outside))[0] == 0, f"a new {cap.per} starts at nothing"

    crowded = make()
    with ThreadPoolExecutor(16) as pool:
        held = list(pool.map(lambda n: hold(f"crowd-{n}", 10, of=crowded) is None, range(50)))
    assert sum(held) == 10, f"50 holds of 10 made at once against 100: {sum(held)} were given; exactly 10 may be"


# --- the caps in force --------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CapStatus:
    """One cap and where it stands, in US dollars."""

    cap: SpendCap
    spent_usd: float
    held_usd: float

    @property
    def left_usd(self) -> float:
        return self.cap.usd - self.spent_usd - self.held_usd


@dataclass(frozen=True, slots=True)
class SpendLimits:
    """The caps of a deployment and where its spending is kept: one for all that should share them."""

    caps: tuple[SpendCap, ...]
    store: SpendStore
    #: The output limit of a call that sets none. It bounds what the call can cost, so it is also what is held.
    max_output_tokens: int = 32_000
    #: How long a call that never came back keeps its hold. Longer than any call takes.
    lease_s: float = 900.0
    now: Callable[[], datetime] = field(default_factory=lambda: lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        if not self.caps:
            raise ValueError("spend limits need at least one cap")
        if self.max_output_tokens < 1 or self.lease_s <= 0:
            raise ValueError("max_output_tokens and lease_s must be above zero")

    def status(self, scope: Any) -> list[CapStatus]:
        """Where each cap stands for this scope's tenant. Reads the store, so call it off the event loop."""
        now, tenant = self.now(), _tenant(scope)
        counted = [self.store.counted(cap, tenant=tenant, now=now) for cap in self.caps]
        return [CapStatus(cap, spent / NANO, held / NANO) for cap, (spent, held) in zip(self.caps, counted, strict=True)]


def _tenant(scope: Any) -> str:
    """The tenant of a run's scope (a `RunScope` or its tuple): its first part, as a paywall reads it."""
    return str(getattr(scope, "scope", scope)[0])


@dataclass(frozen=True, slots=True)
class _InForce:
    limits: SpendLimits
    tenant: str


_IN_FORCE: contextvars.ContextVar[tuple[_InForce, ...]] = contextvars.ContextVar("rag_spend_limits", default=())


@contextmanager
def spend_scope(limits: SpendLimits | None, scope: Any) -> Iterator[None]:
    """Keep every model call made inside to `limits`, for the tenant of `scope` (a run's, or its tuple). `None`: no limits
    of its own. Inside another scope a call keeps to both, and the same limits entered twice hold once."""
    active = _IN_FORCE.get()
    if limits is not None and all(one.limits is not limits for one in active):
        active = (*active, _InForce(limits, _tenant(scope)))
    token = _IN_FORCE.set(active)
    try:
        yield
    finally:
        _IN_FORCE.reset(token)


def output_limit() -> int | None:
    """The output limit a call that sets none is given: the least of the limits in force, or `None` without any."""
    return min((one.limits.max_output_tokens for one in _IN_FORCE.get()), default=None)


@dataclass(frozen=True, slots=True)
class Held:
    """What one call holds, in the store of each of the limits in force."""

    key: str
    usd: float
    stores: tuple[SpendStore, ...]

    def settle(self, usd: float) -> None:
        """The call cost `usd`; 0 frees the hold. A store that fails is logged: the call is done, and its hold lapses."""
        if usd > self.usd:
            logger.warning("spend_above_its_hold held_usd=%.6f cost_usd=%.6f: is the profile's price a ceiling?", self.usd, usd)
        for store in self.stores:
            try:
                store.settle(self.key, math.ceil(usd * NANO))
            except Exception:  # noqa: BLE001
                logger.error("spend_settle_failed key=%s cost_usd=%.6f", self.key, usd, exc_info=True)


def hold(model: str, usd: float | None) -> Held | None:
    """Hold `usd` for one call to `model` against the caps in force; `None` when there are none. Raises `SpendCapReached`,
    or `ValueError` for a call whose cost is unknown."""
    active = _IN_FORCE.get()
    if not active:
        return None
    if usd is None:
        raise ValueError(f"{model} has no price in its profile, so no cap can bound its cost: give it a `price`")
    key, nano, stores = uuid.uuid4().hex, math.ceil(usd * NANO), []
    for one in active:
        limits = one.limits
        try:
            passed = limits.store.hold(key, nano, tenant=one.tenant, model=model, now=limits.now(), lease_s=limits.lease_s,
                                       caps=tuple(cap for cap in limits.caps if cap.covers(model)))
        except BaseException:
            Held(key, usd, tuple(stores)).settle(0.0)
            raise
        if passed is not None:
            Held(key, usd, tuple(stores)).settle(0.0)
            logger.warning("spend_cap_reached cap=%r tenant=%s model=%s needed_usd=%.4f left_usd=%.4f", str(passed[0]),
                           one.tenant, model, usd, passed[1] / NANO)
            raise SpendCapReached(passed[0], needed_usd=usd, left_usd=passed[1] / NANO)
        stores.append(limits.store)
    return Held(key, usd, tuple(stores))


def no_room_for(model: str, messages: list) -> str:
    """Why `model`'s next call on `messages` would pass a cap in force, or an empty string. It holds nothing, so the call
    may still be refused. Reads the store, so call it off the event loop."""
    from rag_wright.models.profiles import profile_for

    active = _IN_FORCE.get()
    usd = most_it_can_cost(profile_for(model), messages, {"max_tokens": output_limit()}) if active else None
    for one in active if usd is not None else ():
        for status in one.limits.status((one.tenant,)):
            if status.cap.covers(model) and usd > status.left_usd:
                return str(SpendCapReached(status.cap, needed_usd=usd, left_usd=status.left_usd))
    return ""


# --- one chat call ----------------------------------------------------------------------------------------------


def tokens_at_most(value: Any) -> int:
    """The tokens of text or plain data, over-counted."""
    text = value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)
    return math.ceil(len(text.encode("utf-8", "replace")) / BYTES_PER_TOKEN)


def most_it_can_cost(profile: Any, messages: list, asked: dict[str, Any]) -> float | None:
    """The most a call can cost in US dollars, or `None` when that is unknown. `asked` is the request's parameters."""
    tokens, whole = 0, profile.context_tokens
    for message in messages:
        tokens += PER_MESSAGE
        for block in message.content_blocks:
            if block["type"] == "image":
                tokens += PER_IMAGE
            elif block["type"] in ("audio", "video", "file"):  # its tokens cannot be told from its bytes
                if whole is None:
                    return None
                tokens += whole
            else:
                tokens += tokens_at_most(block)
    tokens += sum(tokens_at_most(asked[part]) for part in ("tools", "response_format") if asked.get(part))
    tokens = tokens if whole is None else min(tokens, whole)
    output = asked.get("max_completion_tokens") or asked.get("max_tokens") or whole
    return None if output is None else profile.expected_cost(tokens, output)


class CapGuard(BaseCallbackHandler):
    """On every chat model the seam builds: each call holds its cost before it is sent, and settles after. Without limits
    in force it does nothing. LangChain runs it off the event loop, in the caller's context."""

    raise_error = True  # LangChain logs and drops a handler's error otherwise, and the call would be sent

    def __init__(self, model_id: str) -> None:
        self.model_id = model_id
        self._open: dict[Any, Held] = {}

    def on_chat_model_start(self, serialized: Any, messages: list, *, run_id: Any, **kwargs: Any) -> None:
        if not _IN_FORCE.get():
            return
        from rag_wright.models.profiles import profile_for

        asked = kwargs.get("invocation_params") or {}
        usd = most_it_can_cost(profile_for(self.model_id), [m for batch in messages for m in batch], asked)
        self._open[run_id] = hold(self.model_id, usd)

    def on_llm_end(self, response: Any, *, run_id: Any, **kwargs: Any) -> None:
        held = self._open.pop(run_id, None)
        if held is None:
            return
        from rag_wright.models.profiles import profile_for
        from rag_wright.models.seam import _call_usage

        given, made, cost = _call_usage(response)
        if cost is None:  # a server billed by the hour reports none: its tokens at the profile's price, never free
            cost = profile_for(self.model_id).expected_cost(given, made) if given or made else held.usd
        held.settle(cost)

    def on_llm_error(self, error: BaseException, *, run_id: Any, **kwargs: Any) -> None:
        import openai

        held = self._open.pop(run_id, None)
        # refused by the provider, so not billed; anything else may have been, and stays held until its lease ends
        if held is not None and isinstance(error, openai.APIStatusError):
            held.settle(0.0)
