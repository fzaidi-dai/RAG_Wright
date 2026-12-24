"""An agent run's lasting record, in ATIF v2.0 (AT-1, `docs/specs/atif/plan.md`).

**Beside Langfuse, not instead of it.** Langfuse shows a run while it happens; this keeps the whole of it, in the Agent
Trajectory Interchange Format (<https://atif.harborframework.com/spec/v2.0.md>), for work that reads many runs later:
finding faults, improving prompts and the harness, making evals. Each file names the run's trace, so one leads to the
other.

**Off until `RAG_TRAJECTORY_DIR` names a folder**, because a file holds the full text of a customer's run. Each segment
of a run (its start, each answer or later turn) is one events file, `<folder>/<scope>/<run id>/<when>.atif-e.jsonl`,
written as the run goes, so a crash keeps what came before it.

**One trajectory per agent.** One recorder serves the whole run, its calls told apart by the checkpoint namespace the
framework gives each: a worker dispatched twice is two trajectories, and two running together do not mix.

**A tool's result is taken from the next model call, not from the tool.** What the model was SHOWN explains what it did
next, and the harness may have shortened it, held it by reference, answered from the run's record or refused the call,
and in the last two no tool runs at all. The tool's callbacks give its times and its error, and what it returned: beside
what the model was shown when they differ (`returned`, in the engine's extension), and in its place when the run ended
before any model was shown one.

**It never breaks a run**: a failure is logged once and the run goes on, unrecorded from there.
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import logging
import math
import os
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from atif import EventWriter
from langchain_core.callbacks import BaseCallbackHandler
from langgraph.errors import GraphBubbleUp

from rag_wright.harness.models import generation_id_of, real_cost_of
from rag_wright.harness.scope import RunScope

logger = logging.getLogger(__name__)

#: The key of what the engine adds to a record that ATIF has no field for.
EXTENSION = "io.dreamai.rag-wright"

#: The metadata key a run inside a run names its own thread by.
RUN_THREAD = "rag_wright_run_thread"

#: The longest result kept beside what the model was shown of it, in characters: a file's line has a limit (AT-3).
LONGEST_RETURNED = 1_000_000

#: Why a model stopped, from the provider's word for it to ATIF's.
_STOPPED = {"stop": "completed", "tool_calls": "tools", "length": "max_tokens", "content_filter": "refused"}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _set(**fields: Any) -> dict[str, Any]:
    """The fields that are known: ATIF leaves an unknown one out, rather than writing it empty."""
    return {name: value for name, value in fields.items() if value not in (None, "", [], {})}


def _folder(part: str) -> str:
    """`part` as one folder's name: a run id may come from a client, so it must not climb out of its scope."""
    return quote(part, safe="").replace(".", "%2E")


def _as_json(value: Any) -> Any:
    """`value` with what JSON cannot hold written as text: a date in a tool's arguments, a broken character in a PDF's."""
    if isinstance(value, dict):
        return {_as_json(str(key)): _as_json(held) for key, held in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_as_json(held) for held in value]
    if value is None or isinstance(value, (bool, int)) or (isinstance(value, float) and math.isfinite(value)):
        return value
    return str(value).encode("utf-8", "replace").decode()


def _error(error: BaseException) -> dict[str, Any]:
    return _set(code=type(error).__name__, message=str(error))


