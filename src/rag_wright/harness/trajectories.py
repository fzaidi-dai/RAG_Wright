"""An agent run's lasting record, in ATIF v2.0 (AT-1 to AT-3a, `docs/specs/atif/plan.md`).

**Beside Langfuse, not instead of it.** Langfuse shows a run while it happens; this keeps the whole of it, in the Agent
Trajectory Interchange Format (<https://atif.harborframework.com/spec/v2.0.md>), for work that reads many runs later:
finding faults, improving prompts and the harness, making evals. The file names each segment's trace, so one leads to
the other.

**Off until it has a store** (`harness/trajectory_store.py`): a folder `RAG_TRAJECTORY_DIR` names, or the product's own.
It holds the full text of a customer's run, so each segment says whose it is and whether it may be used for others, and
secrets are taken out before a store has anything (`util/redaction.py`). A run is one stream of events, written as it
goes, so a crash keeps what came before it. Each answer or later turn adds to it.

**Nothing is written twice.** A resumed agent is shown its whole conversation again, so the record is read back first,
and a message already in it is known by its event id, which is made from the message's own. Where the record is not at
hand (another server, with a disk of its own) a new one starts, with that conversation in it.

**An image, and a text too long for a line, is kept beside the record** and named in it by its digest: a long text's
beginning stays in its place.

**One trajectory per agent, linked to the call that started it.** One recorder serves the whole run, its calls told
apart by the checkpoint namespace the framework gives each, which is the same when the run is resumed: a worker
dispatched twice is two trajectories, and two running together do not mix. Each member of a worker's pattern is one too,
with how its attempt ended. A model call that failed or was cancelled and was then made again is a `retry` branch, so the
conversation reads as the agent had it.

**A tool's result is taken from the next model call, not from the tool.** What the model was SHOWN explains what it did
next, and the harness may have shortened it, held it by reference, answered from the run's record or refused the call,
and in the last two no tool runs at all. The tool's callbacks give its times and its error, and what it returned: beside
what the model was shown when they differ (`returned`, in the engine's extension), and in its place when the run ended
before any model was shown one.

**A question to a person is an action of the run**, of the type `user_interaction`: what they were asked, and when they
answer, their answer.

**It never breaks a run**: a failure is logged once and the run goes on, unrecorded from there.
"""

from __future__ import annotations

import asyncio
import base64
import functools
import hashlib
import json
import logging
import math
import mimetypes
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import ToolMessage
from langgraph.errors import GraphBubbleUp

from rag_wright.api import Redaction, TrajectoryStore
from rag_wright.harness.grading import GRADED
from rag_wright.harness.models import generation_id_of, is_an_agents_turn, real_cost_of
from rag_wright.harness.patterns import ATTEMPT
from rag_wright.harness.voting import RETURNED
from rag_wright.harness.scope import RunScope, may_be_used_for_others
from rag_wright.harness.trajectory_store import trajectory_store_in_use

logger = logging.getLogger(__name__)

#: The key of what the engine adds to a record that ATIF has no field for.
EXTENSION = "io.dreamai.rag-wright"

#: The metadata key a run inside a run names its own thread by.
RUN_THREAD = "rag_wright_run_thread"

#: And the call it was started by.
RUN_CALLER = "rag_wright_run_caller"

#: The status of a run, or of a member's attempt, that a person has been asked something in.
WAITING = "waiting_on_a_person"

#: What the framework marks its summary of a long conversation with, and the model call that wrote it.
_SUMMARY = "summarization"

#: The longest text or arguments a record holds, in bytes, and how much of a longer one: the whole is kept beside it.
LONGEST_INLINE, BEGINNING = 64 * 1024, 16 * 1024

#: Why a model stopped, from the provider's word for it to ATIF's.
_STOPPED = {"stop": "completed", "tool_calls": "tools", "length": "max_tokens", "content_filter": "refused"}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _set(**fields: Any) -> dict[str, Any]:
    """The fields that are known: ATIF leaves an unknown one out, rather than writing it empty."""
    return {name: value for name, value in fields.items() if value not in (None, "", [], {})}


