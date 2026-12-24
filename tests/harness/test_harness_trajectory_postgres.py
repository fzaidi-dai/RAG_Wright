"""AT-3b: runs kept in PostgreSQL (docs/specs/atif/plan.md).

Opt-in (`-m postgres`): a local server at `RAG_TEST_POSTGRES_URL`, by default 127.0.0.1:5544 with a superuser `postgres`
and no password, for instance

    docker run -d --rm -p 127.0.0.1:5544:5432 -e POSTGRES_HOST_AUTH_METHOD=trust postgres:18

Each test has a schema and a role of its own, both dropped after it.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import atif
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool

from rag_wright.harness import (FileTrajectories, PostgresTrajectories, RunVerdict, check_trajectory_store,
                                export_trajectory, record_verdict, register_trajectory_store, trajectories, verdicts_on)
from tests.harness.fabric import FabricContext, _a_context
from tests.harness.precedents import _call
from tests.harness.test_harness_trajectories import _all
from tests.harness.test_harness_trajectory_store import PNG

URL = os.environ.get("RAG_TEST_POSTGRES_URL", "postgresql://postgres@127.0.0.1:5544/postgres")
NOWHERE = "postgresql://nobody@127.0.0.1:1/none"
SCOPE = _a_context().scope


@dataclasses.dataclass
class Database:
    url: str
    schema: str
    admin: Any

    def store(self, **options: Any) -> PostgresTrajectories:
        """The product's store, as one more server would open it."""
        return PostgresTrajectories(self.url, schema=self.schema, **options)

    def ask(self, query: str, *, tenant: str | None = None) -> list[tuple[Any, ...]]:
        """A query written by hand, as the product's own role."""
        import psycopg

        with psycopg.connect(self.url) as connection:
            connection.execute(f'SET search_path = "{self.schema}"')
            if tenant is not None:
                connection.execute("SELECT set_config('ragwright.tenant', %s, true)", (tenant,))
            return connection.execute(query).fetchall()


@pytest.fixture
def database() -> Iterator[Database]:
    import psycopg
    from psycopg.conninfo import make_conninfo

    name = f"rw_test_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute(f"CREATE ROLE {name} LOGIN")
        PostgresTrajectories(URL, schema=name).setup()
        PostgresTrajectories(URL, schema=name).setup(role=name)  # again changes nothing
        try:
            yield Database(make_conninfo(URL, user=name), name, admin)
        finally:
            register_trajectory_store(None)
            admin.execute(f"DROP SCHEMA {name} CASCADE; DROP OWNED BY {name}; DROP ROLE {name}")


def _run(store: Any, context: Any = None, run_id: str = "one", said: str = "Match poplin.", **ended: Any) -> None:
    """One short run, written by the recorder."""
    from tests.harness.test_harness_trajectories import _told

    register_trajectory_store(store)
    recorder = trajectories.recorder_for(context or _a_context(), run_id, agent="matcher")
    turn = uuid.uuid4().hex
    _told(recorder, [HumanMessage(said, id=f"h{turn}")], AIMessage("Done.", id=f"a{turn}", usage_metadata={
        "input_tokens": 100, "output_tokens": 20, "total_tokens": 120}))
    recorder.close(ended.pop("status", "completed"), **ended)
    recorder.flush()


# --- the store's rules ---------------------------------------------------------------------------------------------


@pytest.mark.postgres
def test_IT_KEEPS_THE_STORES_RULES(database: Database) -> None:
    check_trajectory_store(database.store())


@pytest.mark.postgres
def test_WITH_IMAGES_KEPT_ELSEWHERE_IT_STILL_DOES(database: Database, tmp_path: Path) -> None:
    check_trajectory_store(database.store(blobs=FileTrajectories(tmp_path)))
    assert database.admin.execute(f"SELECT count(*) FROM {database.schema}.blobs").fetchone() == (0,)