def _parts(message: Any) -> list[dict[str, Any]]:
    """A message's content. An image or a file is named and not kept (AT-3); its tool calls are the step's actions."""
    parts: list[dict[str, Any]] = []
    for block in message.content_blocks:
        kind = block.get("type")
        if kind == "text":
            parts += [{"type": "text", "text": block["text"]}] if block.get("text") else []
        elif kind == "reasoning":
            parts += [{"type": "reasoning", "reasoning": {"text": block["reasoning"]}}] if block.get("reasoning") else []
        elif kind not in ("tool_call", "tool_call_chunk", "invalid_tool_call"):
            parts.append({"type": "data", "data": {"not_recorded": kind}})
    return parts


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
    turn: Any
    began: str
    clock: float
    first_token_ms: float | None = None
    #: A streamed reply's model, stop and id, each from the first chunk naming it.
    said: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class _Agent:
    """What one agent's trajectory holds so far."""

    id: str
    system: str = ""
    tools: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: The messages written, by id, or by their text for one the harness added without an id.
    written: set[str] = field(default_factory=set)
    #: Each call id's action. **Not the id itself**: some models number their calls afresh each turn.
    actions: dict[str, str] = field(default_factory=dict)
    #: The actions written, each named once.
    named: set[str] = field(default_factory=set)
    #: By action: a tool resumed after a question, which runs before the step that called it is seen again.
    resumed: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: By action: the tool's own result or error, until a model is shown one.
    results: dict[str, Any] = field(default_factory=dict)


