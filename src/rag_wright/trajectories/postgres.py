"""Agent runs' ATIF records in PostgreSQL (ADR-0169), for several servers, search and totals.

Three tables in a schema of their own: `events`, every ATIF record as JSON with the words in it indexed; `runs`, one row a
run with what it came to, for a product's screens and any reporting tool; and `blobs`, the images and long texts.

**The agent never waits for the database.** What is recorded is held and written by one thread, in small batches; only the
end of a run's segment waits, so that another server can go on from there. While the database is away a batch is tried
again for `give_up_s`, and then the runs in it are given up: their recording ends, the agent goes on, and the memory is
freed. A crash of the process loses what the last batch had not written, a fraction of a second.

**Tenants are kept apart twice**: every query names the scope, and the tables have row-level security, so a query that
forgets to, a product's own or a reporting tool's, sees no rows until it says whose it is for:
`SELECT set_config('ragwright.tenant', '<tenant>', false)`. PostgreSQL does not hold a superuser to
that, nor the tables' owner, so there are two roles: one runs `setup`, and the product connects as another.
"""

from __future__ import annotations

import atexit
import json
import logging
import threading
import time
import uuid
from collections import Counter, deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, fields
from datetime import datetime
from itertools import groupby
from typing import Any

from rag_wright.trajectories import TrajectoryStore, blob_uri, validate_run

logger = logging.getLogger(__name__)

#: A run, as the store knows it.
_Run = tuple[tuple[str, ...], str]

#: The most held for the database, and the most of it in one batch, in bytes.
_MOST_HELD, _BATCH = 64 * 1024 * 1024, 8 * 1024 * 1024
#: How long opening a connection may take, and after one failed, how long the next is refused at once.
_CONNECT_S, _DOWN_S = 5, 15.0
#: How long the end of a segment waits for its records to be written.
_FLUSH_S = 10.0
#: The most of one record's text that can be searched, in characters: PostgreSQL's index of one text has a limit.
_SEARCHED = 100_000

_SCHEMA = """
SELECT pg_advisory_xact_lock(hashtext('rag_wright_trajectories'));
CREATE SCHEMA IF NOT EXISTS {s};
CREATE TABLE IF NOT EXISTS {s}.events (
    seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id uuid NOT NULL UNIQUE,
    tenant text NOT NULL, scope text[] NOT NULL, run_id text NOT NULL,
    record json NOT NULL, words tsvector NOT NULL,
    CHECK (scope[1] = tenant));
CREATE INDEX IF NOT EXISTS events_run ON {s}.events (tenant, run_id, scope, seq);
CREATE INDEX IF NOT EXISTS events_words ON {s}.events USING gin (words);
CREATE TABLE IF NOT EXISTS {s}.runs (
    tenant text NOT NULL, scope text[] NOT NULL, run_id text NOT NULL,
    agent text, status text, error text, started timestamptz, updated timestamptz, models text[] NOT NULL DEFAULT '{{}}',
    model_calls bigint NOT NULL DEFAULT 0, tool_calls bigint NOT NULL DEFAULT 0, errors bigint NOT NULL DEFAULT 0,
    input_tokens bigint NOT NULL DEFAULT 0, output_tokens bigint NOT NULL DEFAULT 0, cost_usd numeric NOT NULL DEFAULT 0,
    cross_tenant_use boolean NOT NULL DEFAULT false,
    PRIMARY KEY (tenant, scope, run_id), CHECK (scope[1] = tenant));
ALTER TABLE {s}.runs ADD COLUMN IF NOT EXISTS passed boolean,
    ADD COLUMN IF NOT EXISTS verdicts boolean[] NOT NULL DEFAULT '{{}}';
CREATE INDEX IF NOT EXISTS runs_started ON {s}.runs (tenant, started DESC);
CREATE TABLE IF NOT EXISTS {s}.blobs (
    tenant text NOT NULL, scope text[] NOT NULL, run_id text NOT NULL, digest text NOT NULL, data bytea NOT NULL,
    PRIMARY KEY (tenant, scope, run_id, digest), CHECK (scope[1] = tenant));
"""
# `json` and not `jsonb`, which puts an object's keys in an order of its own: a call is kept as the model wrote it.

