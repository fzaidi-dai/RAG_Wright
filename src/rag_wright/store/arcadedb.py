"""The ArcadeDB implementation of the store seam (T13, FR-S.1, FR-S.5).

One multi-model database holds both the hybrid retrieval index (the `Chunk` vertex type, carrying
the dense summary vector and the sparse full-text vector) and the knowledge graph (the `Entity`
vertex type), so a chunk and its extracted entities share one store and one `chunk_id` with no
cross-store join (FR-S.1). The hybrid index has two legs: a dense `LSM_VECTOR` (HNSW) index over the
summary vector and a sparse `LSM_SPARSE_VECTOR` index over the full-text vector.

Grounded against `arcadedb_python` 0.4.0 (`SyncClient`, `DatabaseDao`) and the live ArcadeDB
26.7.2 server: the sparse index requires the sparse vector stored as two parallel arrays,
`sparse_indices` (ARRAY_OF_INTEGERS) and `sparse_weights` (ARRAY_OF_FLOATS), not a single map, so
T3's `sparse_vector: dict[int, float]` is decomposed at the store boundary (T20 writes it). ArcadeDB
rejects `CREATE ... IF NOT EXISTS` in this dialect position, so idempotency is by schema
introspection: create only what is absent.
"""

from __future__ import annotations

import contextvars
import json
import logging
import os
import random
import re
import threading
import time
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Iterable, Optional

import requests
from arcadedb_python import DatabaseDao, SyncClient

from rag_wright.contracts.chunk import BGE_M3_DENSE_DIM, ChunkRecord, MetadataValue
from rag_wright.corpus.canonicalize import normalize_entity_name  # issue 0030: name -> entity clustering key
from rag_wright.ontology.pack_schema import load_kg_schema  # ADR-0067 P5b: a pack's declared KG schema (generic)
from rag_wright.contracts.span import SpanRecord
from rag_wright.store.seam import NOT_NULL, Contains, GraphEdge, GraphNode, Range

if TYPE_CHECKING:
    from rag_wright.corpus.canonicalize import EntityRules

_log = logging.getLogger(__name__)

CHUNK_TYPE = "Chunk"
ENTITY_TYPE = "Entity"
REL_EDGE_TYPE = "Relationship"  # entity -> entity relationship edge (the graph's primary content)
MENTIONS_EDGE_TYPE = "Mentions"  # chunk -> entity provenance edge (FR-S.1: chunk and entities connect)

# Candidates fetched per leg before fusion. RRF reorders within this pool, so it is set well above a
# typical final `k` to give fusion (and any metadata filter) room to work; the fused list is then
# cut to `k`. Tuned at GATE-2 against the golden set if recall calls for it.
DEFAULT_CANDIDATE_POOL = 100
SCOPED_CANDIDATE_POOL = 1000  # issue 0031: a larger KNN pool when a `documents` scope filters AFTER the vector
#   legs, so a small workspace does not under-fill k (the vector functions do not pre-filter; ADR-0008)

SPAN_TYPE = "Span"  # FR-R (ADR-0025): the operative-span hybrid index; dense+sparse over the span text
FLAG_TYPE = "OntologyFlag"  # OD-13 (ADR-0163): the workspace's ontology review queue, one vertex per term
DELTA_TYPE = "OntologyDelta"  # OD-14 (ADR-0163): one applied review decision, a numbered additions delta
DOCUMENT_TYPE = "Document"  # ING-4b (ADR-0124): one node per ingested document, incl. embedded children
EMBEDDED_IN_EDGE_TYPE = "EmbeddedIn"  # ING-4b: child Document -> parent Document (position as provenance)
ATTACHED_TO_EDGE_TYPE = "AttachedTo"  # ING-4b: child Document -> the record-row Span it belongs to (+ confidence)

# Expected index names follow ArcadeDB's `Type[prop]` / `Type[p1,p2]` convention.
_DENSE_INDEX = f"{CHUNK_TYPE}[dense]"
_SPARSE_INDEX = f"{CHUNK_TYPE}[sparse_indices,sparse_weights]"
_CHUNK_ID_INDEX = f"{CHUNK_TYPE}[chunk_id]"
_ENTITY_ID_INDEX = f"{ENTITY_TYPE}[entity_id]"
_SPAN_ID_INDEX = f"{SPAN_TYPE}[span_id]"
# ING-8d: the pre-ING-8d Span field names -> the generic ones (`migrate_span_fields`; `ensure_schema` refuses the old)
_SPAN_FIELD_RENAMES = {"contract_id": "document_id", "function": "primary_tag", "functions": "tags"}
_DOCUMENT_ID_INDEX = f"{DOCUMENT_TYPE}[doc_id]"
_FLAG_KEY_INDEX = f"{FLAG_TYPE}[flag_key]"
_DELTA_VERSION_INDEX = f"{DELTA_TYPE}[version]"
_DELTA_KEY_INDEX = f"{DELTA_TYPE}[flag_key]"
_SPAN_DENSE_INDEX = f"{SPAN_TYPE}[dense]"
_SPAN_SPARSE_INDEX = f"{SPAN_TYPE}[sparse_indices,sparse_weights]"
# ADR-0067 P5b: the domain vertex UNIQUE id indexes (Clause/PropertyValue/Contract) are pack-declared
# (cbr:uniqueIndexOn) and built by the generic ensure_schema loop, not hardcoded here.


# ArcadeDB answers concurrent writes to the same page with a `ConcurrentModificationException` and asks the client to
# retry; the failed command or transaction is rolled back whole, so a bounded retry with jittered backoff is safe
# (found by the ING-5 doc audit: unretried, concurrent ingestion silently lost spans and records).
# RuleWright (2026-10-31): the budget is the store's (`StoreConfig.conflict_attempts` / `conflict_backoff_cap_s`, else
# `ARCADEDB_CONFLICT_ATTEMPTS` / `ARCADEDB_CONFLICT_BACKOFF_CAP_S`, else these defaults). Measured live with clause-shaped
# transactions over shared value nodes: 10 attempts capped at 0.5 s (about 2 s of waiting) lost 38 of 2,400 at 4 and 8
# writers; 20 capped at 2 s lost none, at the same wall-clock (it waits only while a write conflicts).
_CONFLICT_RETRIES = 20
_CONFLICT_BACKOFF_CAP_S = 2.0


@dataclass(frozen=True)
class _ConflictBudget:
    attempts: int = _CONFLICT_RETRIES
    cap_s: float = _CONFLICT_BACKOFF_CAP_S
    # Two writers UPSERTing the same NEW key: the loser gets a duplicate key on the unique index, not a page conflict.
    # Retried only where every node write is an UPSERT (the retry then finds the winner's record), never for a
    # genuine duplicate.
    duplicate_key: bool = False


# PS-49 (TexWright, 2026-10-17): the client logs every error response at ERROR before raising, so a conflict the retry
# absorbs printed exactly like a failure. While a retry is handling the call, that line is dropped; the retry says
# itself what happened (INFO when the write landed after retrying, ERROR when it gave up).
_RETRYING: contextvars.ContextVar[Optional[_ConflictBudget]] = contextvars.ContextVar("arcadedb_retrying", default=None)


class _RetriedConflictFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        budget = _RETRYING.get()
        return not (budget and _is_retryable_conflict(Exception(record.getMessage()),
                                                      duplicate_key=budget.duplicate_key))


logging.getLogger("arcadedb_python.api.sync").addFilter(_RetriedConflictFilter())


def _is_retryable_conflict(exc: BaseException, *, duplicate_key: bool = False) -> bool:
    msg = str(exc)
    return ("ConcurrentModificationException" in msg or "Concurrent modification on page" in msg
            or "concurrent change to the same record" in msg  # 26.10+: a per-record rebase that failed (PS-67)
            or (duplicate_key and ("DuplicatedKeyException" in msg or "Found duplicate key" in msg)))


def _retry_on_conflict(fn, *args, budget: _ConflictBudget = _ConflictBudget(), **kwargs):
    token = _RETRYING.set(budget)
    try:
        for attempt in range(budget.attempts):
            try:
                result = fn(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001 - only the retryable conflict is retried; anything else re-raises
                if not _is_retryable_conflict(exc, duplicate_key=budget.duplicate_key):
                    raise
                if attempt == budget.attempts - 1:
                    _log.error("ArcadeDB write conflict: gave up after %d attempts: %s", budget.attempts, exc)
                    raise
                time.sleep(min(budget.cap_s, 0.01 * 2 ** attempt) + random.uniform(0, 0.01))
            else:
                if attempt:
                    _log.info("ArcadeDB write conflict retried %d times; the write landed", attempt)
                return result
    finally:
        _RETRYING.reset(token)


def _sql_str(value: str) -> str:
    """A single-quoted ArcadeDB SQL string literal (backslash, quote, and control whitespace escaped).

    ArcadeDB's SQL tokenizer rejects a raw newline / carriage-return / tab inside a string literal (a
    "token recognition error at ..."), so those are backslash-escaped alongside the quote and backslash.
    Backslash is escaped first so the escapes added afterward each carry a single backslash. Discovered
    ingesting ACORD's multi-paragraph clauses (T33): without this, every clause containing a newline
    silently dead-lettered.
    """
    return (
        "'"
        + value.replace("\\", "\\\\")
        .replace("'", "\\'")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
        + "'"
    )


def _float_array(values: Iterable[float]) -> str:
    return "[" + ",".join(repr(float(x)) for x in values) + "]"


def _str_array(values: Iterable[str]) -> str:
    return "[" + ",".join(_sql_str(v) for v in values) + "]"


def _kg_double(value: object) -> str:
    """A Python float as an ArcadeDB DOUBLE literal (PS-64): a bare `0.9523` is read as a 32-bit FLOAT, which never
    equals the stored double and stores an undeclared field at ~7 digits; the `d` suffix keeps all 64 bits."""
    return repr(float(value)) + "d"


def _kg_sql_value(value: object, declared_type: Optional[str] = None) -> str:
    """Serialize a scalar for `kg_read` (DD-1a): bool/int native, a float a double literal unless the field is declared
    FLOAT (PS-64), everything else a quoted string."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value) if (declared_type or "").upper() == "FLOAT" else _kg_double(value)
    return _sql_str(str(value))


def _kg_sql_array(values: list, declared_type: Optional[str] = None) -> str:
    return "[" + ",".join(_kg_sql_value(v, declared_type) for v in values) + "]"


def _kg_sql(value: object) -> str:
    """Type-driven serialization for `kg_write` EDGE props + undeclared fields: None->null, scalars native/quoted,
    list/tuple -> a nested array literal."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return _kg_double(value)  # PS-64
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_kg_sql(v) for v in value) + "]"
    return _sql_str(str(value))