def _as_json(value: Any) -> Any:
    """`value` with what JSON, or a database's, cannot hold written as text: a date in a tool's arguments, a broken or a
    zero character in a PDF's."""
    if isinstance(value, dict):
        return {_as_json(str(key)): _as_json(held) for key, held in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_as_json(held) for held in value]
    if value is None or isinstance(value, (bool, int)) or (isinstance(value, float) and math.isfinite(value)):
        return value
    return str(value).encode("utf-8", "replace").decode().replace("\0", "\ufffd")


def _sample(value: Any) -> Any:
    """The beginning of a JSON value too long to hold: of each text and list in it."""
    if isinstance(value, dict):
        return {name: _sample(held) for name, held in list(value.items())[:50]}
    if isinstance(value, list):
        return [_sample(held) for held in value[:10]]
    return value[:200] if isinstance(value, str) else value


def _media_type(kind: str, said: str | None, url: str) -> str:
    """An image's, a sound's or a file's type: as it is said, or as its address ends. ATIF takes only an image's type
    for an image."""
    family = "" if kind == "file" else f"{kind}/"
    known = (found for found in (said, mimetypes.guess_type(url)[0]) if found and found.startswith(family))
    return next(known, f"{family}*" if family else "application/octet-stream")


def _spent(message: Any) -> dict[str, Any]:
    """A reply's tokens. As ATIF counts them, input includes what was read from a cache and output the reasoning."""
    usage = getattr(message, "usage_metadata", None) or {}
    read, wrote = usage.get("input_token_details") or {}, usage.get("output_token_details") or {}
    return _set(input_tokens=usage.get("input_tokens"), output_tokens=usage.get("output_tokens"),
                cache_read_tokens=read.get("cache_read"), cache_write_tokens=read.get("cache_creation"),
                reasoning_tokens=wrote.get("reasoning"))


def _never_breaks_the_run(method: Callable[..., None]) -> Callable[..., None]:
    """One call into the recorder at a time (workers run together), and a failure ends the recording, not the run."""

    @functools.wraps(method)
    def quietly(self: TrajectoryRecorder, *args: Any, **kwargs: Any) -> None:
        with self._lock:
            if self._stopped:
                return
            try:
                method(self, *args, **kwargs)
            except Exception:
                logger.warning("harness_trajectory_failed", exc_info=True)
                self._stop()

    return quietly


@dataclass(slots=True)
class _Call:
    """A model call in progress."""

    agent: str
    began: str
    clock: float
    first_token_ms: float | None = None
    #: A streamed reply's model, stop and id, each from the first chunk naming it.
    said: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class _Agent:
    """What one agent's trajectory holds so far, learned from its events alone: as they are written, or read back."""

    #: The trajectory and the action it was started by, and how it ended.
    by: tuple[str | None, str | None] = (None, None)
    status: str = ""
    system: str = ""
    tools: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Every event but its description, and of those, the steps in order.
    written: set[str] = field(default_factory=set)
    steps: list[str] = field(default_factory=list)
    last: str | None = None
    #: Whether a model call of its own is there.
    called: bool = False
    #: Each call id's action. **Not the id itself**: some models number their calls afresh each turn.
    actions: dict[str, str] = field(default_factory=dict)
    #: The actions written, and of those, the ones with a start and with a result.
    known: set[str] = field(default_factory=set)
    started: set[str] = field(default_factory=set)
    answered: set[str] = field(default_factory=set)

    # --- of this segment only ---

    #: By action: the tool's own result or error, until a model is shown one.
    results: dict[str, Any] = field(default_factory=dict)
    #: The actions called by code the agent wrote, which no step of the model's names.
    from_code: set[str] = field(default_factory=set)
    #: Where the conversation was before a model call that failed, until the next one.
    before_failure: tuple[str | None] | None = None
    #: The trajectory of the last summary made of its conversation.
    summary: str | None = None

    def note(self, event: dict[str, Any]) -> None:
        about, step, action = (event.get(kind) or {} for kind in ("trajectory", "step", "action"))
        self.status = about.get("status", self.status)
        self.by = (about.get("parent_trajectory_id", self.by[0]), about.get("parent_action_id", self.by[1]))
        described = about.get("agent") or {}
        self.system = described.get("system_instructions", self.system)
        self.tools |= {tool["name"]: tool for tool in described.get("tools", ())}
        if about:
            return
        self.written.add(event["event_id"])
        self.last = event["event_id"]
        if event.get("branch"):
            self.steps.pop()  # the failed call, which is no longer part of the conversation
        if step:
            self.steps.append(event["event_id"])
            self.called |= step["source"] == "agent" and "end_time" in step
            if step["source"] == "system" and "compaction" not in step:
                self.system = "".join(part.get("text", "") for part in step["content"])
        for one in [action] if action else step.get("actions", ()):
            ident = one["action_id"]
            if step:
                self.actions[ident.partition("#")[0]] = ident
            self.known.add(ident)
            self.started |= {ident} if one.get("start_time") else set()
            self.answered |= {ident} if one.get("output") else set()