@pytest.mark.postgres
def test_THE_DATABASE_ITSELF_HIDES_ONE_TENANTS_ROWS_FROM_ANOTHER(database: Database) -> None:
    store = database.store()
    for account in ("acme", "Acme", "bolt"):
        _run(store, FabricContext(account, "ss27", "resort"))
    store.keep(("acme", "ss27", "resort"), "one", "a" * 64, b"x")
    store.flush(("acme", "ss27", "resort"), "one")

    for table in ("runs", "events", "blobs"):
        count = f"SELECT count(*), min(tenant), max(tenant) FROM {table}"  # no WHERE: the query that forgets
        assert database.ask(count) == [(0, None, None)], "with no tenant named, nothing"
        rows, *whose = database.ask(count, tenant="acme")[0]
        assert rows and whose == ["acme", "acme"], table
    said = "SELECT scope[1] FROM runs_that_say('poplin')"
    assert database.ask(said) == [] and database.ask(said, tenant="acme") == [("acme",)], "nor by what they say"
    import psycopg

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        database.ask("INSERT INTO blobs (tenant, scope, run_id, digest, data) VALUES ('bolt', '{bolt}', 'x', 'd', '') "
                     "RETURNING 1", tenant="acme")


@pytest.mark.postgres
def test_A_CALL_IS_KEPT_AS_THE_MODEL_WROTE_IT(database: Database) -> None:
    record = {"type": "event", "event": {"step": {"actions": [{"arguments": {"width": 1.50, "a": 1, "colour": "é"}}]}}}
    store = database.store()
    store.append(SCOPE, "one", record)
    (back,) = store.read(SCOPE, "one")
    assert json.dumps(back) == json.dumps(record), "its arguments in the order it gave them"


@pytest.mark.postgres
def test_A_RUN_IS_FOUND_BY_ITS_LAST_VERDICT_AND_ONE_NOBODY_JUDGED_IS_NEITHER(database: Database) -> None:
    store = database.store()
    for run_id in ("good", "corrected", "scored", "unknown"):
        _run(store, run_id=run_id)
    record_verdict(SCOPE, "good", RunVerdict(passed=True, by="a test"))
    record_verdict(SCOPE, "corrected", RunVerdict(passed=True, by="a test"))
    record_verdict(SCOPE, "corrected", RunVerdict(passed=False, by="a reviewer"), store=database.store())
    record_verdict(SCOPE, "scored", RunVerdict(passed=None, by="a judge", score=0.4))

    assert {r.run_id: r.passed for r in store.runs(SCOPE)} == {
        "good": True, "corrected": False, "scored": None, "unknown": None}
    assert [r.run_id for r in store.runs(SCOPE, passed=False)] == ["corrected"]
    assert [r.run_id for r in store.runs(SCOPE, passed=True)] == ["good"]
    assert [v.by for v in verdicts_on(SCOPE, "corrected")] == ["a test", "a reviewer"]
    (run,) = store.runs(SCOPE, passed=True)
    assert (run.status, run.model_calls, run.input_tokens) == ("completed", 1, 100), "a verdict changes no count"
    with pytest.raises(LookupError):
        record_verdict(("another-tenant", *SCOPE[1:]), "good", RunVerdict(passed=False, by="a stranger"))


@pytest.mark.postgres
def test_A_ROLE_THE_DATABASE_DOES_NOT_HOLD_BACK_IS_WARNED_OF(database: Database, caplog: Any) -> None:
    list(PostgresTrajectories(URL, schema=database.schema).read(SCOPE, "one"))
    assert "row-level security" in caplog.text
    caplog.clear()
    list(database.store().read(SCOPE, "one"))
    assert "row-level security" not in caplog.text


# --- the same run as in a file -------------------------------------------------------------------------------------


def _talk(server: Any) -> None:
    """A cascade that asks a person, on one server; the answer comes to another."""
    from langgraph.checkpoint.memory import InMemorySaver

    from rag_wright.harness import Route
    from tests.harness.test_harness_patterns import MODELS, NoOperations, _always, _door, _reports, ask_the_mill

    saver = InMemorySaver()

    def door(*script: AIMessage) -> Any:
        register_trajectory_store(server())
        made = _door(Route(MODELS, default="small", choose=_always("large")), *script, tools=[ask_the_mill],
                     surface=NoOperations())
        return dataclasses.replace(made, checkpointer=saver)

    first = door(_call("ask_the_mill", {"mill": "Brightloom"}, "q1"))
    assert asyncio.run(first.ask(_a_context(), "Match.", run_id="one")).waiting_on is not None
    assert asyncio.run(door(_reports("poplin")).answer(_a_context(), "one", "Yes.")).waiting_on is None