# PS-53 (TexWright, 2026-10-21): filter VALUES were always escaped, but type and field NAMES went into the SQL raw, so a
# caller-chosen field was injection (`where={"1=1 OR id": NOT_NULL}` returned every row). Every name a KG call puts into
# SQL is checked here first; one that is not an identifier raises before any statement is built. A name is checked,
# not quoted: the grammar is what every real caller uses, and a refusal says what was wrong.
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_RECORD_ATTRS = frozenset({"@rid", "@type", "@in", "@out"})  # ArcadeDB's record attributes, readable like fields
_FIELD = r"(?:[A-Za-z_][A-Za-z0-9_]*|@rid|@type|@in|@out)"
_ORDER_TERM = re.compile(rf"\s*{_FIELD}(?:\s+(?i:ASC|DESC))?\s*\Z")
_SELECT_EXPR = re.compile(rf"(?:(?:[cev]|inV\(\)|outV\(\))\.)?{_FIELD}\Z")  # kg_edges: start, edge, far end


def _ident(name: object, what: str = "a field name", *, record_attrs: bool = False) -> str:
    """`name` if it is an identifier (letters, digits, underscore, not starting with a digit; with `record_attrs`
    also `@rid` / `@type` / `@in` / `@out`), else `ValueError`."""
    if isinstance(name, str) and (_IDENT.match(name) or (record_attrs and name in _RECORD_ATTRS)):
        return name
    raise ValueError(f"{what} must be an identifier (letters, digits and underscores); got {name!r}")


def _kg_order_by(spec: str) -> str:
    """`field`, `field ASC|DESC`, or a comma list of them; anything else raises `ValueError`."""
    if not isinstance(spec, str) or not all(_ORDER_TERM.match(term) for term in spec.split(",")):
        raise ValueError(f"order_by must be identifier [ASC|DESC] terms, comma-separated; got {spec!r}")
    return spec


def _kg_select_expr(expr: str) -> str:
    """A `kg_edges` select expression: a field, optionally on `c.` / `e.` / `v.` / `inV().` / `outV().`."""
    if not isinstance(expr, str) or not _SELECT_EXPR.match(expr):
        raise ValueError(f"a kg_edges select expression must be an identifier, optionally prefixed by c., e., v., "
                         f"inV(). or outV(); got {expr!r}")
    return expr


def _kg_check_node(n: Any) -> None:
    _ident(n.type, "a node type")
    _ident(n.key_field, "a key field")
    for k in n.props:
        _ident(k)


def _kg_check_edge(e: Any) -> None:
    _ident(e.type, "an edge type")
    _ident(e.from_type, "a node type")
    _ident(e.to_type, "a node type")
    _ident(e.from_key_field, "a key field")
    _ident(e.to_key_field, "a key field")
    for k in e.props:
        _ident(k)


def _kg_field(name: str) -> str:
    """A checked filter field as SQL: quoted, so no field name reads as a function namespace (PS-68); a record
    attribute (`@rid`, `@type`, ...) as it is."""
    return name if name in _RECORD_ATTRS else f"`{name}`"


def _kg_where_terms(where: Optional[dict[str, object]],
                    key_range: Optional[tuple[str, object, object]] = None,
                    types: Optional[dict[str, str]] = None) -> Optional[list[str]]:
    """The shared KG filter grammar (`kg_read`, `kg_edges`, `kg_count` / `kg_delete` / `kg_update`): a scalar is
    equality, a list is membership, `NOT_NULL` is presence, a `Range` is its comparisons (ER-1), a `Contains` is a
    literal substring test (`indexOf`, not `LIKE`, whose `%` `_` `?` are wildcards; PS-54);
    `key_range=(field, lo, hi)` adds `field >= lo AND field < hi`. Returns the AND-ed terms, or None when a membership list is EMPTY (scope-to-nothing:
    the caller returns without a statement). A float is encoded by the field's declared type in `types` (PS-64); on a
    field the pack does not declare, equality and membership also match a value stored at 32 bits before PS-64. Every
    field is quoted (`` `text` ``) but a record attribute (`@rid`): ArcadeDB 26.11 reads `text.toLowerCase()` as a
    function of a module named `text` (PS-68)."""
    types = types or {}
    for field in where or {}:
        _ident(field, record_attrs=True)
    if key_range is not None:
        _ident(key_range[0])
    out: list[str] = []
    for name, value in (where or {}).items():
        field = _kg_field(name)
        if value is NOT_NULL:
            out.append(f"{field} IS NOT NULL")
        elif isinstance(value, Range):
            out += [f"{field} {op} {_kg_sql_value(bound, types.get(name))}" for op, bound in value.terms()]
        elif isinstance(value, Contains):
            text = _sql_str(value.text)
            out.append(f"{field}.indexOf({text}) >= 0" if value.case_sensitive
                       else f"{field}.toLowerCase().indexOf({text}.toLowerCase()) >= 0")
        elif isinstance(value, (list, tuple, set)):
            vals = list(value)
            if not vals:
                return None
            term = f"{field} IN {_kg_sql_array(vals, types.get(name))}"
            if name not in types and any(isinstance(v, float) for v in vals):
                term = f"({term} OR {field} IN {_kg_sql_array(vals, 'FLOAT')})"
            out.append(term)
        elif isinstance(value, float) and name not in types:
            out.append(f"({field} = {_kg_double(value)} OR {field} = {value!r})")
        else:
            out.append(f"{field} = {_kg_sql_value(value, types.get(name))}")
    if key_range is not None:
        f, lo, hi = key_range
        out += [f"{_kg_field(f)} >= {_kg_sql_value(lo, types.get(f))}",
                f"{_kg_field(f)} < {_kg_sql_value(hi, types.get(f))}"]
    return out


def _kg_changed_count(result: Any) -> int:
    """The row count an ArcadeDB UPDATE / DELETE reports (`[{"count": n}]`); 0 when it reports none."""
    if isinstance(result, list) and result and isinstance(result[0], dict):
        return int(result[0].get("count") or 0)
    return 0


def _kg_encode(value: object, declared_type: Optional[str]) -> str:
    """Encode a `kg_write` NODE prop by its PACK-DECLARED storage type (DD-1b): the declared type is what
    disambiguates a list stored as a native array (`ARRAY_OF_*`) from one stored as a JSON string (`STRING`) --
    e.g. `pages` (array) vs `bbox` (JSON string). None->null; an undeclared field falls back to type-driven."""
    if value is None:
        return "null"
    dt = (declared_type or "").upper()
    if dt == "STRING":
        return _sql_str(value if isinstance(value, str) else json.dumps(value))
    if dt in ("INTEGER", "LONG", "SHORT", "BYTE"):
        return str(int(value))
    if dt == "FLOAT":
        return repr(float(value))
    if dt in ("DOUBLE", "DECIMAL"):
        return _kg_double(value)  # PS-64: a bare decimal literal is a 32-bit FLOAT to ArcadeDB
    if dt == "BOOLEAN":
        return "true" if value else "false"
    if dt == "ARRAY_OF_INTEGERS":
        return "[" + ",".join(str(int(x)) for x in value) + "]"
    if dt == "ARRAY_OF_FLOATS":
        return _float_array(value)
    if dt == "ARRAY_OF_STRINGS":
        return _str_array(value)
    return _kg_sql(value)


def _doc_id_of(chunk_id: str) -> str:
    """The source-document id embedded in a chunk/span/clause id (issue 0031). The id scheme is
    `<source_doc_id>:<index>:<hash>` and `source_doc_id` is delimiter-safe (no ':', enforced by `ChunkId`),
    so the document id is exactly the prefix before the first ':'. Empty in -> empty out."""
    return (chunk_id or "").split(":", 1)[0]


def _edge_provenance_assignments(chunk_id: str) -> str:
    """The `SET` fragment writing an edge's provenance `chunk_id` and its DERIVED `source_doc_id` as ONE
    matched pair from a SINGLE source (issue 0031 ask #2). `source_doc_id` is a denormalization of `chunk_id`
    for index-backed scoping; keeping the derivation in this one place is what makes the two impossible to
    drift. A drifted pair (a `source_doc_id` disagreeing with its `chunk_id`) is an INVISIBLE cross-matter
    leak -- the scoping filter would silently admit an out-of-scope edge -- so every edge writer MUST emit the
    pair through here, never assign the two fields independently."""
    return f"chunk_id = {_sql_str(chunk_id)}, source_doc_id = {_sql_str(_doc_id_of(chunk_id))}"


def _sql_literal(value: MetadataValue) -> str:
    """A SQL literal for a filterable metadata scalar (bool checked before int: `bool` subclasses `int`)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    return _sql_str(str(value))


class _PooledClient(SyncClient):
    """`SyncClient` over keep-alive connections, one `requests.Session` per thread (PS-59).

    `SyncClient.post` / `get` call the bare `requests.post` / `requests.get`, so every request opens and closes a TCP
    connection. Measured live during PS-57, 8 concurrent writers against Docker Desktop on macOS lost about two thirds
    of their writes to `RemoteDisconnected`, and none with one keep-alive session per thread. Per thread because a
    `Session` is not documented as thread-safe and the store is called from `asyncio.to_thread` workers. The two
    methods are the library's own with the session in place of the module call (arcadedb_python 0.4.0); ArcadeDB
    keeps a transaction in the `arcadedb-session-id` header and sets no cookies, so a session carries nothing else."""

    def __init__(self, host: str, port: str, protocol: str = "http", **kwargs):
        self._local = threading.local()
        self._sessions: list[requests.Session] = []
        self._sessions_lock = threading.Lock()
        super().__init__(host, port, protocol, **kwargs)  # its login check already posts through `_session`

    def _session(self) -> requests.Session:
        session = getattr(self._local, "session", None)
        if session is None:
            session = self._local.session = requests.Session()
            with self._sessions_lock:
                self._sessions.append(session)
        return session

    def post(self, endpoint: str, payload: dict, return_headers: bool = False, extra_headers: dict = {}):
        response = self._session().post(self._get_endpoint(endpoint), data=json.dumps(payload),
                                        headers={**self.headers, **extra_headers},
                                        auth=(self.username, self.password))
        query = payload.get("command") if isinstance(payload, dict) else None
        return self.subhandler(response, return_headers=return_headers, query=query)

    def get(self, endpoint: str, return_headers: bool = False, extra_headers: dict = {}):
        response = self._session().get(self._get_endpoint(endpoint), auth=(self.username, self.password),
                                       headers=extra_headers)
        return self.subhandler(response, return_headers=return_headers)

    def close(self) -> None:
        """Close every thread's session. A thread that calls again afterwards opens a new one."""
        with self._sessions_lock:
            sessions, self._sessions = self._sessions, []
            self._local = threading.local()
        for session in sessions:
            session.close()