class TrajectoryRecorder(BaseCallbackHandler):
    """Write one segment of a run to `path`, as its model and tool calls happen."""

    def __init__(self, path: Path, *, session: str, thread: str, agent: str, about: dict[str, Any]) -> None:
        self._lock = threading.RLock()
        self._stopped = False
        self._session, self._thread = session, thread
        self._agents: dict[str, _Agent] = {}
        #: The model calls and the tool calls in progress; a tool's is its agent and its action.
        self._calls: dict[Any, _Call] = {}
        self._tools: dict[Any, tuple[str, str]] = {}
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Opened here, not by the writer: only its owner may read it, from the first byte.
        self._file = os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb")
        try:
            self._writer = EventWriter(self._file, mode="w")
            self._root = self._agent_of({})
            self._write(self._root, trajectory={"status": "running", "agent": {"name": agent},
                                                "extensions": {EXTENSION: about}})
        except BaseException:
            self._file.close()
            raise

    # --- what a model was asked, and what it said ---

    @_never_breaks_the_run
    def on_chat_model_start(self, serialized: Any, messages: Any, *, run_id: Any = None, parent_run_id: Any = None,
                            metadata: dict[str, Any] | None = None, **kwargs: Any) -> None:
        about = metadata or {}
        self._cancelled(turn=parent_run_id)
        agent = self._agent_of(about, calls_a_model=True)
        self._calls[run_id] = _Call(agent, parent_run_id, _now(), time.monotonic())
        self._describe(agent, about, messages[0], (kwargs.get("invocation_params") or {}).get("tools") or [])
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
        self._agents[call.agent].written.add(self._key(message))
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
        self._tools[run_id] = (agent, action)
        began = {"action_id": action, "start_time": _now()}
        if action not in held.named:
            began |= {"name": (serialized or {}).get("name") or "tool",
                      **_set(arguments=inputs if isinstance(inputs, dict) else None)}
            if not held.written:
                held.resumed[action] = began
                return
            held.named.add(action)  # called by code the agent wrote, so no step of the model's names it
        self._write(agent, action=began)

    @_never_breaks_the_run
    def on_tool_end(self, output: Any, *, run_id: Any = None, **kwargs: Any) -> None:
        self._tool_ended(run_id, output)

    @_never_breaks_the_run
    def on_tool_error(self, error: BaseException, *, run_id: Any = None, **kwargs: Any) -> None:
        # A question to a person leaves a tool as an exception, and is not a failure.
        self._tool_ended(run_id, None if isinstance(error, GraphBubbleUp) else error)

    def _tool_ended(self, run_id: Any, result: Any) -> None:
        agent, action = self._tools.pop(run_id, (None, None))
        if agent is not None:
            held, ended = self._agents[agent], {"action_id": action, "end_time": _now()}
            held.results[action] = result
            if action in held.resumed:
                held.resumed[action] |= ended
            else:
                self._write(agent, action=ended)

    # --- the end of the segment ---

    @_never_breaks_the_run
    def close(self, status: str, *, error: BaseException | None = None, messages: Any = ()) -> None:
        """End the segment: `messages` are the run's own, for what no model call was shown (a stop's last word)."""
        self._cancelled()
        # A worker with a pattern hands up its member's own messages, which are in the member's trajectory.
        calls = self._agents[self._root].actions
        self._shown(self._root, (m for m in messages if (
            m.tool_call_id in calls if m.type == "tool" else
            not any(self._key(m) in agent.written for agent in self._agents.values()))))
        for agent, held in self._agents.items():
            for began in held.resumed.values():
                self._write(agent, action=began)
            for action in list(held.results):
                self._result(agent, action, None)
        self._write(self._root, trajectory={"status": status, **({"error": _error(error)} if error else {})})
        self._stop()

    def _stop(self) -> None:
        self._stopped = True
        try:
            self._file.close()
        except Exception:
            logger.warning("harness_trajectory_close_failed", exc_info=True)

    # --- how a trajectory is written ---

    def _agent_of(self, about: dict[str, Any], *, calls_a_model: bool = False) -> str:
        """The agent a call belongs to: its thread, and the namespace of the graph the calling step is in.

        **A model called by anything but an agent's own turn is kept apart**, or its prompt would read as something
        the agent was asked: one a tool calls, and the framework's own (a summary of a long conversation)."""
        *graph, step = (about.get("langgraph_checkpoint_ns") or "").split("|")
        aside = calls_a_model and (bool(about.get("lc_source")) or not step.startswith("model:"))
        key = "|".join([about.get(RUN_THREAD) or self._thread, *graph, *([step, "aside"] if aside else [])])
        if key not in self._agents:
            self._agents[key] = _Agent(uuid.uuid5(uuid.NAMESPACE_URL, key).hex)
        return key

    def _write(self, agent: str, **payload: Any) -> None:
        record = {"type": "event", "session_id": self._session, "trajectory_id": self._agents[agent].id,
                  "event": {"event_id": uuid.uuid4().hex, "timestamp": _now(), **payload}}
        try:
            self._writer.write(record)
        except (TypeError, ValueError):  # refused before any of it is written
            self._writer.write(_as_json(record))

    def _describe(self, agent: str, about: dict[str, Any], messages: list[Any], tools: list[Any]) -> None:
        """Who the agent is, when it is first heard of, and again when it is told or offered something new."""
        held = self._agents[agent]
        new: dict[str, Any] = {}
        system = "\n\n".join(str(m.text) for m in messages if m.type == "system")
        if not held.written:
            new["name"] = about.get("lc_source") or ("model call" if agent.endswith("|aside") else
                                                     about.get("lc_agent_name") or "agent")
            new |= _set(system_instructions=system)
        elif system != held.system:
            self._write(agent, step={"source": "system", "content": [{"type": "text", "text": system}]})
        held.system = system
        offered = {spec["name"]: _set(name=spec["name"], description=spec.get("description"),
                                      input_schema=spec.get("parameters"))
                   for spec in (tool.get("function") or tool for tool in tools) if spec.get("name")}
        if offered.keys() - held.tools.keys():
            held.tools |= offered
            new["tools"] = list(held.tools.values())
        if new:
            self._write(agent, trajectory={"agent": new})

    @staticmethod
    def _key(message: Any) -> str:
        return message.id or hashlib.sha256(f"{message.type}:{message.content}".encode()).hexdigest()

    def _shown(self, agent: str, messages: Any) -> None:
        """Write what the agent was given since its last call."""
        held = self._agents[agent]
        for message in messages:
            key = self._key(message)
            if message.type == "system" or key in held.written:
                continue
            held.written.add(key)
            if message.type == "tool":
                self._result(agent, held.actions.get(message.tool_call_id, message.tool_call_id), message)
            elif message.type == "ai":  # the harness's own word: a brief it routed in code, a stop
                self._said(agent, message)
            else:
                self._write(agent, step={"source": "user", "content": _parts(message)})

    def _said(self, agent: str, message: Any, **step: Any) -> None:
        actions = [self._action(agent, call) for call in message.tool_calls]
        actions += [{**self._action(agent, {**call, "args": {"unparsed": call.get("args") or ""}}), "errored": True,
                     "error": _set(code="InvalidArguments", message=call.get("error"))}
                    for call in message.invalid_tool_calls]
        content = _parts(message) + [{"type": "action", "action_id": action["action_id"]} for action in actions]
        self._write(agent, step={"source": "agent", "content": content, **_set(actions=actions, **step)})

    def _action(self, agent: str, call: dict[str, Any]) -> dict[str, Any]:
        held, asked = self._agents[agent], call.get("id") or uuid.uuid4().hex
        action = held.actions[asked] = asked if asked not in held.named else f"{asked}#{uuid.uuid4().hex[:8]}"
        held.named.add(action)
        return {**held.resumed.pop(action, {}), "action_id": action, "type": "tool", "name": call.get("name") or "tool",
                "arguments": call.get("args") or {}}

    def _result(self, agent: str, action: str, message: Any) -> None:
        """What a call came to: the message a model was shown, or with none, what the tool itself returned."""
        returned = self._agents[agent].results.pop(action, None)
        failed = returned if isinstance(returned, BaseException) else None
        came = _message_in(returned)
        message = message or came
        output = _parts(message) if message is not None else []
        whole = came is not None and _parts(came)
        kept = {}
        if whole and whole != output:
            size = len(str(whole))
            kept = {EXTENSION: {"returned": whole} if size <= LONGEST_RETURNED else {"returned_too_long": size}}
        errored = failed is not None or getattr(message, "status", None) == "error"
        if output or errored:
            held = self._agents[agent]
            unnamed = action not in held.named and message is not None
            held.named.add(action)
            self._write(agent, action={
                "action_id": action, **({"name": message.name or "tool"} if unnamed else {}), **_set(output=output, extensions=kept),
                **({"errored": True, "error": _error(failed) if failed else {"message": str(message.text)}}
                   if errored else {})})

    def _cancelled(self, turn: Any = None) -> None:
        """End the calls that were cancelled, which no callback says: the turn's earlier attempts, or all of them."""
        for run_id in [held for held, call in self._calls.items() if turn is None or call.turn == turn]:
            self._ended_badly(self._calls.pop(run_id), None)

    def _ended_badly(self, call: _Call, error: BaseException | None) -> None:
        """A model call that gave no reply: it failed, or with no `error`, it was cancelled."""
        self._write(call.agent, step={
            "source": "agent", "start_time": call.began, "end_time": _now(),
            "stop_reason": "errored" if error else "cancelled", **({"error": _error(error)} if error else {})})


def _message_in(returned: Any) -> Any:
    """The message a tool came back with, which a dispatch puts in the state it hands up; `None` when it has none."""
    if getattr(returned, "type", None) == "tool":
        return returned
    update = getattr(returned, "update", None)
    messages = update.get("messages") if isinstance(update, dict) else None
    return messages[-1] if messages else None


def recorder_for(context: RunScope, run_id: str, *, agent: str) -> TrajectoryRecorder | None:
    """The recorder of a segment that starts now, or `None`: no folder is named, or its file could not be made."""
    folder = os.environ.get("RAG_TRAJECTORY_DIR")
    if not folder:
        return None
    from importlib.metadata import version

    from opentelemetry import trace

    from rag_wright.harness.scope import thread_key

    traced = trace.get_current_span().get_span_context()
    when = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    path = Path(folder).joinpath(*map(_folder, context.scope), _folder(run_id), f"{when}.atif-e.jsonl")
    try:
        return TrajectoryRecorder(path, session=run_id, thread=thread_key(context, run_id), agent=agent, about=_set(
            engine_version=version("rag-wright"), trace_id=f"{traced.trace_id:032x}" if traced.is_valid else None))
    except Exception:
        logger.warning("harness_trajectory_not_started", exc_info=True)
        return None