_KEPT_APART = """
ALTER TABLE {s}.{t} ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS one_tenant ON {s}.{t};
CREATE POLICY one_tenant ON {s}.{t} USING (tenant = current_setting('ragwright.tenant', true));
"""

#: The search for words, as the tables' owner. **Under row-level security PostgreSQL never uses the index of words**: it
#: would look at them before it knew whose they were. So this function, which does nothing else, keeps to the tenant itself.
_SEARCH = """
CREATE OR REPLACE FUNCTION {s}.runs_that_say(asked text) RETURNS TABLE (scope text[], run_id text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT DISTINCT kept.scope, kept.run_id FROM {s}.events AS kept
    WHERE kept.tenant = current_setting('ragwright.tenant', true)
      AND kept.words @@ websearch_to_tsquery('pg_catalog.simple', asked) $$;
REVOKE ALL ON FUNCTION {s}.runs_that_say(text) FROM PUBLIC;
"""

_FOR_THE_PRODUCT = """
GRANT USAGE ON SCHEMA {s} TO {role};
GRANT SELECT, INSERT, UPDATE, DELETE ON {s}.events, {s}.runs, {s}.blobs TO {role};
GRANT EXECUTE ON FUNCTION {s}.runs_that_say(text) TO {role};
"""

_WHICH = "tenant = %(tenant)s AND scope = %(scope)s AND run_id = %(run_id)s"
#: Every scope that begins with this one.
_WITHIN = "tenant = %(tenant)s AND scope[1:cardinality(%(scope)s::text[])] = %(scope)s"

#: In the order they were recorded; one written before the connection was lost is not written again.
_ADD = """
INSERT INTO {s}.events (id, tenant, scope, run_id, record, words)
SELECT id, %(tenant)s, %(scope)s, %(run_id)s, record, to_tsvector('simple', words)
FROM unnest(%(ids)s::uuid[], %(records)s::json[], %(words)s::text[]) WITH ORDINALITY AS new(id, record, words, place)
ORDER BY place ON CONFLICT (id) DO NOTHING
"""

#: Counted again from the run's records, not added to: a batch written twice, or by two servers, cannot count twice.
_COUNT = f"""
WITH run AS MATERIALIZED (
    SELECT seq, record->>'trajectory_id' AS agent, record->'event' AS event, record#>'{{{{extension,data}}}}' AS about
    FROM (SELECT seq, record::jsonb FROM {{s}}.events WHERE {_WHICH}) AS kept),
segments AS (SELECT * FROM run WHERE about ? 'started'),
root AS (SELECT seq, event->'trajectory' AS told FROM run
         WHERE agent = (SELECT agent FROM segments ORDER BY seq LIMIT 1) AND event ? 'trajectory')
INSERT INTO {{s}}.runs (tenant, scope, run_id, agent, status, error, started, updated, models, model_calls, tool_calls,
                      errors, input_tokens, output_tokens, cost_usd, cross_tenant_use, passed, verdicts)
SELECT %(tenant)s, %(scope)s, %(run_id)s,
    (SELECT told#>>'{{{{agent,name}}}}' FROM root WHERE told#>'{{{{agent,name}}}}' IS NOT NULL ORDER BY seq DESC LIMIT 1),
    (SELECT told->>'status' FROM root WHERE told ? 'status' ORDER BY seq DESC LIMIT 1),
    (SELECT told#>>'{{{{error,message}}}}' FROM root WHERE told ? 'status' ORDER BY seq DESC LIMIT 1),
    min((event->>'timestamp')::timestamptz), max((event->>'timestamp')::timestamptz),
    coalesce(array_agg(DISTINCT event#>>'{{{{step,model,name}}}}') FILTER (WHERE event#>'{{{{step,model,name}}}}' IS NOT NULL), '{{{{}}}}'),
    count(*) FILTER (WHERE event#>'{{{{step,metrics}}}}' IS NOT NULL),
    coalesce(sum((SELECT count(*) FROM jsonb_array_elements(event#>'{{{{step,actions}}}}') made WHERE made->>'type' = 'tool')), 0)
        + count(*) FILTER (WHERE event->'action' ? 'arguments'),
    count(*) FILTER (WHERE event#>'{{{{step,error}}}}' IS NOT NULL OR event#>'{{{{action,errored}}}}' = 'true'),
    coalesce(sum((event#>>'{{{{step,metrics,input_tokens}}}}')::bigint), 0),
    coalesce(sum((event#>>'{{{{step,metrics,output_tokens}}}}')::bigint), 0),
    coalesce(sum((event#>>'{{{{step,metrics,cost_usd}}}}')::numeric), 0),
    coalesce((SELECT bool_and(about->'cross_tenant_use' = 'true') FROM segments), false),
    (SELECT (about#>>'{{{{verdict,passed}}}}')::boolean FROM run WHERE about#>>'{{{{verdict,passed}}}}' IS NOT NULL
     ORDER BY seq DESC LIMIT 1),
    (SELECT coalesce(array_agg(DISTINCT (about#>>'{{{{verdict,passed}}}}')::boolean), '{{{{}}}}') FROM run
     WHERE about#>>'{{{{verdict,passed}}}}' IS NOT NULL)
FROM run
ON CONFLICT (tenant, scope, run_id) DO UPDATE SET (agent, status, error, started, updated, models, model_calls, tool_calls,
    errors, input_tokens, output_tokens, cost_usd, cross_tenant_use, passed, verdicts) = (EXCLUDED.agent, EXCLUDED.status, EXCLUDED.error,
    EXCLUDED.started, EXCLUDED.updated, EXCLUDED.models, EXCLUDED.model_calls, EXCLUDED.tool_calls, EXCLUDED.errors,
    EXCLUDED.input_tokens, EXCLUDED.output_tokens, EXCLUDED.cost_usd, EXCLUDED.cross_tenant_use, EXCLUDED.passed,
    EXCLUDED.verdicts)
"""