@pytest.mark.postgres
def test_A_RUN_TWO_SERVERS_SHARED_EXPORTS_TO_THE_TRAJECTORIES_A_FILE_HOLDS(database: Database, tmp_path: Path) -> None:
    _talk(database.store)
    exported = export_trajectory(database.store(), SCOPE, "one", tmp_path / "exported")
    _talk(lambda: FileTrajectories(tmp_path / "files"))
    (file,) = (tmp_path / "files").rglob("*.atif-e.jsonl")

    def told(path: Path) -> list[Any]:
        return sorted((a["trajectory"].agent.name, str(a["trajectory"].status), str(a["trajectory"].parent_reason), [
            (s.source, [(p.type, p.text) for p in s.content], [(x.name, x.type, str(x.arguments)) for x in s.actions])
            for s in a["steps"]]) for a in _all(path))

    assert told(exported) == told(file)
    actions = [a.type for t in _all(exported) for s in t["steps"] for a in s.actions]
    assert "user_interaction" in actions


@pytest.mark.postgres
def test_AN_EXPORT_BRINGS_ITS_IMAGES_AND_REPLACES_NO_FILE(database: Database, tmp_path: Path) -> None:
    import base64

    register_trajectory_store(database.store())
    recorder = trajectories.recorder_for(_a_context(), "one", agent="matcher")
    from tests.harness.test_harness_trajectories import _told

    image = {"type": "image", "base64": base64.b64encode(PNG).decode(), "mime_type": "image/png"}
    _told(recorder, [HumanMessage([image], id="h")], AIMessage("x" * 200_000, id="a"))
    recorder.close("completed")
    recorder.flush()

    path = export_trajectory(database.store(), SCOPE, "one", tmp_path / "out")
    assert not atif.validate(path)
    (root,) = _all(path)
    assert (path.parent / root["steps"][0].content[0].source.uri).read_bytes() == PNG
    whole = root["steps"][1].content[0].modified_fields["text"].truncation.blob
    assert (path.parent / whole.uri).read_text() == "x" * 200_000
    with pytest.raises(FileExistsError):
        export_trajectory(database.store(), SCOPE, "one", tmp_path / "out")
    with pytest.raises(LookupError):
        export_trajectory(database.store(), SCOPE, "no such run", tmp_path / "other")


@pytest.mark.postgres
def test_TEXT_POSTGRESQL_CANNOT_HOLD_DOES_NOT_END_THE_RECORD(database: Database) -> None:
    _run(database.store(), said="from a PDF: \x00 and \ud800, " + "é" * 60_000 + " " + "w" * 5_000)
    assert [r.status for r in database.store().runs(SCOPE, text="PDF")] == ["completed"]


# --- finding runs, and what they came to ------------------------------------------------------------------------------


@pytest.mark.postgres
def test_EACH_RUN_HAS_ITS_TOTALS(database: Database) -> None:
    class Agreed(FabricContext):
        cross_tenant_use = True

    store = database.store()
    _run(store)
    _run(store, said="And linen?", status="failed", error=TimeoutError("no answer"))
    _run(store, Agreed(*SCOPE), run_id="two")
    _run(store, Agreed(*SCOPE), run_id="three")
    _run(store, run_id="three", said="More.")

    runs = {r.run_id: r for r in store.runs(SCOPE)}
    one = runs["one"]
    assert (one.scope, one.agent, one.status, one.model_calls) == (SCOPE, "matcher", "failed", 2)
    assert (one.input_tokens, one.output_tokens) == (200, 40) and "no answer" in one.error
    assert timedelta(0) <= one.updated - one.started < timedelta(minutes=1)
    assert (one.cross_tenant_use, runs["two"].cross_tenant_use, runs["three"].cross_tenant_use) == (False, True, False), (
        "every part of a run must have been agreed to")