class TrajectoryRecorder(BaseCallbackHandler):
    """Add one segment of the run `run_id` to its record in `store`, as its model and tool calls happen."""

    def __init__(self, store: TrajectoryStore, scope: tuple[str, ...], run_id: str, *, thread: str, agent: str,
                 about: dict[str, Any], redaction: Redaction, request: str | None = None) -> None:
        self._lock = threading.RLock()
        self._stopped = False
        self._store, self._scope, self._run, self._thread = store, scope, run_id, thread
        self._redaction = redaction
        #: By trajectory id.
        self._agents: dict[str, _Agent] = {}
        #: The model calls in progress, and the tool calls: each one's agent and action.
        self._calls: dict[Any, _Call] = {}
        self._tools: dict[str, tuple[str, str]] = {}
        #: The tool call last started in a namespace, which is what an agent below that namespace was started by.
        self._starters: dict[str, tuple[str, str]] = {}
        for record in store.read(scope, run_id):
            if record["type"] == "event":
                self._agents.setdefault(record["trajectory_id"], _Agent()).note(record["event"])
        self._root = self._id(thread)
        self._agents.setdefault(self._root, _Agent())
        self._write(self._root, trajectory={"status": "running", "agent": {"name": agent}})
        # A record of its own, since a later segment's would replace it on the trajectory.
        # What is asked too: the harness puts words of its own among a turn's, and a later reader must know them apart.
        self._extend(self._root, {"started": _now(), **about, **({"request": self._text(request)} if request else {})})

    # --- what a model was asked, and what it said ---

    @_never_breaks_the_run
    def on_chat_model_start(self, serialized: Any, messages: Any, *, run_id: Any = None, parent_run_id: Any = None,
                            metadata: dict[str, Any] | None = None, **kwargs: Any) -> None:
        agent = self._asker_of(metadata or {}, run_id, self._tools.get(str(parent_run_id)))
        self._cancelled(agent)
        self._try_again(agent)
        self._calls[run_id] = _Call(agent, _now(), time.monotonic())
        self._describe(agent, messages[0], (kwargs.get("invocation_params") or {}).get("tools") or [])
        self._shown(agent, messages[0])

    @_never_breaks_the_run
    def on_llm_new_token(self, token: str, *, chunk: Any = None, run_id: Any = None, **kwargs: Any) -> None:
        call = self._calls.get(run_id)
        if call is None:
            return
        if call.first_token_ms is None:
            call.first_token_ms = (time.monotonic() - call.clock) * 1000.0
        # From a chunk: the finished message joins what each of them says, so a stop read "stopstop" (PS-106).
        about = getattr(getattr(chunk, "message", None), "response_metadata", None) or {}
        call.said = {name: value for name, value in about.items() if value} | call.said

    @_never_breaks_the_run
    def on_llm_end(self, response: Any, *, run_id: Any = None, **kwargs: Any) -> None:
        call = self._calls.pop(run_id, None)
        message = next((getattr(reply, "message", None) for batch in response.generations for reply in batch), None)
        if call is None or message is None:
            return
        said = {**(message.response_metadata or {}), **call.said}
        cost, why = real_cost_of(response), said.get("finish_reason")
        spent = _set(response_id=said.get("id") or generation_id_of(response), cost_usd=cost,
                     cost_source="reported" if cost is not None else None, time_to_first_token_ms=call.first_token_ms)
        self._said(call.agent, message, start_time=call.began, end_time=_now(),
                   model=_set(name=(response.llm_output or {}).get("model_name") or said.get("model_name")),
                   stop_reason=_STOPPED.get(why, why),
                   metrics={**_spent(message), **spent, "duration_ms": (time.monotonic() - call.clock) * 1000.0})

    @_never_breaks_the_run
    def on_llm_error(self, error: BaseException, *, run_id: Any = None, **kwargs: Any) -> None:
        if run_id in self._calls:
            self._ended_badly(self._calls.pop(run_id), None if isinstance(error, asyncio.CancelledError) else error)

    # --- what its tools did ---

    @_never_breaks_the_run
    def on_tool_start(self, serialized: Any, input_str: str, *, metadata: dict[str, Any] | None = None,
                      run_id: Any = None, tool_call_id: str | None = None, inputs: Any = None, **kwargs: Any) -> None:
        about = metadata or {}
        agent = self._agent_of(about)
        asked, held = tool_call_id or str(run_id), self._agents[agent]
        action = held.actions.setdefault(asked, asked)
        # A second call in one step is made by the first: by code the agent wrote.
        by = self._starters.get(self._place(about))
        within = by if by in self._tools.values() else None
        self._tools[str(run_id)] = (agent, action)
        self._starters[self._place(about)] = within or (agent, action)
        if action in held.started:
            return  # resumed: it began before the question
        began = {"action_id": action, "start_time": _now()}
        if action not in held.known:
            if not held.called:
                return  # resumed where the run's file is not: the step that called it is yet to be seen
            began |= {"name": (serialized or {}).get("name") or "tool", **_set(
                parent_action_id=within[1] if within else None), **self._arguments(inputs or {})}
            held.from_code.add(action)
        self._write(agent, action=began)

    @_never_breaks_the_run
    def on_tool_end(self, output: Any, *, run_id: Any = None, **kwargs: Any) -> None:
        self._tool_ended(run_id, output)

    @_never_breaks_the_run
    def on_tool_error(self, error: BaseException, *, run_id: Any = None, **kwargs: Any) -> None:
        if isinstance(error, GraphBubbleUp):  # it waits on a person: not a failure, and not over
            self._tools.pop(str(run_id), None)
        else:
            self._tool_ended(run_id, error)

    def _tool_ended(self, run_id: Any, result: Any) -> None:
        agent, action = self._tools.pop(str(run_id), (None, None))
        if agent is not None:
            held = self._agents[agent]
            held.results[action] = result
            if action in held.known:
                self._write(agent, action={"action_id": action, "end_time": _now()})
            if action in held.from_code:  # the program gets it, and no model is shown it
                self._result(agent, action, None)
            # An agent whose last word is its report, which is a tool call, would read as one still at work.
            ended = "failed" if isinstance(result, BaseException) else "completed"
            for started in [ident for ident, one in self._agents.items() if one.by == (agent, action) and not one.status]:
                self._write(started, trajectory={"status": ended})

    # --- what its members came to, and what a person was asked ---

    @_never_breaks_the_run
    def on_custom_event(self, name: str, data: Any, *, metadata: dict[str, Any] | None = None, **kwargs: Any) -> None:
        """A member's attempt ended or paused; the member's agent is the graph of the step that ran it. Or a tier was
        graded, in a step of its own."""
        about = metadata or {}
        if name == GRADED:
            self._extend(self._agent_of(about), {"grade": data, "given": _now()})
            return
        if name == RETURNED:
            agent = self._id(about.get(RUN_THREAD) or self._thread, *data["place"].split("|"))
            if agent in self._agents:
                self._write(agent, trajectory={"extensions": {EXTENSION: {"returned": True}}})
            return
        agent = self._id(about.get(RUN_THREAD) or self._thread, *_path(about))
        if name == ATTEMPT and agent in self._agents:
            status = {"waiting": WAITING, "failed": "failed"}.get(data["outcome"], "completed")
            self._write(agent, trajectory={"status": status, "extensions": {EXTENSION: data}})

    def _asked(self, ident: str, pending: Any) -> str:
        """Write the question, unless it is there and waits for its answer; its action."""
        action = f"question-{uuid.uuid5(uuid.NAMESPACE_URL, f'{ident}|{pending.question}').hex}"
        while action in self._agents[self._root].answered:
            action += "+"  # one place in a graph may ask the same thing again
        if action not in self._agents[self._root].known:
            self._write(self._root, step={
                "source": "agent", "stop_reason": "tools", "content": [{"type": "action", "action_id": action}],
                "actions": [{"action_id": action, "type": "user_interaction", "name": pending.kind, "start_time": _now(),
                             "arguments": {"question": pending.question, "needs": list(pending.needs)},
                             "canonical": {"elicitation": {"question": pending.question}}}]})
        return action

    @_never_breaks_the_run
    def answered(self, ident: str, pending: Any, answer: Any) -> None:
        """A person answers `pending`, what the run paused on; `ident` names its interrupts."""
        action = self._asked(ident, pending)
        part = {"type": "text", "text": answer} if isinstance(answer, str) else {"type": "data", "data": answer}
        self._write(self._root, action={"action_id": action, "end_time": _now(), "output": [part]})

    # --- the end of the segment ---

    @_never_breaks_the_run
    def close(self, status: str, *, error: BaseException | None = None, messages: Any = (),
              asked: tuple[str, Any] | None = None) -> None:
        """End the segment: `messages` are the run's own, for what no model call was shown (a stop's last word), and
        `asked` is the question it pauses on, as `answered` takes it."""
        self._cancelled()
        # A worker with a pattern hands up its member's own messages, which are in the member's trajectory.
        calls = self._agents[self._root].actions
        self._shown(self._root, [m for m in messages if (
            m.tool_call_id in calls if m.type == "tool" else
            not any(self._event_of(agent, m) in held.written for agent, held in self._agents.items()))])
        for agent, held in self._agents.items():
            for action in list(held.results):
                self._result(agent, action, None, to_be_shown=status == WAITING)
        if asked is not None:
            self._asked(*asked)
        self._write(self._root, trajectory={"status": status, **({"error": self._error(error)} if error else {})})
        self._stop()

    def flush(self) -> None:
        """Wait until any server can read the segment, which `close` ended. May block."""
        try:
            self._store.flush(self._scope, self._run)
        except Exception:
            logger.warning("harness_trajectory_not_flushed", exc_info=True)

    def _stop(self) -> None:
        self._stopped = True

    # --- how a trajectory is written ---

    @staticmethod
    def _id(*place: str) -> str:
        """The trajectory of the agent at this place: the run's thread, then the graph's namespace."""
        return uuid.uuid5(uuid.NAMESPACE_URL, "|".join(place)).hex

    def _place(self, about: dict[str, Any], *path: str) -> str:
        return "|".join([about.get(RUN_THREAD) or self._thread, *(path or _path(about))])

    def _agent_of(self, about: dict[str, Any]) -> str:
        """The agent whose step this is: that of the graph the step is in."""
        graph = _path(about)[:-1]
        agent = self._id(about.get(RUN_THREAD) or self._thread, *graph)
        if agent not in self._agents:
            # Started by the nearest tool call above it, or for a run inside a run, the one that started that run.
            above = (self._starters.get(self._place(about, *graph[:end])) for end in range(len(graph), 0, -1))
            by = next(filter(None, above), None) or self._tools.get(about.get(RUN_CALLER)) or (self._root, None)
            self._begin(agent, about.get("lc_agent_name") or "agent", "subagent", *by)
        return agent

    def _asker_of(self, about: dict[str, Any], call: Any, tool: tuple[str, str] | None) -> str:
        """The agent a model call is a turn of; `tool` is the call that made it, if one did.

        **A model called by anything else is a trajectory of its own**, or its prompt would read as something the agent
        was asked: one a tool calls, and the framework's own (a summary of a long conversation)."""
        agent, own = self._agent_of(about), about.get("lc_source")
        if is_an_agents_turn(about):
            return agent
        aside = self._id(agent, str(call))
        if own == _SUMMARY:
            self._agents[agent].summary = aside
        by = tool or self._starters.get(self._place(about)) or (agent, None)
        self._begin(aside, own or "model call", "compaction" if own == _SUMMARY else "other", *by)
        return aside

    def _begin(self, agent: str, name: str, reason: str, parent: str, action: str | None) -> None:
        self._agents[agent] = _Agent()
        self._write(agent, trajectory={"parent_trajectory_id": parent, "parent_reason": reason, "agent": {"name": name},
                                       **_set(parent_action_id=action)})

    def _write(self, agent: str, event_id: str | None = None, **payload: Any) -> None:
        event = {"event_id": event_id or uuid.uuid4().hex, "timestamp": _now(), **payload}
        self._agents[agent].note(
            self._put({"type": "event", "session_id": self._run, "trajectory_id": agent, "event": event})["event"])

    def _extend(self, agent: str, data: dict[str, Any]) -> None:
        self._put({"type": "extension", "session_id": self._run, "trajectory_id": agent,
                   "extension": {"namespace": EXTENSION, "data": data}})

    def _put(self, record: dict[str, Any]) -> dict[str, Any]:
        """Store a record as plain JSON with no secret in it: what a store is given, and so what is read back."""
        clean = self._clean(record)
        self._store.append(self._scope, self._run, clean)
        return clean

    def _clean(self, value: Any) -> Any:
        return self._redaction.of(_as_json(value))

    def _error(self, error: BaseException | str) -> dict[str, Any]:
        return _set(code=type(error).__name__ if isinstance(error, BaseException) else None,
                    message=self._clean(str(error))[:BEGINNING])

    # --- what is too long for a line, or is not text ---

    def _keep(self, data: bytes, media_type: str) -> dict[str, Any]:
        digest = hashlib.sha256(data).hexdigest()
        return {"digest": f"urn:sha256:{digest}", "uri": self._store.keep(self._scope, self._run, digest, data),
                "media_type": media_type, "size_bytes": len(data)}

    def _cut(self, field: str, whole: bytes, media_type: str) -> dict[str, Any]:
        """What says that `field` holds only a beginning, and where the whole is. **Cleaned before it is cut**: half a
        secret is not known for one."""
        return {"modified_fields": {field: {"truncation": {
            "original_bytes": len(whole), "strategy": "head", "blob": self._keep(whole, media_type)}}}}

    def _text(self, text: str) -> dict[str, Any]:
        clean = self._clean(text)
        whole = clean.encode()
        if len(whole) <= LONGEST_INLINE:
            return {"type": "text", "text": clean}
        return {"type": "text", "text": whole[:BEGINNING].decode(errors="ignore"), **self._cut("text", whole, "text/plain")}

    def _arguments(self, arguments: Any) -> dict[str, Any]:
        clean = self._clean(arguments)
        whole = json.dumps(clean, ensure_ascii=False).encode()
        if len(whole) <= LONGEST_INLINE:
            return {"arguments": clean}
        return {"arguments": _sample(clean), **self._cut("arguments", whole, "application/json")}

    def _media(self, block: dict[str, Any]) -> dict[str, Any]:
        kind, said, encoded = block["type"], block.get("mime_type"), block.get("base64")
        url = (block.get("url") or "").partition("?")[0]  # on a signed link, its query is a way in
        if url.startswith("data:"):
            about, _, encoded = block["url"][len("data:"):].partition(",")
            url, said = "", said or about.partition(";")[0]
        try:
            data = base64.b64decode(encoded or "", validate=True)
        except ValueError:
            data = b""
        media_type = _media_type(kind, said, url)
        if data:
            source = self._keep(data, media_type)
        elif url:
            source = {"uri": url, "media_type": media_type}
        else:
            return {"type": "data", "data": {"not_recorded": kind}}
        return {"type": "document" if kind == "file" else kind, "source": source}

    def _parts(self, message: Any) -> list[dict[str, Any]]:
        """A message's content; its tool calls are the step's actions."""
        parts: list[dict[str, Any]] = []
        for block in message.content_blocks:
            kind = block.get("type")
            if kind in ("text", "text-plain") and block.get("text"):
                parts.append(self._text(block["text"]))
            elif kind == "reasoning" and block.get("reasoning"):
                parts.append({"type": "reasoning", "reasoning": {"text": block["reasoning"]}})
            elif kind in ("image", "audio", "video", "file"):
                parts.append(self._media(block))
            elif kind not in ("text", "reasoning", "tool_call", "tool_call_chunk", "invalid_tool_call"):
                parts.append({"type": "data", "data": {"not_recorded": kind}})
        return parts

    # --- what was said ---

    def _describe(self, agent: str, messages: list[Any], tools: list[Any]) -> None:
        """What the agent is told and offered, when that is first seen and whenever it changes."""
        held = self._agents[agent]
        new: dict[str, Any] = {}
        system = self._clean("\n\n".join(str(m.text) for m in messages if m.type == "system"))
        if system and not held.system:
            new["system_instructions"] = system
        elif system != held.system:
            self._write(agent, step={"source": "system", "content": [{"type": "text", "text": system}]})
        offered = {spec["name"]: _set(name=spec["name"], description=spec.get("description"),
                                      input_schema=spec.get("parameters"))
                   for spec in (tool.get("function") or tool for tool in tools) if spec.get("name")}
        if offered.keys() - held.tools.keys():
            new["tools"] = list((held.tools | offered).values())
        if new:
            self._write(agent, trajectory={"agent": new})

    @staticmethod
    def _event_of(agent: str, message: Any) -> str:
        """The event a message is written as: the same whenever the agent is shown it, in this process or another."""
        own = message.id or hashlib.sha256(f"{message.type}:{message.content}".encode("utf-8", "replace")).hexdigest()
        return uuid.uuid5(uuid.UUID(agent), own).hex

    def _shown(self, agent: str, messages: list[Any]) -> None:
        """Write what the agent was given since its last call."""
        held = self._agents[agent]
        for place, message in enumerate(messages):
            event = self._event_of(agent, message)
            if message.type == "system" or event in held.written:
                continue
            if message.type == "tool":
                self._result(agent, held.actions.get(message.tool_call_id, message.tool_call_id), message, event)
            elif message.type == "ai":  # the harness's own word: a brief it routed in code, a stop
                self._said(agent, message)
            elif message.additional_kwargs.get("lc_source") == _SUMMARY:
                self._summarised(agent, message, event, messages[place + 1:])
            else:
                self._write(agent, event, step={"source": "user", "content": self._parts(message)})

    def _summarised(self, agent: str, summary: Any, event: str, after: list[Any]) -> None:
        """The conversation was too long, and `summary` now stands for all of it before the messages `after`."""
        held = self._agents[agent]
        kept = next((e for e in (self._event_of(agent, m) for m in after) if e in held.steps), None)
        gone = held.steps[:held.steps.index(kept)] if kept else held.steps
        self._write(agent, event, step={"source": "system", "content": self._parts(summary), "compaction": {
            "trigger": "limit", "boundary": "replace", "summary": str(summary.text),
            **_set(event_id_start=gone[0] if gone else None, event_id_end=gone[-1] if gone else None,
                   compaction_trajectory_id=held.summary)}})

    def _said(self, agent: str, message: Any, *, stop_reason: str | None = None, **step: Any) -> None:
        actions = [self._action(agent, call) for call in message.tool_calls]
        actions += [{**self._action(agent, {**call, "args": {"unparsed": call.get("args") or ""}}), "errored": True,
                     "error": _set(code="InvalidArguments", message=call.get("error"))}
                    for call in message.invalid_tool_calls]
        content = self._parts(message) + [{"type": "action", "action_id": action["action_id"]} for action in actions]
        # A reader joins a reply with no stop to the one after it.
        stop = stop_reason or ("tools" if actions else "completed")
        self._write(agent, self._event_of(agent, message), step={
            "source": "agent", "content": content, "stop_reason": stop, **_set(actions=actions, **step)})

    def _action(self, agent: str, call: dict[str, Any]) -> dict[str, Any]:
        held, asked = self._agents[agent], call.get("id") or uuid.uuid4().hex
        action = held.actions[asked] = asked if asked not in held.known else f"{asked}#{uuid.uuid4().hex[:8]}"
        return {"action_id": action, "type": "tool", "name": call.get("name") or "tool",
                **self._arguments(call.get("args") or {})}

    def _result(self, agent: str, action: str, message: Any, event: str | None = None, *,
                to_be_shown: bool = False) -> None:
        """What a call came to: the message a model was shown, or with none, what the tool itself returned.

        In a run that paused, a model is `to_be_shown` it when the run goes on, so only what was returned is kept."""
        held = self._agents[agent]
        returned = held.results.pop(action, None)
        failed = returned if isinstance(returned, BaseException) else None
        came = _value(returned) if action in held.from_code and failed is None else _message_in(returned)
        message = message or (None if to_be_shown else came)
        output = self._parts(message) if message is not None and action not in held.answered else []
        whole = came is not None and self._parts(came)
        kept = {EXTENSION: {"returned": whole}} if whole and whole != output else {}
        errored = failed is not None or getattr(message, "status", None) == "error"
        if output or kept or errored:
            unnamed = action not in held.known and message is not None
            self._write(agent, event, action={
                "action_id": action, **({"name": message.name or "tool"} if unnamed else {}),
                **_set(output=output, extensions=kept),
                **({"errored": True, "error": self._error(failed or str(message.text))}
                   if errored else {})})

    def _cancelled(self, agent: str | None = None) -> None:
        """End the calls that were cancelled, which no callback says: this agent's earlier one, or all of them."""
        for run_id in [held for held, call in self._calls.items() if agent in (None, call.agent)]:
            self._ended_badly(self._calls.pop(run_id), None)

    def _ended_badly(self, call: _Call, error: BaseException | None) -> None:
        """A model call that gave no reply: it failed, or with no `error`, it was cancelled."""
        held = self._agents[call.agent]
        held.before_failure = (held.last,)
        self._write(call.agent, step={
            "source": "agent", "start_time": call.began, "end_time": _now(),
            "stop_reason": "errored" if error else "cancelled", **({"error": self._error(error)} if error else {})})

    def _try_again(self, agent: str) -> None:
        """After a call that failed, go on from where the conversation was: the failure becomes a branch of its own."""
        held = self._agents[agent]
        if held.before_failure is not None:
            (before,), held.before_failure = held.before_failure, None
            self._write(agent, branch={"reason": "retry", **_set(after_event_id=before)})