@dataclass(frozen=True, slots=True)
class RunSummary:
    """What one run came to. Counts and cost are of the whole run, its workers and nested agents included."""

    scope: tuple[str, ...]
    run_id: str
    agent: str | None
    #: ATIF's word for how it stands: `running`, `completed`, `failed`, `cancelled`, or the harness's for a stop.
    status: str | None
    error: str | None
    started: datetime
    updated: datetime
    models: list[str]
    model_calls: int
    tool_calls: int
    errors: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    #: Whether every part of it may be used for anyone but its tenant.
    cross_tenant_use: bool
    #: The last verdict on it (`record_verdict`). **`None` is unknown**: nobody has said.
    passed: bool | None


@dataclass(frozen=True, slots=True)
class _Item:
    """One thing to write: a record, or with a `digest`, an image or a long text."""

    run: _Run
    data: Any
    size: int
    words: str = ""
    digest: str = ""
    #: Whether the run's row may change with it.
    counts: bool = False
    id: uuid.UUID = field(default_factory=uuid.uuid4)


def _words(record: dict[str, Any]) -> str:
    """The text of a record that a search looks in: what was said, asked of a tool and answered."""
    event = record.get("event") or {}
    step, action = event.get("step") or {}, event.get("action") or {}
    actions = [*step.get("actions", ()), action]
    parts = [*step.get("content", ()), *(part for one in actions for part in one.get("output", ()))]
    said = [part["text"] for part in parts if part.get("text")]
    said += [f"{one.get('name', '')} {json.dumps(one.get('arguments', ''), ensure_ascii=False)}" for one in actions if one]
    return "\n".join(said)[:_SEARCHED]