@pytest.mark.postgres
def test_RUNS_ARE_FOUND_BY_WHAT_THEY_WERE(database: Database) -> None:
    store, before = database.store(), datetime.now(UTC)
    _run(store, run_id="poplin")
    _run(store, run_id="linen", said="Is there any washed LINEN, 120 gsm?", status="failed")
    _run(store, FabricContext("acme-mills", "aw27", "city"), run_id="elsewhere")
    _run(store, FabricContext("bolt", "ss27", "resort"), run_id="another tenant's", said="linen")

    def found(scope: tuple[str, ...] = SCOPE[:1], **asked: Any) -> list[str]:
        return [r.run_id for r in store.runs(scope, **asked)]

    assert found() == ["elsewhere", "linen", "poplin"], "newest first, the narrower scopes with it"
    assert found(SCOPE) == ["linen", "poplin"] and found(limit=1) == ["elsewhere"]
    assert found(status="failed") == found(text="washed linen") == ["linen"] and found(text="washed poplin") == []
    assert found(since=datetime.now(UTC)) == found(until=before) == [] and len(found(since=before)) == 3
    assert found(model="no-such-model") == []
    with pytest.raises(ValueError, match="scope"):
        store.runs(())


# --- a database that is slow, or down ---------------------------------------------------------------------------------


@pytest.mark.postgres
def test_THE_AGENT_DOES_NOT_WAIT_FOR_THE_DATABASE(database: Database) -> None:
    store = database.store()
    record = {"type": "event", "session_id": "one", "trajectory_id": "t", "event": {
        "event_id": "1", "timestamp": "2026-12-24T00:00:00Z", "step": {"source": "user", "content": []}}}
    with database.admin.transaction():
        database.admin.execute(f"LOCK TABLE {database.schema}.events IN ACCESS EXCLUSIVE MODE")
        began = time.perf_counter()
        for _ in range(500):
            store.append(SCOPE, "one", record)
        assert time.perf_counter() - began < 0.5
    assert len(list(store.read(SCOPE, "one"))) == 500, "and all of it is there once the database is"


@pytest.mark.postgres
def test_A_DROPPED_CONNECTION_LOSES_NOTHING_AND_WRITES_NOTHING_TWICE(database: Database) -> None:
    store = database.store()
    records = [{"type": "event", "session_id": "one", "trajectory_id": "t", "event": {
        "event_id": str(n), "timestamp": "2026-12-24T00:00:00Z", "step": {"source": "user", "content": []}}}
               for n in range(60)]
    for n, record in enumerate(records):
        store.append(SCOPE, "one", record)
        if n % 20 == 10:
            store.flush(SCOPE, "one")
            database.admin.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename = %s",
                                   (database.schema,))
    assert list(store.read(SCOPE, "one")) == records


def test_WITH_THE_DATABASE_DOWN_THE_RUN_GOES_ON_AND_SOON_STOPS_ASKING() -> None:
    from rag_wright.harness import Route
    from tests.harness.test_harness_patterns import MODELS, _always, _ask, _door, _reports

    register_trajectory_store(PostgresTrajectories(NOWHERE))
    try:
        for _ in range(2):
            run, _spent = _ask(_door(Route(MODELS, default="small", choose=_always("large")), _reports("poplin")))
            assert run.state["structured_response"].swatches == ["poplin"]
    finally:
        register_trajectory_store(None)


def test_WHILE_IT_IS_DOWN_A_RUN_IS_TOLD_AT_ONCE(monkeypatch: pytest.MonkeyPatch) -> None:
    """Else every run would wait out the connection's time limit before it began."""
    import psycopg

    asked: list[str] = []

    def refused(*args: Any, **kwargs: Any) -> Any:
        asked.append("connect")
        raise psycopg.OperationalError("down")

    monkeypatch.setattr(psycopg, "connect", refused)
    store = PostgresTrajectories(NOWHERE)
    for _ in range(5):
        with pytest.raises((psycopg.OperationalError, ConnectionError)):
            store.read(SCOPE, "one")
    assert len(asked) == 1


def test_WHAT_IT_CANNOT_WRITE_IT_SAYS_AND_DOES_NOT_KEEP(monkeypatch: pytest.MonkeyPatch) -> None:
    store = PostgresTrajectories(NOWHERE, give_up_s=0.1)
    store.append(SCOPE, "one", {"type": "event", "event": {}})
    deadline = time.monotonic() + 5
    with pytest.raises(RuntimeError, match="could not be written"):
        while time.monotonic() < deadline:
            store.append(SCOPE, "one", {"type": "event", "event": {}})
            time.sleep(0.05)
    assert not store._waiting, "held for a database that is not there, it would fill the memory"