class ArcadeDBStore:
    """The default store: schema management over a single ArcadeDB database."""

    _conflicts = _ConflictBudget()  # the default write-conflict budget; `__init__` resolves the configured one

    def __init__(self, client: SyncClient, database: str, *, pack_ttl: str | None = None,
                 conflict_attempts: int | None = None, conflict_backoff_cap_s: float | None = None) -> None:
        self._client = client
        self._database = database
        self._db = DatabaseDao(client, database)
        # RuleWright (2026-10-31): the write-conflict retry budget (argument, else environment, else the default)
        attempts = conflict_attempts or int(os.getenv("ARCADEDB_CONFLICT_ATTEMPTS") or _CONFLICT_RETRIES)
        cap_s = conflict_backoff_cap_s or float(os.getenv("ARCADEDB_CONFLICT_BACKOFF_CAP_S") or _CONFLICT_BACKOFF_CAP_S)
        if attempts < 1 or cap_s <= 0:
            raise ValueError(f"the conflict budget needs attempts >= 1 and a backoff cap > 0 (got {attempts}, {cap_s})")
        self._conflicts = _ConflictBudget(attempts, cap_s)
        # AC-journey / ING-8a: the DOMAIN pack `.ttl` whose KG vertex/edge types `ensure_schema` creates and whose
        # property storage types `kg_write` encodes by. `None` = NO domain pack (the neutral engine schema); a domain
        # points this at its OWN pack ("config + .ttl", no engine edit), or ensures it on use (`ensure_pack_schema`).
        self._pack_ttl = pack_ttl

    @classmethod
    def from_env(cls, *, database: str | None = None, reset: bool = False,
                 pack_ttl: str | None = None, create: bool = True, conflict_attempts: int | None = None,
                 conflict_backoff_cap_s: float | None = None) -> "ArcadeDBStore":
        """Build a store from `ARCADEDB_*` env, creating the database if absent (logged); `create=False` raises
        `LookupError` instead (PS-27), for a path where the database must already exist.

        `database` overrides `ARCADEDB_DATABASE` (used to point tests at a scratch database).
        `reset=True` drops and recreates the database first, for a clean-slate test.
        `pack_ttl` selects the domain pack schema (None = the neutral engine schema, no domain pack).
        """
        return cls.from_config(
            os.environ["ARCADEDB_HOST"], os.environ["ARCADEDB_PORT"],
            os.environ["ARCADEDB_USER"], os.environ["ARCADEDB_PASSWORD"],
            database=database or os.environ["ARCADEDB_DATABASE"],
            protocol=os.getenv("ARCADEDB_PROTOCOL", "http"),  # `https` for the Modal-hosted KG (EC-2)
            reset=reset, pack_ttl=pack_ttl, create=create, conflict_attempts=conflict_attempts,
            conflict_backoff_cap_s=conflict_backoff_cap_s)

    @classmethod
    def from_config(cls, host: str, port: str, user: str, password: str, *, database: str,
                    protocol: str = "http", reset: bool = False,
                    pack_ttl: str | None = None, create: bool = True, conflict_attempts: int | None = None,
                    conflict_backoff_cap_s: float | None = None) -> "ArcadeDBStore":
        """Build a store from EXPLICIT connection params (EP-API-1: the de-env'd twin of `from_env`, so engine
        config flows as data, not `os.environ`). Creates the database if absent, and logs that it did (a product
        provisions a new corpus this way); `create=False` raises `LookupError` naming the databases that exist,
        and creates nothing (PS-27: a wrong name otherwise yields an empty graph, silently). `reset=True` drops +
        recreates it, so it cannot be combined with `create=False`. `pack_ttl` selects the domain pack schema
        (None = the neutral engine schema, no domain pack). `conflict_attempts` / `conflict_backoff_cap_s` set the
        write-conflict retry budget (None: `ARCADEDB_CONFLICT_ATTEMPTS` / `ARCADEDB_CONFLICT_BACKOFF_CAP_S`, else 20
        attempts with waits capped at 2 s)."""
        if reset and not create:
            raise ValueError("reset=True drops and recreates the database; it cannot be combined with create=False")
        client = _PooledClient(host, port, protocol=protocol, username=user, password=password)
        if reset and DatabaseDao.exists(client, database):
            DatabaseDao.delete(client, database)
        if not DatabaseDao.exists(client, database):
            if not create:
                existing = ", ".join(sorted(DatabaseDao.list_databases(client))) or "none"
                raise LookupError(f"database {database!r} does not exist (create=False); existing: {existing}")
            DatabaseDao.create(client, database)
            _log.info("created database %r (it did not exist)", database)
        return cls(client, database, pack_ttl=pack_ttl, conflict_attempts=conflict_attempts,
                   conflict_backoff_cap_s=conflict_backoff_cap_s)

    @staticmethod
    def drop_database(host: str, port: str, user: str, password: str, *, database: str,
                      protocol: str = "http") -> bool:
        """Delete the database `database` if it exists (PS-37: `drop_workspace`). Returns whether it existed."""
        client = SyncClient(host, port, protocol=protocol, username=user, password=password)
        if not DatabaseDao.exists(client, database):
            return False
        DatabaseDao.delete(client, database)
        return True

    # --- seam surface ---------------------------------------------------------------------------

    def ensure_schema(self) -> None:
        """Create the chunk-record and graph-node types and the hybrid indexes, idempotently. ING-8d: refuses a
        `Span` type that still declares the pre-ING-8d field names, so an unmigrated KG fails loudly instead of
        returning silently-empty filters (migrate it with `migrate_span_fields`)."""
        types = self.type_names()
        if SPAN_TYPE in types and (stale := sorted(set(_SPAN_FIELD_RENAMES) & self.property_names(SPAN_TYPE))):
            raise RuntimeError(
                f"this database's {SPAN_TYPE} type still has the pre-ING-8d fields {stale}; migrate it first: "
                f"`rag_wright.api.migrate_span_fields(config, corpus={self._database!r})`")
        if CHUNK_TYPE not in types:
            self._command(f"CREATE VERTEX TYPE {CHUNK_TYPE}")
            self._command(f"CREATE PROPERTY {CHUNK_TYPE}.chunk_id STRING")
            self._command(f"CREATE PROPERTY {CHUNK_TYPE}.source_doc_id STRING")
            self._command(f"CREATE PROPERTY {CHUNK_TYPE}.dense ARRAY_OF_FLOATS")
            self._command(f"CREATE PROPERTY {CHUNK_TYPE}.sparse_indices ARRAY_OF_INTEGERS")
            self._command(f"CREATE PROPERTY {CHUNK_TYPE}.sparse_weights ARRAY_OF_FLOATS")
        if ENTITY_TYPE not in types:
            self._command(f"CREATE VERTEX TYPE {ENTITY_TYPE}")
            self._command(f"CREATE PROPERTY {ENTITY_TYPE}.entity_id STRING")  # node key (canonical id or surrogate)
            self._command(f"CREATE PROPERTY {ENTITY_TYPE}.chunk_id STRING")
            self._command(f"CREATE PROPERTY {ENTITY_TYPE}.canonical_id STRING")  # ADR-0067 P5c: the resolver's canonical id, or '' if unlinked
            self._command(f"CREATE PROPERTY {ENTITY_TYPE}.name STRING")
            self._command(f"CREATE PROPERTY {ENTITY_TYPE}.entity_type STRING")
            self._command(f"CREATE PROPERTY {ENTITY_TYPE}.confidence STRING")
        if REL_EDGE_TYPE not in types:
            self._command(f"CREATE EDGE TYPE {REL_EDGE_TYPE}")
            # issue 0031: the source-document id (derived from the edge's provenance chunk_id) so a graph
            # traversal can be scoped to a workspace's documents (`WHERE source_doc_id IN [...]`).
            self._command(f"CREATE PROPERTY {REL_EDGE_TYPE}.source_doc_id STRING")
        if MENTIONS_EDGE_TYPE not in types:
            self._command(f"CREATE EDGE TYPE {MENTIONS_EDGE_TYPE}")
        if SPAN_TYPE not in types:  # FR-R (ADR-0025): operative-span hybrid index
            self._command(f"CREATE VERTEX TYPE {SPAN_TYPE}")
            self._command(f"CREATE PROPERTY {SPAN_TYPE}.span_id STRING")
            self._command(f"CREATE PROPERTY {SPAN_TYPE}.parent_chunk_id STRING")
            self._command(f"CREATE PROPERTY {SPAN_TYPE}.span_index INTEGER")
            self._command(f"CREATE PROPERTY {SPAN_TYPE}.text STRING")
            self._command(f"CREATE PROPERTY {SPAN_TYPE}.primary_tag STRING")  # the span tagger's PRIMARY tag (ING-8d)
            self._command(f"CREATE PROPERTY {SPAN_TYPE}.tags STRING")  # ADR-0114: top-k soft tags, JSON list (ING-8d)
            self._command(f"CREATE PROPERTY {SPAN_TYPE}.dense ARRAY_OF_FLOATS")
            self._command(f"CREATE PROPERTY {SPAN_TYPE}.sparse_indices ARRAY_OF_INTEGERS")
            self._command(f"CREATE PROPERTY {SPAN_TYPE}.sparse_weights ARRAY_OF_FLOATS")
            self._command(f"CREATE PROPERTY {SPAN_TYPE}.document_id STRING")  # within-document filter (ING-8d)
            self._command(f"CREATE PROPERTY {SPAN_TYPE}.doc_start INTEGER")  # CU-B2: doc-absolute char offset
            self._command(f"CREATE PROPERTY {SPAN_TYPE}.doc_end INTEGER")  # CU-B2: exclusive (citation)
            self._command(f"CREATE PROPERTY {SPAN_TYPE}.pages ARRAY_OF_INTEGERS")  # issue 0032: source page(s)
            self._command(f"CREATE PROPERTY {SPAN_TYPE}.bbox STRING")  # issue 0032: best-effort [l,t,r,b] JSON
            self._command(f"CREATE PROPERTY {SPAN_TYPE}.terms STRING")  # OD-14: ontology term ids named, JSON list
        elif "terms" not in self.property_names(SPAN_TYPE):  # OD-14: a Span type made before it
            self._command(f"CREATE PROPERTY {SPAN_TYPE}.terms STRING")
        if DOCUMENT_TYPE not in types:  # ING-4b (ADR-0124): the generic document node + its link edges
            self._command(f"CREATE VERTEX TYPE {DOCUMENT_TYPE}")
            for prop in ("doc_id", "parent_doc_id", "filename", "media_type", "sha256"):
                self._command(f"CREATE PROPERTY {DOCUMENT_TYPE}.{prop} STRING")
        if FLAG_TYPE not in types:
            self._command(f"CREATE VERTEX TYPE {FLAG_TYPE}")
            for prop in ("flag_key", "status", "source", "kind", "label", "flag"):
                self._command(f"CREATE PROPERTY {FLAG_TYPE}.{prop} STRING")
            self._command(f"CREATE PROPERTY {FLAG_TYPE}.support INTEGER")
        if DELTA_TYPE not in types:
            self._command(f"CREATE VERTEX TYPE {DELTA_TYPE}")
            self._command(f"CREATE PROPERTY {DELTA_TYPE}.version INTEGER")
            for prop in ("flag_key", "term", "decision", "additions", "spans", "applied_at"):
                self._command(f"CREATE PROPERTY {DELTA_TYPE}.{prop} STRING")
        for edge in (EMBEDDED_IN_EDGE_TYPE, ATTACHED_TO_EDGE_TYPE):
            if edge not in types:
                self._command(f"CREATE EDGE TYPE {edge}")
        indexes = self.index_names()
        if _CHUNK_ID_INDEX not in indexes:
            self._command(f"CREATE INDEX ON {CHUNK_TYPE} (chunk_id) UNIQUE")
        if _DOCUMENT_ID_INDEX not in indexes:
            self._command(f"CREATE INDEX ON {DOCUMENT_TYPE} (doc_id) UNIQUE")
        if _FLAG_KEY_INDEX not in indexes:
            self._command(f"CREATE INDEX ON {FLAG_TYPE} (flag_key) UNIQUE")
        if _DELTA_VERSION_INDEX not in indexes:
            self._command(f"CREATE INDEX ON {DELTA_TYPE} (version) UNIQUE")
        if _DELTA_KEY_INDEX not in indexes:  # a delta is written by its entry's key; two at one version fail loudly
            self._command(f"CREATE INDEX ON {DELTA_TYPE} (flag_key) UNIQUE")
        if _DENSE_INDEX not in indexes:
            self._command(
                f"CREATE INDEX ON {CHUNK_TYPE} (dense) LSM_VECTOR "
                f"METADATA {{ dimensions: {BGE_M3_DENSE_DIM}, similarity: 'COSINE' }}"
            )
        if _SPARSE_INDEX not in indexes:
            self._command(
                f"CREATE INDEX ON {CHUNK_TYPE} (sparse_indices, sparse_weights) LSM_SPARSE_VECTOR"
            )
        if _ENTITY_ID_INDEX not in indexes:
            self._command(f"CREATE INDEX ON {ENTITY_TYPE} (entity_id) UNIQUE")
        if _SPAN_ID_INDEX not in indexes:
            self._command(f"CREATE INDEX ON {SPAN_TYPE} (span_id) UNIQUE")
        if _SPAN_DENSE_INDEX not in indexes:
            self._command(
                f"CREATE INDEX ON {SPAN_TYPE} (dense) LSM_VECTOR "
                f"METADATA {{ dimensions: {BGE_M3_DENSE_DIM}, similarity: 'COSINE' }}"
            )
        if _SPAN_SPARSE_INDEX not in indexes:
            self._command(
                f"CREATE INDEX ON {SPAN_TYPE} (sparse_indices, sparse_weights) LSM_SPARSE_VECTOR"
            )
        # ING-8a: the engine default is domain-NEUTRAL -- a domain's types come only from a CONFIGURED pack
        if getattr(self, "_pack_ttl", None):
            self.ensure_pack_schema(self._pack_ttl)

    def schema_packs(self) -> list[str]:
        """ING-8a: the pack `.ttl`s this store's schema includes -- the configured pack (if any) plus every pack
        ensured on use (`ensure_pack_schema`). Empty for the neutral default."""
        configured = [self._pack_ttl] if getattr(self, "_pack_ttl", None) else []
        return list(dict.fromkeys(configured + list(getattr(self, "_ensured_packs", []))))

    def ensure_edge_types(self, names, *, types: set[str] | None = None) -> None:
        """ING-8b: create these edge types if absent (a pack's own edge vocabulary)."""
        types = self.type_names() if types is None else types
        for edge in names:
            if edge not in types:
                self._command(f"CREATE EDGE TYPE {edge}")

    def ensure_pack_schema(self, pack_ttl: str) -> None:
        """ING-8a/8b (ADR-0067 P5b): create a domain PACK's declared schema from its own `.ttl`, idempotently -- the
        vertex types, their declared properties, their unique id indexes and the structural edges
        (`ontology.pack_schema.load_kg_schema`); each is created when absent, so a pack that gains a type, a property,
        an index or an edge gets it on a database that already exists (PS-50). Nothing is altered or dropped: a
        property whose declared type differs from the pack's is logged as a warning and left as it is, a property the
        pack no longer declares stays, and a non-STRING property declared over values stored before it is logged
        (those values are not converted; a re-ingest rewrites them, and fails the write of one that does not convert). Called by `ensure_schema` for a configured pack,
        and by a pack on use (a pack may then add edge types its `.ttl` does not declare with `ensure_edge_types`)."""
        vertex_types, structural_edges = load_kg_schema(pack_ttl)
        self._ensured_packs = [*getattr(self, "_ensured_packs", []), pack_ttl]
        self._prop_types_cache = None  # re-derive the property encodings with this pack included
        types = self.type_names()
        for vt in vertex_types:
            existing: dict[str, str] = {}
            if vt.name not in types:
                self._command(f"CREATE VERTEX TYPE {vt.name}")
            else:
                existing = self._declared_property_types(vt.name)
            for pname, ptype in vt.properties:
                if pname not in existing:
                    if not self._declare_property(vt.name, pname, ptype):
                        continue
                    if vt.name in types and ptype != "STRING":
                        self._warn_unconverted_values(vt.name, pname, ptype)
                elif existing[pname] != ptype:
                    _log.warning("%s.%s is declared %s in the database but %s by the pack %s; left as it is (changing "
                                 "a declared type over stored values is a data migration)",
                                 vt.name, pname, existing[pname], ptype, pack_ttl)
        self.ensure_edge_types(sorted(structural_edges), types=types)
        indexes = self.index_names()
        for vt in vertex_types:
            if vt.unique_index and f"{vt.name}[{vt.unique_index}]" not in indexes:
                self._command(f"CREATE INDEX ON {vt.name} ({vt.unique_index}) UNIQUE")

    def type_names(self) -> set[str]:
        return {row["name"] for row in self._query("SELECT name FROM schema:types")}

    def _declared_property_types(self, type_name: str) -> dict[str, str]:
        for row in self._query("SELECT name, properties FROM schema:types"):
            if row.get("name") == type_name:
                return {prop["name"]: prop.get("type") for prop in row.get("properties", [])}
        return {}

    def _declare_property(self, type_name: str, pname: str, ptype: str) -> bool:
        """Declare `type_name.pname`; False when ArcadeDB (26.10+) refuses it over a stored value that is not a
        `ptype` (PS-67). The refusal is logged and the property left undeclared; the next `ensure_pack_schema`
        declares it once a re-ingest has rewritten the values."""
        try:
            self._command(f"CREATE PROPERTY {type_name}.{pname} {ptype}")
        except Exception as exc:  # noqa: BLE001 - only the refusal over non-conforming records is absorbed
            if "Cannot create property" not in str(exc) or "violates it" not in str(exc):
                raise
            n = self._query(f"SELECT count(*) AS n FROM {type_name} WHERE {pname} IS NOT NULL")[0]["n"]
            _log.warning("%s.%s is not declared %s: ArcadeDB refuses the declaration because some of the %d existing "
                         "record(s) holding a value hold one that is not a %s; a re-ingest rewrites them, and the "
                         "property is declared on the next ensure_pack_schema", type_name, pname, ptype, n, ptype)
            return False
        return True

    def _warn_unconverted_values(self, type_name: str, pname: str, ptype: str) -> None:
        n = self._query(f"SELECT count(*) AS n FROM {type_name} WHERE {pname} IS NOT NULL")[0]["n"]
        if n:
            _log.warning("%s.%s is now declared %s; %d existing record(s) already held a value, which is not "
                         "converted (a re-ingest rewrites them as %s; a value that is not one fails its write)",
                         type_name, pname, ptype, n, ptype)

    def property_names(self, type_name: str) -> set[str]:
        for row in self._query("SELECT name, properties FROM schema:types"):
            if row.get("name") == type_name:
                return {prop["name"] for prop in row.get("properties", [])}
        return set()

    def migrate_span_fields(self, *, batch: int = 5000, progress: Any = None) -> int:
        """ING-8d: move a pre-ING-8d `Span` type to the generic field names (`contract_id` -> `document_id`,
        `function` -> `primary_tag`, `functions` -> `tags`), in batches, then drop the old properties. Idempotent:
        returns the number of records moved (0 when already migrated). The legacy `parent_okf_path` values are left
        in place (no longer declared by the engine). `progress(done, total)` is called after each batch."""
        if SPAN_TYPE not in self.type_names():
            return 0
        props = self.property_names(SPAN_TYPE)
        for old, new in _SPAN_FIELD_RENAMES.items():
            if new not in props:
                self._command(f"CREATE PROPERTY {SPAN_TYPE}.{new} STRING")
        pending = " OR ".join(f"{old} IS NOT NULL" for old in _SPAN_FIELD_RENAMES)
        total = self._query(f"SELECT count(*) AS n FROM {SPAN_TYPE} WHERE {pending}")[0]["n"]
        sets = ", ".join(f"{new} = {old}" for old, new in _SPAN_FIELD_RENAMES.items())
        removes = ", ".join(_SPAN_FIELD_RENAMES)
        done = 0
        while done < total:
            self._command(f"UPDATE {SPAN_TYPE} SET {sets} REMOVE {removes} WHERE {pending} LIMIT {int(batch)}")
            left = self._query(f"SELECT count(*) AS n FROM {SPAN_TYPE} WHERE {pending}")[0]["n"]
            if total - left <= done:
                raise RuntimeError(f"span migration made no progress at {done}/{total}")
            done = total - left
            if progress is not None:
                progress(done, total)
        for old in sorted(set(_SPAN_FIELD_RENAMES) & self.property_names(SPAN_TYPE)):
            self._command(f"DROP PROPERTY {SPAN_TYPE}.{old}")
        return total

    def index_names(self) -> set[str]:
        return {row["name"] for row in self._query("SELECT name FROM schema:indexes")}

    def ping(self) -> bool:
        return DatabaseDao.exists(self._client, self._database)

    def close(self) -> None:
        # PS-59: release the client's keep-alive connections (a client built elsewhere may hold none)
        close = getattr(self._client, "close", None)
        if close is not None:
            close()

    # --- write-side (T20) -----------------------------------------------------------------------

    def upsert_chunk(self, record: ChunkRecord) -> None:
        """Upsert a chunk record by `chunk_id`. The sparse vector is decomposed into the two parallel
        arrays the `LSM_SPARSE_VECTOR` index binds (ADR-0007); the dense vector's length is enforced
        by the `LSM_VECTOR` index."""
        chunk_id = record.chunk_id.value
        token_ids = sorted(record.sparse_vector)  # deterministic order across the paired arrays
        dense = _float_array(record.dense_vector)
        sparse_indices = "[" + ",".join(str(i) for i in token_ids) + "]"
        sparse_weights = _float_array(record.sparse_vector[i] for i in token_ids)
        self._command(
            f"UPDATE {CHUNK_TYPE} SET"
            f" chunk_id = {_sql_str(chunk_id)},"
            f" source_doc_id = {_sql_str(record.chunk_id.source_doc_id)},"
            f" summary = {_sql_str(record.summary)},"
            f" dense = {dense},"
            f" sparse_indices = {sparse_indices},"
            f" sparse_weights = {sparse_weights},"
            f" keywords = {_str_array(record.keywords)},"
            f" entity_mentions = {_str_array(record.entity_mentions)}"
            f" UPSERT WHERE chunk_id = {_sql_str(chunk_id)}"
        )

    def get_chunk(self, chunk_id: str) -> Any:
        rows = self._query(
            f"SELECT chunk_id, source_doc_id, summary FROM {CHUNK_TYPE} "
            f"WHERE chunk_id = {_sql_str(chunk_id)}"
        )
        return rows[0] if rows else None

    # --- generic typed-node read (DD-1a, ADR-0117): the backend-agnostic primitive the domain store
    # extensions delegate to, so a domain pack never writes ArcadeDB SQL -----------------------------

    def kg_read(
        self,
        node_type: str,
        *,
        where: Optional[dict[str, object]] = None,
        fields: Optional[list[str]] = None,
        distinct: Optional[str] = None,
        order_by: Optional[str] = None,
        limit: Optional[int] = None,
        key_range: Optional[tuple[str, object, object]] = None,
    ) -> list[dict]:
        """Read typed nodes of `node_type` (see `Store.kg_read`). A list `where` value that is empty is
        scope-to-nothing -> `[]` without a query (never an invalid `IN []`). Clauses AND-ed in insertion order,
        then `key_range` (`field >= lo AND field < hi`). The filter grammar is `_kg_where_terms`, shared with the
        other KG calls, so `NOT_NULL` and `Range` work here too."""
        _ident(node_type, "a node type")
        for f in fields or ():
            _ident(f, record_attrs=True)
        if distinct:
            _ident(distinct)
        if order_by:
            _kg_order_by(order_by)
        clauses = _kg_where_terms(where, key_range, self._property_types(node_type))
        if clauses is None:
            return []
        proj = f"DISTINCT({distinct}) AS {distinct}" if distinct else (", ".join(fields) if fields else "*")
        sql = f"SELECT {proj} FROM {node_type}"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        if order_by:
            sql += f" ORDER BY {order_by}"
        if limit is not None:
            sql += f" LIMIT {int(limit)}"
        # PS-13: projecting a list field makes ArcadeDB add an `@props` type hint to each row; it is not data
        return [{k: v for k, v in row.items() if k != "@props"} for row in self._query(sql)]

    def kg_edges(
        self,
        from_type: Optional[str] = None,
        *,
        where: Optional[dict[str, object]] = None,
        key_range: Optional[tuple[str, object, object]] = None,
        direction: str = "out",
        edge_type: Optional[str] = None,
        edge_where: Optional[dict[str, object]] = None,
        target_where: Optional[dict[str, object]] = None,
        select: dict[str, str],
    ) -> list[dict]:
        """Generic edge traversal (see `Store.kg_edges`): node-start MATCH (out/in) when a start selector is
        given, else a direct edge-table scan. An empty membership anywhere scopes to nothing -> `[]`."""

        if from_type is not None:
            _ident(from_type, "a node type")
        if edge_type:
            _ident(edge_type, "an edge type")
        for alias, expr in select.items():
            _ident(alias, "a select alias")
            _kg_select_expr(expr)
        c_terms = _kg_where_terms(where, key_range, self._property_types(from_type) if from_type else None)
        e_terms, v_terms = _kg_where_terms(edge_where), _kg_where_terms(target_where)
        if c_terms is None or e_terms is None or v_terms is None:
            return []
        returns = ", ".join(f"{expr} AS {alias}" for alias, expr in select.items())

        if not (where or key_range is not None):  # --- edge-scan idiom ---
            if not edge_type:
                raise ValueError("kg_edges edge-scan needs an edge_type (no start selector given)")
            sql = f"SELECT {returns} FROM {edge_type}"
            if e_terms:
                sql += " WHERE " + " AND ".join(e_terms)
            return self._query(sql)

        # --- node-start MATCH traversal ---
        if from_type is None:
            raise ValueError("kg_edges traversal needs a from_type")
        etok = f"'{edge_type}'" if edge_type else ""
        if direction == "out":
            edge_step, far_step = f"outE({etok})", "inV()"
        elif direction == "in":
            edge_step, far_step = f"inE({etok})", "outV()"
        else:
            raise ValueError(f"kg_edges direction must be 'out' or 'in', got {direction!r}")

        def _blk(body: str, term_list: list[str]) -> str:
            return "{" + body + (f", where: ({' AND '.join(term_list)})" if term_list else "") + "}"

        c_blk = _blk(f"type: {from_type}, as: c", c_terms)
        e_blk = _blk("as: e", e_terms)
        v_blk = _blk("as: v", v_terms)
        return self._query(f"MATCH {c_blk}.{edge_step}{e_blk}.{far_step}{v_blk} RETURN {returns}")

    def kg_count(self, type_name: str, *, where: Optional[dict[str, object]] = None,
                 key_range: Optional[tuple[str, object, object]] = None) -> int:
        """Count the vertices or edges of `type_name` matching `where` / `key_range` (see `Store.kg_count`)."""
        _ident(type_name, "a type name")
        terms = _kg_where_terms(where, key_range, self._property_types(type_name))
        if terms is None:
            return 0
        rows = self._query(f"SELECT count(*) AS n FROM {type_name}" + (" WHERE " + " AND ".join(terms) if terms else ""))
        return int(rows[0]["n"]) if rows else 0

    def _type_kind(self, type_name: str) -> str:
        for row in self._query("SELECT name, type FROM schema:types"):
            if row.get("name") == type_name:
                return str(row.get("type"))
        raise ValueError(f"unknown KG type: {type_name}")

    def kg_delete(self, type_name: str, *, where: Optional[dict[str, object]] = None,
                  key_range: Optional[tuple[str, object, object]] = None) -> int:
        """Delete the vertices (with their edges) or edges of `type_name` matching `where` / `key_range` (see
        `Store.kg_delete`). Edge types delete `UNSAFE` (this dialect's edge-safety check). Returns the count."""
        _ident(type_name, "a type name")
        terms = _kg_where_terms(where, key_range, self._property_types(type_name))
        if terms is None:
            return 0
        sql = f"DELETE FROM {type_name}" + (" WHERE " + " AND ".join(terms) if terms else "")
        if self._type_kind(type_name) == "edge":
            sql += " UNSAFE"
        return _kg_changed_count(self._command(sql))

    def kg_update(self, type_name: str, *, set: dict[str, object], where: Optional[dict[str, object]] = None,
                  key_range: Optional[tuple[str, object, object]] = None) -> int:
        """Set fields on the vertices or edges of `type_name` matching `where` / `key_range`, changing only rows
        where a set field differs (see `Store.kg_update`). Values encode as `kg_write` encodes them. Returns the
        number of rows changed."""
        if not set:
            raise ValueError("kg_update needs at least one field to set")
        _ident(type_name, "a type name")
        for k in set:
            _ident(k)
        types = self._property_types(type_name)
        terms = _kg_where_terms(where, key_range, types)
        if terms is None:
            return 0
        enc = {k: _kg_encode(v, types.get(k)) for k, v in set.items()}
        differs = " OR ".join(f"{k} IS NULL OR {k} <> {v}" for k, v in enc.items())
        sql = (f"UPDATE {type_name} SET " + ", ".join(f"{k} = {v}" for k, v in enc.items())
               + " WHERE " + " AND ".join([*terms, f"({differs})"]))
        return _kg_changed_count(self._command(sql))

    def _property_types(self, type_name: str) -> dict[str, str]:
        """`{property -> declared storage type}` for a KG node type, used by `kg_write` to encode each prop. Sourced
        from the schemas of this store's packs (`schema_packs`). Cached per
        store (reset when a pack is ensured)."""
        cache = getattr(self, "_prop_types_cache", None)
        if cache is None:
            cache: dict[str, dict[str, str]] = {}
            for ttl in self.schema_packs():  # ING-8a: only the packs this store has -- none by default
                for vt in load_kg_schema(ttl)[0]:
                    cache[vt.name] = dict(vt.properties)
            self._prop_types_cache = cache
        return cache.get(type_name, {})

    def kg_write(self, nodes, edges=(), *, ensure_edges: bool = False) -> None:
        """Upsert typed `nodes` (by `key_field`) then create typed `edges`, all in one transaction (see
        `Store.kg_write`). Node props encode by the type's pack-declared storage type; edge props are type-driven.
        With `ensure_edges` (PS-63) an edge is one per (type, from node, to node): the batch keeps each one's last
        props, an existing edge has them set (reached from its indexed from node, not by scanning the edge type),
        and `CREATE EDGE ... IF NOT EXISTS` adds it only when absent."""
        nodes, edges = list(nodes), list(edges)
        for n in nodes:
            _kg_check_node(n)
        for e in edges:
            _kg_check_edge(e)
        statements: list[str] = []
        for n in nodes:
            types = self._property_types(n.type)
            sets = ", ".join(f"{k} = {_kg_encode(v, types.get(k))}" for k, v in n.props.items())
            key_sql = _kg_encode(n.props[n.key_field], types.get(n.key_field))
            statements.append(f"UPDATE {n.type} SET {sets} UPSERT WHERE {n.key_field} = {key_sql}")
        if ensure_edges:
            edges = list({(e.type, e.from_type, e.from_key_field, e.from_key, e.to_type, e.to_key_field, e.to_key): e
                          for e in edges}.values())
        for e in edges:
            props = ", ".join(f"{k} = {_kg_sql(v)}" for k, v in e.props.items())
            if ensure_edges and props:
                statements.append(
                    f"UPDATE (SELECT FROM (SELECT expand(outE('{e.type}')) FROM {e.from_type}"
                    f" WHERE {e.from_key_field} = {_kg_sql(e.from_key)})"
                    f" WHERE inV().{e.to_key_field} = {_kg_sql(e.to_key)}) SET {props}")
            stmt = (
                f"CREATE EDGE {e.type}"
                f" FROM (SELECT FROM {e.from_type} WHERE {e.from_key_field} = {_kg_sql(e.from_key)})"
                f" TO (SELECT FROM {e.to_type} WHERE {e.to_key_field} = {_kg_sql(e.to_key)})")
            if ensure_edges:
                stmt += " IF NOT EXISTS"
            if props:
                stmt += " SET " + props
            statements.append(stmt)
        if statements:
            # every node is an UPSERT, so a duplicate key here is two writers racing to create one node
            _retry_on_conflict(self._db.execute_transaction, statements,
                               budget=replace(self._conflicts, duplicate_key=True))

    def kg_ensure_edges(self, edges) -> int:
        """ING-4b (see `Store.kg_ensure_edges`): create each typed edge only if no edge of its type already joins
        the same two endpoints; an existing one has its props UPDATED in place (a re-ingest never duplicates an
        edge, and a changed link confidence lands). Endpoint keys are matched with `outV()`/`inV()` (a bare
        `out.<prop>` projects NULL on this ArcadeDB, issue 0029). Returns the number of edges created."""
        edges = list(edges)
        for e in edges:
            _kg_check_edge(e)
        created = 0
        for e in edges:
            where = (f" WHERE outV().{e.from_key_field} = {_kg_sql(e.from_key)}"
                     f" AND inV().{e.to_key_field} = {_kg_sql(e.to_key)}")
            rows = self._query(f"SELECT count(*) AS c FROM {e.type}{where}")
            props = ", ".join(f"{k} = {_kg_sql(v)}" for k, v in e.props.items())
            if rows and (rows[0].get("c") or 0) > 0:
                if props:
                    self._command(f"UPDATE {e.type} SET {props}{where}")
                continue
            stmt = (f"CREATE EDGE {e.type}"
                    f" FROM (SELECT FROM {e.from_type} WHERE {e.from_key_field} = {_kg_sql(e.from_key)})"
                    f" TO (SELECT FROM {e.to_type} WHERE {e.to_key_field} = {_kg_sql(e.to_key)})")
            self._command(stmt + (f" SET {props}" if props else ""))
            created += 1
        return created

    # --- operative-span write/search (FR-R, ADR-0025) -------------------------------------------

    def upsert_span(self, record: SpanRecord) -> None:
        """Upsert an operative-span record by `span_id` (dense + sparse over the span text). Same sparse
        decomposition into the two parallel arrays the `LSM_SPARSE_VECTOR` index binds as `upsert_chunk`."""
        token_ids = sorted(record.sparse_vector)  # deterministic order across the paired arrays
        dense = _float_array(record.dense_vector)
        sparse_indices = "[" + ",".join(str(i) for i in token_ids) + "]"
        sparse_weights = _float_array(record.sparse_vector[i] for i in token_ids)
        doc_start = "null" if record.doc_start is None else int(record.doc_start)
        doc_end = "null" if record.doc_end is None else int(record.doc_end)
        pages = "[" + ",".join(str(int(p)) for p in record.pages) + "]"  # issue 0032: source page(s)
        tags_json = _sql_str(json.dumps(list(record.tags)))  # ADR-0114: top-k soft tags (primary-first)
        bbox = "null" if record.bbox is None else _sql_str(json.dumps(list(record.bbox)))  # best-effort [l,t,r,b]
        self._command(
            f"UPDATE {SPAN_TYPE} SET"
            f" span_id = {_sql_str(record.span_id)},"
            f" parent_chunk_id = {_sql_str(record.parent_chunk_id)},"
            f" span_index = {int(record.span_index)},"
            f" text = {_sql_str(record.text)},"
            f" primary_tag = {_sql_str(record.primary_tag)},"
            f" dense = {dense},"
            f" sparse_indices = {sparse_indices},"
            f" sparse_weights = {sparse_weights},"
            f" document_id = {_sql_str(record.document_id)},"  # CU-B2: citation + within-document filter
            f" doc_start = {doc_start},"
            f" doc_end = {doc_end},"
            f" pages = {pages},"  # issue 0032 (CU-B5): source page(s) for the citation highlight
            f" tags = {tags_json},"  # ADR-0114: top-k soft tags (JSON list, primary-first)
            f" bbox = {bbox}"
            f" UPSERT WHERE span_id = {_sql_str(record.span_id)}"
        )

    def spans_by_document(self, document_id: str, primary_tags: list[str]) -> list[dict]:
        """The within-document tag filter (CU-B3; ING-8e, was `spans_by_contract`) -- every span of `document_id`
        whose `primary_tag` is in `primary_tags`, ordered by document position (empty `primary_tags` -> []).
        Returns citation-ready rows (span_id, parent pointer, text, primary_tag, doc offsets)."""
        if not primary_tags:
            return []
        return self.kg_read(SPAN_TYPE, fields=[
            "span_id", "parent_chunk_id", "span_index", "text", "primary_tag",
            "document_id", "doc_start", "doc_end", "pages", "bbox"],
            where={"document_id": document_id, "primary_tag": primary_tags}, order_by="doc_start")

    def all_spans_by_document(self, document_id: str) -> list[dict]:
        """EVERY span of one document (all tags), with its dense vector, ordered by document position (CU-C2;
        ING-8e, was `all_spans_by_contract`). For an in-document semantic fallback: one document is small (hundreds
        of spans), so ranking happens in Python -- a global ANN + document filter would miss. Returns citation-ready
        rows plus `dense`."""
        return self._query(
            f"SELECT span_id, parent_chunk_id, span_index, text, primary_tag, document_id,"
            f" doc_start, doc_end, pages, bbox, dense FROM {SPAN_TYPE}"  # issue 0032: page citation
            f" WHERE document_id = {_sql_str(document_id)} ORDER BY doc_start"
        )

    def span_hybrid_search(
        self,
        dense_query: list[float],
        sparse_query: dict[int, float],
        *,
        k: int,
        primary_tag: str | None = None,
        documents: list[str] | None = None,
    ) -> list[dict]:
        """RRF-fused dense+sparse search over the `Span` index, optionally restricted to one `primary_tag`
        (the span tagger's routing filter, FR-R) and/or a `documents` set (issue 0031: a workspace
        scope -- `Span.document_id IN [...]`, the source-document id). Mirrors `hybrid_search`; returns span_id
        + the parent pointer so the caller can follow the span back to its clause for the rerank stage.

        Issue 0031: when `documents` is given, the vector legs pull a LARGER pool (`SCOPED_CANDIDATE_POOL`)
        before the `document_id IN [...]` cut, because the KNN ranks across the whole index and only then is
        scoped -- a small workspace could otherwise under-fill `k` from the default pool. `documents=[]` is a
        valid scope-to-nothing -> no query (`[]`)."""
        if documents is not None and not documents:
            return []  # scope-to-nothing: never issue an invalid `IN []`
        leg_k = max(k, SCOPED_CANDIDATE_POOL if documents else DEFAULT_CANDIDATE_POOL)
        token_ids = sorted(sparse_query)
        sparse_indices = "[" + ",".join(str(i) for i in token_ids) + "]"
        sparse_weights = _float_array(sparse_query[i] for i in token_ids)
        dense = _float_array(dense_query)
        fused = (
            "SELECT expand(`vector.fuse`("
            f"`vector.neighbors`('{_SPAN_DENSE_INDEX}', {dense}, {leg_k}), "
            f"`vector.sparseNeighbors`('{_SPAN_SPARSE_INDEX}', {sparse_indices}, {sparse_weights}, {leg_k}), "
            "{ fusion: 'RRF' }))"
        )
        clauses = []
        if primary_tag:
            clauses.append(f"primary_tag = {_sql_str(primary_tag)}")
        if documents:
            clauses.append(f"document_id IN {_str_array(documents)}")
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        return self._query(
            f"SELECT span_id, parent_chunk_id, primary_tag FROM ({fused}){where} LIMIT {k}"
        )

    def span_dense_search(
        self,
        dense_query: list[float],
        *,
        k: int,
        documents: list[str] | None = None,
    ) -> list[dict]:
        """Issue 0041 (dense floor): PURE-DENSE nearest-neighbour search over the `Span` dense index -- the dense
        leg of `span_hybrid_search` WITHOUT the sparse leg or RRF fusion, so a strong semantic match a short
        common-token query's sparse leg would crowd out of the fused pool is still recoverable. Returns the same
        row shape as `span_hybrid_search` (span_id + parent pointer + primary_tag), in descending cosine order.
        `documents` scopes to a workspace exactly as the hybrid search does (`document_id IN [...]`, with the
        larger scoped pool before the cut); `documents=[]` is scope-to-nothing."""
        if documents is not None and not documents:
            return []
        leg_k = max(k, SCOPED_CANDIDATE_POOL if documents else DEFAULT_CANDIDATE_POOL)
        dense = _float_array(dense_query)
        neighbours = f"SELECT expand(`vector.neighbors`('{_SPAN_DENSE_INDEX}', {dense}, {leg_k}))"
        where = f" WHERE document_id IN {_str_array(documents)}" if documents else ""
        return self._query(
            f"SELECT span_id, parent_chunk_id, primary_tag FROM ({neighbours}){where} LIMIT {k}"
        )

    def warm_vector_indexes(self) -> dict[str, float]:
        """PS-67: one nearest-neighbour query per engine dense index that holds a vector, so ArcadeDB loads (or, when
        it must, builds) the index's vector graph now rather than inside a user's first search. For a deployment's
        start-up, before it serves. Returns {index name: seconds taken}; an index absent or holding no vector is
        skipped."""
        took: dict[str, float] = {}
        indexes = self.index_names()
        for type_name, index in ((CHUNK_TYPE, _DENSE_INDEX), (SPAN_TYPE, _SPAN_DENSE_INDEX)):
            if index not in indexes:
                continue
            rows = self._query(f"SELECT dense FROM {type_name} WHERE dense IS NOT NULL LIMIT 1")
            if not rows:
                continue
            start = time.perf_counter()
            self._query(f"SELECT expand(`vector.neighbors`('{index}', {_float_array(rows[0]['dense'])}, 1))")
            took[index] = time.perf_counter() - start
        return took

    def rebuild_vector_indexes(self) -> dict[str, float]:
        """PS-67: `REBUILD INDEX` each engine dense index present, once, after ArcadeDB 26.11 first opens a database
        26.7 wrote. That open rebuilds the graph by itself, and on real data the result can leave nearly every
        vector reachable only by a full scan; an explicit rebuild builds it properly. Writes wait and searches scan
        while it runs (seconds per 100k vectors), so a deployment runs it at start-up, before it serves. Returns
        {index name: seconds taken}."""
        took: dict[str, float] = {}
        indexes = self.index_names()
        for index in (_DENSE_INDEX, _SPAN_DENSE_INDEX):
            if index in indexes:
                start = time.perf_counter()
                self._command(f"REBUILD INDEX `{index}`")
                took[index] = time.perf_counter() - start
        return took

    def span_texts(self, span_ids: list[str]) -> dict[str, str]:
        """The operative-span text for each span_id (batched), for citing a retrieved span. {span_id: text}."""
        if not span_ids:
            return {}
        id_list = "[" + ",".join(_sql_str(s) for s in span_ids) + "]"
        rows = self._query(f"SELECT span_id, text FROM {SPAN_TYPE} WHERE span_id IN {id_list}")
        return {r["span_id"]: r.get("text", "") for r in rows}

    def chunk_count(self) -> int:
        rows = self._query(f"SELECT count(*) AS n FROM {CHUNK_TYPE}")
        return int(rows[0]["n"]) if rows else 0

    # --- query-side (T21) -----------------------------------------------------------------------

    def hybrid_search(
        self,
        dense_query: list[float],
        sparse_query: dict[int, float],
        *,
        k: int,
        filters: dict[str, MetadataValue] | None = None,
    ) -> list[dict]:
        """Server-side RRF fusion of the dense and sparse legs, honoring equality metadata filters.

        Grounded and proven end to end at T14: `vector.fuse` fuses a dense `vector.neighbors` leg and a
        sparse `vector.sparseNeighbors` leg with the RRF strategy; `expand` flattens the fused list into
        rows. Each leg is fetched to `DEFAULT_CANDIDATE_POOL` (or `k` if larger) so fusion and the filter
        have a real pool to work over; the fused, ranked result is then filtered and cut to `k`. Dotted
        function names are backtick-quoted. The `arcadedb-python` API does not wrap these functions
        (ADR-0007/ADR-0008), so they are issued through the grounded `query()` method.
        """
        leg_k = max(k, DEFAULT_CANDIDATE_POOL)
        token_ids = sorted(sparse_query)  # deterministic order across the paired arrays
        sparse_indices = "[" + ",".join(str(i) for i in token_ids) + "]"
        sparse_weights = _float_array(sparse_query[i] for i in token_ids)
        dense = _float_array(dense_query)
        fused = (
            "SELECT expand(`vector.fuse`("
            f"`vector.neighbors`('{_DENSE_INDEX}', {dense}, {leg_k}), "
            f"`vector.sparseNeighbors`('{_SPARSE_INDEX}', {sparse_indices}, {sparse_weights}, {leg_k}), "
            "{ fusion: 'RRF' }))"
        )
        where = ""
        if filters:
            clauses = " AND ".join(f"{col} = {_sql_literal(v)}" for col, v in filters.items())
            where = f" WHERE {clauses}"
        return self._query(f"SELECT chunk_id, source_doc_id FROM ({fused}){where} LIMIT {k}")

    # --- graph-write (T25) ----------------------------------------------------------------------

    def write_graph(self, nodes: list[GraphNode], edges: list[GraphEdge]) -> None:
        """Upsert entity nodes and create relationship edges in ONE transaction (FR-S.1). Each entity
        is connected to its source chunk by a `Mentions` edge (for chunks that exist), so a chunk and
        its extracted entities land together. Uses `execute_transaction` so a failure rolls back whole.

        Idempotent (issue 0029 / ADR-0092): re-ingesting the same document CONVERGES instead of appending.
        Nodes stay UPSERT (already idempotent). A `Mentions` edge is created only if absent on (chunk,
        entity); a `Relationship` edge only if absent on (source, target, relationship_type, chunk_id) --
        so a genuinely distinct edge from a different contract (a different provenance `chunk_id`) still
        writes, while a re-ingest of the same document adds nothing. Existence is checked with read-only
        pre-queries BEFORE the transaction; correctness no longer depends on a caller's `already_ingested`
        guard (which stays a useful whole-pipeline short-circuit)."""
        statements: list[str] = []
        for node in nodes:  # nodes first, so edge endpoints exist within the transaction
            statements.append(
                f"UPDATE {ENTITY_TYPE} SET"
                f" entity_id = {_sql_str(node.node_key)},"
                f" canonical_id = {_sql_str(node.entity_id)},"  # ADR-0067 P5c: the resolver's canonical id
                f" name = {_sql_str(node.name)},"
                f" entity_type = {_sql_str(node.entity_type)},"
                f" confidence = {_sql_str(node.confidence)},"
                f" chunk_id = {_sql_str(node.chunk_id)}"
                f" UPSERT WHERE entity_id = {_sql_str(node.node_key)}"
            )
        existing_chunks = self._existing_chunks({node.chunk_id for node in nodes})
        seen_mentions: set[tuple[str, str]] = set()  # de-dupe within this batch too (full convergence)
        for node in nodes:
            key = (node.chunk_id, node.node_key)
            if node.chunk_id in existing_chunks and key not in seen_mentions \
                    and not self._mentions_edge_exists(node.chunk_id, node.node_key):
                seen_mentions.add(key)
                statements.append(  # connect chunk -> entity (provenance edge)
                    f"CREATE EDGE {MENTIONS_EDGE_TYPE}"
                    f" FROM (SELECT FROM {CHUNK_TYPE} WHERE chunk_id = {_sql_str(node.chunk_id)})"
                    f" TO (SELECT FROM {ENTITY_TYPE} WHERE entity_id = {_sql_str(node.node_key)})"
                )
        seen_edges: set[tuple[str, str, str, str]] = set()
        for edge in edges:
            key = (edge.source_key, edge.target_key, edge.relationship_type, edge.chunk_id)
            if key in seen_edges or self._relationship_edge_exists(
                    edge.source_key, edge.target_key, edge.relationship_type, edge.chunk_id):
                continue
            seen_edges.add(key)
            statements.append(
                f"CREATE EDGE {REL_EDGE_TYPE}"
                f" FROM (SELECT FROM {ENTITY_TYPE} WHERE entity_id = {_sql_str(edge.source_key)})"
                f" TO (SELECT FROM {ENTITY_TYPE} WHERE entity_id = {_sql_str(edge.target_key)})"
                f" SET relationship_type = {_sql_str(edge.relationship_type)},"
                f" confidence = {_sql_str(edge.confidence)}, {_edge_provenance_assignments(edge.chunk_id)}"
            )
        if statements:
            # every node is an UPSERT, so a duplicate key here is two writers racing to create one node
            _retry_on_conflict(self._db.execute_transaction, statements,
                               budget=replace(self._conflicts, duplicate_key=True))

    def _mentions_edge_exists(self, chunk_id: str, node_key: str) -> bool:
        """True iff a `Mentions` edge already connects this chunk to this entity (issue 0029 idempotence).
        Endpoint properties are reached with `outV()`/`inV()`: a plain `out.<prop>`/`in.<prop>` projection
        returns NULL on this ArcadeDB (verified live), which would silently defeat the existence check."""
        rows = self._query(
            f"SELECT count(*) AS c FROM {MENTIONS_EDGE_TYPE}"
            f" WHERE outV().chunk_id = {_sql_str(chunk_id)} AND inV().entity_id = {_sql_str(node_key)}")
        return bool(rows) and (rows[0].get("c") or 0) > 0

    def _relationship_edge_exists(self, source_key: str, target_key: str, rel_type: str, chunk_id: str) -> bool:
        """True iff a `Relationship` edge already exists on (source, target, relationship_type, chunk_id)
        -- the full provenance key, so distinct edges from different contracts are not collapsed (0029).
        `outV()`/`inV()` reach the endpoint entity_ids (a bare `out.entity_id` projects NULL here)."""
        rows = self._query(
            f"SELECT count(*) AS c FROM {REL_EDGE_TYPE}"
            f" WHERE relationship_type = {_sql_str(rel_type)}"
            f" AND outV().entity_id = {_sql_str(source_key)} AND inV().entity_id = {_sql_str(target_key)}"
            f" AND chunk_id = {_sql_str(chunk_id)}")
        return bool(rows) and (rows[0].get("c") or 0) > 0

    def add_graph_edges_if_absent(self, nodes: list[GraphNode], edges: list[GraphEdge]) -> int:
        """issue 0027 BACKFILL (edge-only): add relationship edges to an ALREADY-INGESTED entity graph without
        re-writing it (named neutrally in RX-2b; its first use added `AFFILIATE_OF` edges). Creates an entity node ONLY IF ABSENT (never overwrites an existing node's name/id -- unlike
        `write_graph`'s UPSERT, so a party node keeps its resolved identity), and creates each edge ONLY IF ABSENT.
        Idempotent -- re-running adds nothing. Returns the number of edges created. The live ingest path uses
        `write_graph` unchanged."""
        for node in nodes:
            if self._query(f"SELECT entity_id FROM {ENTITY_TYPE} WHERE entity_id = {_sql_str(node.node_key)} LIMIT 1"):
                continue  # keep the existing node exactly as it is
            self._command(
                f"INSERT INTO {ENTITY_TYPE} SET entity_id = {_sql_str(node.node_key)},"
                f" canonical_id = {_sql_str(node.entity_id)}, name = {_sql_str(node.name)},"
                f" entity_type = {_sql_str(node.entity_type)}, confidence = {_sql_str(node.confidence)},"
                f" chunk_id = {_sql_str(node.chunk_id)}")
        added = 0
        for edge in edges:
            exists = self._query(  # outV()/inV(): a bare out.entity_id projects NULL on this ArcadeDB (issue 0029)
                f"SELECT count(*) AS c FROM {REL_EDGE_TYPE}"
                f" WHERE relationship_type = {_sql_str(edge.relationship_type)}"
                f" AND outV().entity_id = {_sql_str(edge.source_key)} AND inV().entity_id = {_sql_str(edge.target_key)}")
            if exists and (exists[0].get("c") or 0) > 0:
                continue
            self._command(
                f"CREATE EDGE {REL_EDGE_TYPE}"
                f" FROM (SELECT FROM {ENTITY_TYPE} WHERE entity_id = {_sql_str(edge.source_key)})"
                f" TO (SELECT FROM {ENTITY_TYPE} WHERE entity_id = {_sql_str(edge.target_key)})"
                f" SET relationship_type = {_sql_str(edge.relationship_type)},"
                f" confidence = {_sql_str(edge.confidence)}, {_edge_provenance_assignments(edge.chunk_id)}")
            added += 1
        return added


    def known_document_ids(self) -> set[str]:
        """Issue 0031 / ING-8a: the DISTINCT ids of every INGESTED document -- the generic `Document` nodes, one per
        ingested source document (ING-4b; the reference contract pipeline writes them too). The validation set for
        a `documents` scope: a scope naming a document that was never ingested raises (mirrors issue 0007's
        `requirement_sources`), but a document that WAS ingested yet indexed nothing (unreadable / empty -> no
        spans, no edges) is a KNOWN document and PASSES -- it contributes nothing to the sweep, which the product
        reports through its coverage line rather than having one bad document break the sweep. The `Document`
        type may not exist yet on a fresh DB -> empty."""
        if DOCUMENT_TYPE not in self.type_names():
            return set()
        return {r["doc_id"] for r in self._query(f"SELECT doc_id FROM {DOCUMENT_TYPE}") if r.get("doc_id")}

    def entities_by_name(self, name: str, *, rules: Optional["EntityRules"] = None) -> list[dict]:
        """Resolve a party NAME to its graph entities (issue 0030 / ADR-0093): the first step before
        `graph_neighbors`/`graph_query`, which take an exact `start_entity_id` and cannot be reached from a
        name otherwise. Returns `[{entity_id, name, entity_type}]` for every stored entity whose name
        normalizes to the same clustering key as `name`, via the SAME `normalize_entity_name` the ingestion
        side uses to cluster ('Acme Corp' / 'Acme Corporation' / 'ACME, Inc.' -> one key). A name may resolve
        to SEVERAL nodes (a resolved node plus a not-yet-merged unlinked ref) -- all are returned, each usable
        as a `start_entity_id`. Normalization is the engine's rule and is applied HERE (a raw or an already-
        normalized name both work; the normalization is idempotent). Empty list on no match / a non-entity name.

        (issue 0030 replaces the retired `all_entities`, which was removed with the KG-7 PartyTo capability but
        was the only name->entity route; this puts the capability on the Store seam and owns the normalization
        rather than forcing every caller to re-implement it against an engine internal.)"""
        target = normalize_entity_name(name, rules)  # GR-1b: the product's `EntityRules`, as the ingest clustered
        if not target:  # empty / whitespace / non-entity: no lookup key
            return []
        rows = self._query(f"SELECT entity_id, name, entity_type FROM {ENTITY_TYPE}")
        return [
            {"entity_id": r["entity_id"], "name": r["name"], "entity_type": r["entity_type"]}
            for r in rows
            if normalize_entity_name(r.get("name") or "", rules) == target
        ]

    def graph_counts(self) -> dict[str, int]:
        entities = self._query(f"SELECT count(*) AS n FROM {ENTITY_TYPE}")
        rels = self._query(f"SELECT count(*) AS n FROM {REL_EDGE_TYPE}")
        return {
            "entities": int(entities[0]["n"]) if entities else 0,
            "relationships": int(rels[0]["n"]) if rels else 0,
        }

    def graph_neighbors(
        self, entity_id: str, *, relationship_type: str, max_hops: int, documents: list[str] | None = None
    ) -> list[dict]:
        """Traverse via ArcadeDB `MATCH` over `Relationship` edges (grounded live, T26): `bothE` binds
        each edge (so its `chunk_id`/`confidence` are cited) and `bothV` the reached entity. One-hop and
        two-hop are separate MATCH queries; `$matched` de-dups the two-hop return to the start. Braces
        are concatenated in (they clash with f-string interpolation).

        Issue 0031: `documents` scopes the traversal to a workspace's source documents -- EVERY edge on the
        path must have `source_doc_id IN [...]` (applied to e1 AND e2, so a two-hop path cannot route THROUGH
        an out-of-scope contract to reach an in-scope target). `None` = the whole graph; `[]` = scope-to-
        nothing (no query)."""
        if documents is not None and not documents:
            return []  # scope-to-nothing: never issue an invalid `IN []`
        eid = _sql_str(entity_id)
        rel = _sql_str(relationship_type)
        # each edge's where-clause: relationship_type, plus (0031) the document scope on the edge itself
        doc_scope = f" and source_doc_id IN {_str_array(documents)}" if documents else ""
        edge_where = "(relationship_type = " + rel + doc_scope + ")"
        paths: list[dict] = []

        one_hop = (
            "MATCH {type: " + ENTITY_TYPE + ", as: a, where: (entity_id = " + eid + ")}"
            ".bothE('" + REL_EDGE_TYPE + "'){as: e, where: " + edge_where + "}"
            ".bothV(){as: b, where: (entity_id <> " + eid + ")}"
            " RETURN b.entity_id AS target_id, b.name AS target_name,"
            " e.chunk_id AS c1, e.confidence AS cf1"
        )
        for row in self._query(one_hop):
            paths.append({
                "target_id": row["target_id"], "target_name": row["target_name"],
                "path_entity_ids": [entity_id, row["target_id"]],
                "path_chunk_ids": [row["c1"]], "path_confidences": [row["cf1"]], "hops": 1,
            })

        if max_hops >= 2:
            two_hop = (
                "MATCH {type: " + ENTITY_TYPE + ", as: a, where: (entity_id = " + eid + ")}"
                ".bothE('" + REL_EDGE_TYPE + "'){as: e1, where: " + edge_where + "}"
                ".bothV(){as: b, where: (entity_id <> " + eid + ")}"
                ".bothE('" + REL_EDGE_TYPE + "'){as: e2, where: " + edge_where + "}"
                ".bothV(){as: cc, where: (entity_id <> " + eid
                + " and entity_id <> $matched.b.entity_id)}"
                " RETURN b.entity_id AS mid_id, e1.chunk_id AS e1c, e1.confidence AS e1cf,"
                " cc.entity_id AS target_id, cc.name AS target_name,"
                " e2.chunk_id AS e2c, e2.confidence AS e2cf"
            )
            for row in self._query(two_hop):
                paths.append({
                    "target_id": row["target_id"], "target_name": row["target_name"],
                    "path_entity_ids": [entity_id, row["mid_id"], row["target_id"]],
                    "path_chunk_ids": [row["e1c"], row["e2c"]],
                    "path_confidences": [row["e1cf"], row["e2cf"]], "hops": 2,
                })
        return paths

    # --- property graph (T57c, FR-R) ------------------------------------------------------------


    def _existing_chunks(self, chunk_ids: set[str]) -> set[str]:
        if not chunk_ids:
            return set()
        rows = self._query(
            f"SELECT chunk_id FROM {CHUNK_TYPE} WHERE chunk_id IN {_str_array(sorted(chunk_ids))}"
        )
        return {row["chunk_id"] for row in rows}

    # --- test / lifecycle helper ----------------------------------------------------------------

    def drop(self) -> None:
        """Delete the database (used to reset a scratch/test database)."""
        if DatabaseDao.exists(self._client, self._database):
            DatabaseDao.delete(self._client, self._database)

    # --- internals ------------------------------------------------------------------------------

    def _command(self, sql: str) -> Any:
        return _retry_on_conflict(self._db.query, "sql", sql, is_command=True, budget=self._conflicts)

    def _query(self, sql: str) -> list[dict]:
        result = self._db.query("sql", sql)
        return result if isinstance(result, list) else []