class PostgresTrajectories:
    """A `TrajectoryStore` in PostgreSQL (the `rag-wright[postgres]` extra), shared by every server that names it.

    `url` is a libpq connection string for an ordinary role that may read and write the tables of `schema`. `blobs` is
    another store for the images and long texts, such as `FileTrajectories` or a product's own over object storage; with
    none they are in the database.
    """

    def __init__(self, url: str, *, schema: str = "rag_wright_trajectories", blobs: TrajectoryStore | None = None,
                 batch_s: float = 0.25, give_up_s: float = 30.0) -> None:
        self._url, self._schema, self._blobs = url, schema, blobs
        self._batch_s, self._give_up_s = batch_s, give_up_s
        self._changed = threading.Condition()
        self._queue: deque[_Item] = deque()
        self._size = 0
        #: How much of each run is yet to be written, and the runs given up.
        self._waiting: Counter[_Run] = Counter()
        self._lost: set[_Run] = set()
        self._hurry = threading.Event()
        self._writer: threading.Thread | None = None
        self._down_until = 0.0
        self._role_checked = False

    def setup(self, *, role: str | None = None) -> None:
        """Create the schema and its tables, if they are not there, and give `role`, the one the product connects as, what
        it needs of them. Run it when deploying, on a store whose `url` names a role that may create a schema."""
        with self._connect(checked=False) as connection, connection.transaction():
            connection.execute(self._sql(_SCHEMA))
            for table in ("events", "runs", "blobs"):
                connection.execute(self._sql(_KEPT_APART, table))
            connection.execute(self._sql(_SEARCH))
            if role is not None:
                connection.execute(self._sql(_FOR_THE_PRODUCT, role=role))

    # --- the store ---

    def read(self, scope: tuple[str, ...], run_id: str) -> list[dict[str, Any]]:
        run = validate_run(scope, run_id)
        self._written(lambda held: held == run)
        with self._changed:
            self._lost.discard(run)  # a new segment: it goes on from what there is
        return [record for record, in self._ask(scope, f"SELECT record FROM {{s}}.events WHERE {_WHICH} ORDER BY seq",
                                                run_id=run_id)]

    def append(self, scope: tuple[str, ...], run_id: str, record: dict[str, Any]) -> None:
        text = json.dumps(record, ensure_ascii=False)
        # How an agent stands, and not that one began: a program may ask a model a thousand things, each a trajectory.
        counts = record["type"] == "extension" or "status" in (record.get("event", {}).get("trajectory") or {})
        self._hold(_Item(validate_run(scope, run_id), text, len(text.encode()), words=_words(record),
                         counts=counts))

    def keep(self, scope: tuple[str, ...], run_id: str, digest: str, data: bytes) -> str:
        if self._blobs is not None:
            return self._blobs.keep(scope, run_id, digest, data)
        uri = blob_uri(digest)
        self._hold(_Item(validate_run(scope, run_id), data, len(data), digest=digest))
        return uri

    def kept(self, scope: tuple[str, ...], run_id: str, digest: str) -> bytes:
        if self._blobs is not None:
            return self._blobs.kept(scope, run_id, digest)
        run = validate_run(scope, run_id)
        self._written(lambda held: held == run)
        found = self._ask(scope, f"SELECT data FROM {{s}}.blobs WHERE {_WHICH} AND digest = %(digest)s", run_id=run_id,
                          digest=digest)
        if not found:
            raise KeyError(digest)
        return bytes(found[0][0])

    def flush(self, scope: tuple[str, ...], run_id: str) -> None:
        run = validate_run(scope, run_id)
        self._written(lambda held: held == run)
        with self._changed:
            self._refuse_if_lost(run)

    def delete(self, scope: tuple[str, ...], run_id: str | None = None) -> None:
        validate_run(scope, run_id)
        self._written(lambda held: held[0][:len(scope)] == scope and run_id in (None, held[1]))
        which = _WITHIN if run_id is None else _WHICH
        with self._session(scope) as connection:
            for table in ("events", "runs", "blobs"):
                connection.execute(self._sql(f"DELETE FROM {{s}}.{{t}} WHERE {which}", table), self._about(scope, run_id))
        if self._blobs is not None:
            self._blobs.delete(scope, run_id)

    # --- finding runs ---

    def runs(self, scope: tuple[str, ...], *, status: str | None = None, model: str | None = None,
             text: str | None = None, passed: bool | None = None, since: datetime | None = None,
             until: datetime | None = None, limit: int = 100) -> list[RunSummary]:
        """The runs of `scope` and of the narrower scopes in it, newest first, that are all of what is asked: how they
        ended, a model they used, whether they were judged to have `passed`, when they started (from `since`, before
        `until`), and words said or used in one step of them (`text`, as a web search is written: `washed linen`, `"exact words"`, `-not`)."""
        validate_run(scope)
        asked = {"status = %(status)s": status, "%(model)s = ANY (models)": model, "started >= %(since)s": since,
                 "started < %(until)s": until, "passed = %(passed)s": passed,
                 "(scope, run_id) IN (SELECT scope, run_id FROM {s}.runs_that_say(%(text)s))": text}
        where = " AND ".join([_WITHIN, *(condition for condition, value in asked.items() if value is not None)])
        columns = ", ".join(column.name for column in fields(RunSummary))
        rows = self._ask(scope, f"SELECT {columns} FROM {{s}}.runs WHERE {where} ORDER BY started DESC, run_id LIMIT %(limit)s",
                         status=status, model=model, since=since, until=until, text=text, passed=passed,
                         limit=limit)
        return [RunSummary(**{**dict(zip(columns.split(", "), row)), "scope": tuple(row[0]),
                              "cost_usd": float(row[13])}) for row in rows]

    def judged(self, scope: tuple[str, ...], *, passed: bool, limit: int) -> list[_Run]:
        validate_run(scope)
        rows = self._ask(scope, f"SELECT scope, run_id FROM {{s}}.runs WHERE {_WITHIN} AND %(passed)s = ANY (verdicts) "
                                "ORDER BY updated DESC, run_id LIMIT %(limit)s", passed=passed, limit=limit)
        return [(tuple(within), run_id) for within, run_id in rows]

    # --- the database ---

    def _sql(self, query: str, table: str = "events", *, role: str = "") -> Any:
        from psycopg import sql

        return sql.SQL(query).format(s=sql.Identifier(self._schema), t=sql.Identifier(table), role=sql.Identifier(role))

    @staticmethod
    def _about(scope: tuple[str, ...], run_id: str | None = None) -> dict[str, Any]:
        return {"tenant": scope[0], "scope": list(scope), "run_id": run_id}

    def _connect(self, *, checked: bool = True) -> Any:
        try:
            import psycopg
        except ImportError as error:
            raise ImportError("PostgresTrajectories needs the PostgreSQL driver: install rag-wright[postgres]") from error
        if time.monotonic() < self._down_until:
            raise ConnectionError("the trajectories' database did not answer a moment ago")
        try:
            # No prepared statements: a pooler between here and the server may not carry them over.
            connection = psycopg.connect(self._url, autocommit=True, prepare_threshold=None,
                                         **({} if "connect_timeout" in self._url else {"connect_timeout": _CONNECT_S}))
        except psycopg.OperationalError:
            self._down_until = time.monotonic() + _DOWN_S
            raise
        if checked and not self._role_checked:
            self._role_checked = True
            (held,) = connection.execute("SELECT row_security_active(format('%%I.events', %s::text)::regclass)",
                                         (self._schema,)).fetchone()
            if not held:
                logger.warning("the trajectories' database is used as a role its row-level security does not hold (a "
                               "superuser, or the tables' owner): connect as another, or only this store's own queries keep "
                               "the tenants apart")
        return connection

    @contextmanager
    def _session(self, scope: tuple[str, ...], connection: Any = None) -> Iterator[Any]:
        """One transaction, as this scope's tenant; on `connection`, or one of its own."""
        opened = connection or self._connect()
        try:
            with opened.transaction():
                opened.execute("SELECT set_config('ragwright.tenant', %s, true)", (scope[0],))
                yield opened
        finally:
            if connection is None:
                opened.close()

    def _ask(self, scope: tuple[str, ...], query: str, *, run_id: str | None = None, **asked: Any) -> list[tuple[Any, ...]]:
        with self._session(scope) as connection:
            return connection.execute(self._sql(query), {**self._about(scope, run_id), **asked}).fetchall()

    # --- writing, in the background ---

    def _hold(self, item: _Item) -> None:
        with self._changed:
            self._refuse_if_lost(item.run)
            if self._queue and self._size + item.size > _MOST_HELD:
                self._give_up(item.run)
                raise RuntimeError("the trajectories' database is too far behind: too much is held for it")
            self._queue.append(item)
            self._size += item.size
            self._waiting[item.run] += 1
            if self._writer is None or not self._writer.is_alive():
                if self._writer is None:
                    atexit.register(self._last_words)
                self._writer = threading.Thread(target=self._write_all, name="trajectories", daemon=True)
                self._writer.start()
            self._changed.notify_all()

    def _refuse_if_lost(self, run: _Run) -> None:
        if run in self._lost:
            raise RuntimeError(f"run {run[1]!r} could not be written to its database, so its record ends here")

    def _written(self, mine: Callable[[_Run], bool]) -> None:
        """Wait until what is held of these runs is written, or given up."""
        with self._changed:
            if not any(map(mine, self._waiting)):
                return
            self._hurry.set()
            if not self._changed.wait_for(lambda: not any(map(mine, self._waiting)), _FLUSH_S):
                raise TimeoutError(f"the trajectories' database took longer than {_FLUSH_S:g} s")

    def _last_words(self) -> None:
        try:
            self._written(lambda _run: True)
        except TimeoutError:
            logger.warning("the process ended with trajectories not yet written")

    def _write_all(self) -> None:
        connection = None
        while True:
            with self._changed:
                self._changed.wait_for(lambda: self._queue)
            self._hurry.wait(self._batch_s)  # for more to write together, unless someone waits
            with self._changed:
                self._hurry.clear()
                batch, size = [], 0
                for item in self._queue:
                    if batch and size + item.size > _BATCH:
                        self._hurry.set()
                        break
                    batch.append(item)
                    size += item.size
            deadline = time.monotonic() + self._give_up_s
            for run, items in groupby(sorted(batch, key=lambda item: item.run), key=lambda item: item.run):
                connection = self._write_run(connection, run, list(items), deadline)
            with self._changed:
                self._done(set(map(id, batch)))

    def _write_run(self, connection: Any, run: _Run, items: list[_Item], deadline: float) -> Any:
        """Write one run's items in one transaction, trying again while the database is away; the connection to go on
        with."""
        import psycopg

        pause = 0.05
        while True:
            try:
                connection = connection or self._connect()
                self._write(connection, run, items)
                return connection
            except (psycopg.OperationalError, psycopg.InterfaceError, ConnectionError) as error:
                failed = error
                if connection is not None:
                    connection.close()
                    connection = None
                if time.monotonic() + pause < deadline:
                    time.sleep(pause)
                    pause = min(pause * 2, 2.0)
                    continue
            except Exception as error:  # the database is there, and refuses this: again would not help
                failed = error
            logger.warning("harness_trajectory_not_written: run %s", run[1], exc_info=failed)
            with self._changed:
                self._give_up(run)
            return connection

    def _write(self, connection: Any, run: _Run, items: list[_Item]) -> None:
        scope, run_id = run
        about = self._about(scope, run_id)
        records = [item for item in items if not item.digest]
        with self._session(scope, connection):
            for item in items:
                if item.digest:
                    connection.execute(self._sql(
                        "INSERT INTO {s}.blobs (tenant, scope, run_id, digest, data) VALUES (%(tenant)s, %(scope)s, "
                        "%(run_id)s, %(digest)s, %(data)s) ON CONFLICT DO NOTHING"),
                        {**about, "digest": item.digest, "data": item.data})
            if records:
                connection.execute(self._sql(_ADD), {**about, "ids": [item.id for item in records], "records": [
                    item.data for item in records], "words": [item.words for item in records]})
            if any(item.counts for item in records):
                connection.execute(self._sql(_COUNT), about)

    def _done(self, items: set[int]) -> None:
        """Take these off what is held (by `id`), and tell whoever waits. With the lock."""
        left: deque[_Item] = deque()
        for item in self._queue:
            if id(item) not in items:
                left.append(item)
                continue
            self._size -= item.size
            self._waiting[item.run] -= 1
            if not self._waiting[item.run]:
                del self._waiting[item.run]
        self._queue = left
        self._changed.notify_all()

    def _give_up(self, run: _Run) -> None:
        self._lost.add(run)
        self._done({id(item) for item in self._queue if item.run == run})