# --- at the size it is for ----------------------------------------------------------------------------------------------


@pytest.mark.postgres
def test_A_SEARCH_OVER_MANY_RUNS_USES_ITS_INDEXES(database: Database) -> None:
    schema = database.schema
    database.admin.execute(f"""
        INSERT INTO {schema}.runs (tenant, scope, run_id, status, started, updated)
        SELECT 't' || n % 2, ARRAY['t' || n % 2, 's'], 'r' || n, 'completed', now() - n * interval '1 minute', now()
        FROM generate_series(1, 20000) n;
        INSERT INTO {schema}.events (id, tenant, scope, run_id, record, words)
        SELECT gen_random_uuid(), 't' || n % 2, ARRAY['t' || n % 2, 's'], 'r' || n, '{{}}',
               to_tsvector('simple', 'word' || n || ' common')
        FROM generate_series(1, 20000) n;
        """)
    database.admin.execute(f"VACUUM ANALYZE {schema}.events")  # as the server does by itself, a while after
    store = database.store()
    assert [r.run_id for r in store.runs(("t1",), text="word10007")] == ["r10007"]
    assert store.runs(("t1",), text="word10008") == [], "another tenant's word"
    assert len(store.runs(("t1",), limit=20)) == 20
    used = f"SELECT idx_scan FROM pg_stat_user_indexes WHERE schemaname = '{schema}' AND indexrelname = 'events_words'"
    deadline = time.monotonic() + 10
    while database.admin.execute(used).fetchone() == (0,):  # the server counts a moment later
        assert time.monotonic() < deadline, "the search read every record"
        time.sleep(0.2)
    plan = json.dumps(database.ask("EXPLAIN (FORMAT JSON) SELECT record FROM events WHERE tenant = 't1' AND "
                                   "scope = ARRAY['t1', 's'] AND run_id = 'r7' ORDER BY seq", tenant="t1"))
    assert "Seq Scan" not in plan, plan


@pytest.mark.model
@pytest.mark.postgres
def test_A_LIVE_RUNS_ROW_IS_WHAT_THE_METER_COUNTED(database: Database, tmp_path: Path) -> None:
    """A two-member cascade on the engine's default model (about 6 calls)."""
    from rag_wright.api import measure_usage
    from rag_wright.harness import AgentDoor, Cascade
    from rag_wright.models.profiles import ModelRole, model_for
    from tests.harness.fabric import _fabric, _resources, _settings
    from tests.harness.test_harness_patterns import NoOperations, _matcher

    @tool
    def ask_the_mill(mill: str) -> str:
        """Ask a mill what poplin it has."""
        return f"{mill} has 40 rolls of cotton poplin at 120 gsm, swatch id sw-17."

    model = model_for(ModelRole.GENERAL)
    twice = Cascade({"first": model, "second": model}, repeat_safe=True,
                    check=lambda checked: "a second agent must confirm it" if checked.member == "first" else None)
    definition = dataclasses.replace(_fabric(), surface=NoOperations(), workers=(_matcher(twice, [ask_the_mill]),),
                                     routing=None, repeatable=frozenset(), question_argument={}, model_id_for=lambda _: model)
    door = AgentDoor(definition=definition, settings=_settings(), resources_for=lambda _context: _resources(),
                     entry="orchestrator")
    register_trajectory_store(database.store())
    with measure_usage() as used:
        asyncio.run(door.ask(_a_context(), "Have the matcher ask the mill Brightloom, with ask_the_mill, "
                             "what poplin it has, and tell me.", run_id="live"))

    other_server = database.store()
    (run,) = other_server.runs(SCOPE, text="poplin")
    print("CHECKED", run, used.calls, used.cost_usd)
    assert (run.run_id, run.status, run.model_calls) == ("live", "completed", used.calls) and run.tool_calls >= 1
    assert run.cost_usd == pytest.approx(used.cost_usd) and run.cost_usd > 0 and run.models
    assert len(_all(export_trajectory(other_server, SCOPE, "live", tmp_path))) >= 3