def _path(about: dict[str, Any]) -> list[str]:
    """The checkpoint namespace of a step: the graphs it is in, then the step itself."""
    return (about.get("langgraph_checkpoint_ns") or "").split("|")


def _value(returned: Any) -> ToolMessage:
    """What a program was given by a tool, which is its value and not a message."""
    return ToolMessage(returned if isinstance(returned, str) else json.dumps(returned, default=str), tool_call_id="")


def _message_in(returned: Any) -> Any:
    """The message a tool came back with, which a dispatch puts in the state it hands up; `None` when it has none."""
    if getattr(returned, "type", None) == "tool":
        return returned
    update = getattr(returned, "update", None)
    messages = update.get("messages") if isinstance(update, dict) else None
    return messages[-1] if messages else None


def recorder_for(context: RunScope, run_id: str, *, agent: str, request: str | None = None) -> TrajectoryRecorder | None:
    """The recorder of a segment that starts now, or `None`: there is no store, or it failed. `request` is what a new
    turn asks; a segment that goes on after a question has none."""
    store = trajectory_store_in_use()
    if store is None:
        return None
    from importlib.metadata import version

    from opentelemetry import trace

    from rag_wright.harness.scope import thread_key

    traced = trace.get_current_span().get_span_context()
    about = {"tenant": context.scope[0], "scope": list(context.scope), "cross_tenant_use": may_be_used_for_others(context),
             "engine_version": version("rag-wright"), **_set(trace_id=f"{traced.trace_id:032x}" if traced.is_valid else None)}
    try:
        return TrajectoryRecorder(store, context.scope, run_id, thread=thread_key(context, run_id), agent=agent, about=about,
                                  redaction=Redaction(), request=request)
    except Exception:
        logger.warning("harness_trajectory_not_started", exc_info=True)
        return None
