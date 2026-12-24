"""Large results passed by reference (PS-96).

**Nothing piped one worker's result to the next.** A tool's result landed whole in the worker's context, the worker
wrote it out again in its report, DeepAgents' `task` handed that report to the orchestrator, where it stayed for every
later call, and whatever the next worker needed was written out again in a brief, read again, and written out again as
a tool's arguments. The same data went through the models three or four times, whatever the product and whatever the
model; measured on TexWright, 63% of one run's input was four dossiers carried across later turns. And a value copied by
a model is a value a model can change.

**So large data stays where it was produced, and models pass a reference to it.** A product tool's result over the
product's threshold is held, and the model is shown `{"$ref": "@h3f9a2c41d0", "holds": <its summary>}`; a worker's
report is held on the orchestrator with each large field shown as a reference. A reference names the whole result or a
part of it (`.lots`, `.lots[2]`, `.lots[].lot_id`). Passed as a tool's argument or written into a report, it becomes the
value before the tool runs or the report is read, in code; `read_result` shows a model the part it names; a reference
left in the person's answer is replaced with what it names.

**Each held result is its own item in the LangGraph store, under the run's thread, written once.** Not a key of the
run's state: LangGraph saves a changed key whole at every version, so an accumulating key would rewrite every earlier
result each time one more is held. Workers reach the same store (a nested graph uses its parent's). Held results
outlive the turn, so a follow-up in the thread can name one, and are not removed with the thread: `forget_held` is.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
from typing import Any
from weakref import WeakKeyDictionary

from langchain.agents.middleware.types import AgentMiddleware, ModelResponse
from langchain.agents.structured_output import StructuredOutputValidationError
from langchain.tools import ToolRuntime
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.types import Command
from pydantic import BaseModel, ValidationError

from rag_wright.harness.definition import HOLD_OVER
from rag_wright.harness.dispatch import DISPATCH
from rag_wright.harness.seen import SUMMARY_FIELDS

#: The tool that shows a model part of a held result.
READ = "read_result"
#: Where held results are kept in the store; the thread's id follows.
HELD_UNDER = ("rag_wright", "held")
#: Where the snapshot each worker's sandbox left is named; the thread's id follows, and the worker is the key.
SNAPSHOTS_UNDER = ("rag_wright", "sandbox_snapshots")
#: The store made for each in-memory checkpointer, for as long as that lives: an agent built anew to resume a run finds
#: what the run held.
_STORES: WeakKeyDictionary[Any, Any] = WeakKeyDictionary()

#: `@` and an id, then `.field`, `[n]` one item, `[]` every item.
_REFERENCE = re.compile(r"@(h[0-9a-f]{10})((?:\.[A-Za-z_]\w*(?:\[\d*\])?)*)")
_STEP = re.compile(r"\.([A-Za-z_]\w*)(\[\d*\])?")
_FIELD = re.compile(r"[A-Za-z_]\w*")

#: What a model is told, on a call whose context holds a reference.
EXPLAINED = (
    "**Results held by reference.** A large result is shown as "
    '{"$ref": "@h3f9a2c41d0", "holds": <what it holds>}: the harness holds it, unchanged. A reference counts as given '
    "to you, as an identifier a tool returned does. Name a reference to hand it on: `@h3f9a2c41d0` is the whole "
    "result, `.lots` a field, `.lots[2]` one item, `.lots[].lot_id` that field of every item. Put a reference in a "
    "brief, a report or an answer rather than the values it names. Pass a reference as a tool's argument, whole and "
    "exactly as written, and the tool receives the value. `read_result` shows you the part you name; read only what "
    "you need.")


class UnknownReference(LookupError):
    """A reference that names nothing held."""


def held_namespace(thread_id: str) -> tuple[str, ...]:
    """The store namespace a thread's held results are kept under."""
    return (*HELD_UNDER, thread_id or "-")


def snapshot_namespace(thread_id: str) -> tuple[str, ...]:
    """The store namespace the snapshots of a thread's sandboxes are named under."""
    return (*SNAPSHOTS_UNDER, thread_id)


def _draw() -> str:
    """A new reference id: random, so it does not rest on a provider making its tool-call ids unique."""
    return "h" + secrets.token_hex(5)


def _thread(config: Any = None) -> str:
    """The run's thread id, from the config given or the one the current graph step runs under."""
    if config is None:
        from langgraph.config import get_config

        try:
            config = get_config()
        except RuntimeError:
            return ""
    return str(((config or {}).get("configurable") or {}).get("thread_id") or "")


class Shelf:
    """One thread's held results in the store: each its own item, written once and never rewritten."""

    def __init__(self, store: Any, thread_id: str) -> None:
        self._store = store
        self.namespace = held_namespace(thread_id)

    @classmethod
    def of(cls, store: Any, config: Any = None) -> Shelf | None:
        return cls(store, _thread(config)) if store is not None else None

    def hold(self, value: Any, holds: str) -> str:
        ref = _draw()
        while self._store.get(self.namespace, ref) is not None:
            ref = _draw()
        self._store.put(self.namespace, ref, {"value": value, "holds": holds}, index=False)
        return ref

    def values(self, ids: set[str]) -> dict[str, Any]:
        found = {ref: self._store.get(self.namespace, ref) for ref in ids}
        return {ref: item.value["value"] for ref, item in found.items() if item is not None}

    def listing(self, limit: int = 20) -> list[tuple[str, str]]:
        return [(item.key, item.value.get("holds", "")) for item in self._store.search(self.namespace, limit=limit)]


def forget_held(store: Any, thread_id: str) -> int:
    """Remove a thread's held results from `store`, and say how many; for a product to run where it removes a thread. The
    names of its sandboxes' snapshots go too; the snapshots are the provider's."""
    for item in store.search(snapshot_namespace(thread_id), limit=100):
        store.delete(item.namespace, item.key)
    namespace, gone = held_namespace(thread_id), 0
    while items := store.search(namespace, limit=100):
        for item in items:
            store.delete(namespace, item.key)
        gone += len(items)
    return gone


async def aforget_held(store: Any, thread_id: str) -> int:
    """`forget_held` on an async store."""
    for item in await store.asearch(snapshot_namespace(thread_id), limit=100):
        await store.adelete(item.namespace, item.key)
    namespace, gone = held_namespace(thread_id), 0
    while items := await store.asearch(namespace, limit=100):
        for item in items:
            await store.adelete(namespace, item.key)
        gone += len(items)
    return gone


def store_for_holding(definition: Any, store: Any, checkpointer: Any) -> Any:
    """The store held results go in: the product's, or an in-memory one for a run that is itself only in memory.

    **A durable run needs a durable store.** A run on a durable checkpointer with an in-memory store would resume and
    find its references naming nothing, so it is refused, naming both ways out, rather than given one silently.
    """
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.store.memory import InMemoryStore

    if store is not None or getattr(definition, "hold_over", None) is None:
        return store
    if checkpointer is None or checkpointer is True:
        return InMemoryStore()
    if isinstance(checkpointer, InMemorySaver):
        return _STORES.setdefault(checkpointer, InMemoryStore())
    raise ValueError(
        "large results are held by reference in the LangGraph store (PS-96), and this run's checkpointer is durable "
        "while no `store=` was passed: pass a durable store (for example `PostgresStore`), or set "
        "`AgentDefinition.hold_over=None` to show every result in full")


def ids_in(value: Any) -> set[str]:
    """The reference ids `value` mentions anywhere."""
    return {match.group(1) for match in _REFERENCE.finditer(json.dumps(value, default=str))}


def mentions_a_reference(value: Any) -> bool:
    return bool(ids_in(value))


def selected(held: dict[str, Any], reference: str) -> Any:
    """The value `reference` names in `held` (`{id: value}`), or `UnknownReference`."""
    match = _REFERENCE.fullmatch(reference.strip())
    if match is None or match.group(1) not in held:
        raise UnknownReference(reference)
    try:
        return _walk(held[match.group(1)], _STEP.findall(match.group(2)))
    except (KeyError, IndexError, TypeError) as exc:
        raise UnknownReference(reference) from exc


def _walk(value: Any, steps: list[tuple[str, str]]) -> Any:
    if not steps:
        return value
    (name, bracket), rest = steps[0], steps[1:]
    value = value[name]
    if not bracket:
        return _walk(value, rest)
    if bracket == "[]":
        return [_walk(item, rest) for item in value]
    return _walk(value[int(bracket[1:-1])], rest)


def resolved(value: Any, held: dict[str, Any]) -> Any:
    """`value` with each reference in it replaced by what it names.

    A string that is a reference becomes the value, typed; a reference inside a longer string becomes its text, and
    is left as written when it names nothing held, since it may be something else that looks like one. A list holding
    a single reference to a list becomes that list, which is how a model passes a reference where a list is asked.
    """
    if isinstance(value, str):
        if _REFERENCE.fullmatch(value.strip()):
            return selected(held, value)
        return _REFERENCE.sub(lambda m: _inline(held, m.group(0)), value)
    if isinstance(value, list):
        if len(value) == 1 and isinstance(value[0], str) and _REFERENCE.fullmatch(value[0].strip()):
            one = selected(held, value[0])
            return one if isinstance(one, list) else [one]
        return [resolved(item, held) for item in value]
    if isinstance(value, dict):
        return {key: resolved(item, held) for key, item in value.items()}
    return value


def _inline(held: dict[str, Any], reference: str) -> str:
    try:
        value = selected(held, reference)
    except UnknownReference:
        return reference
    return value if isinstance(value, str) else json.dumps(value, default=str)


def received(args: dict[str, Any], store: Any, config: Any = None) -> dict[str, Any] | None:
    """`args` as a tool received them, or `None` when they name no held result; never raises (the recorder's)."""
    shelf = Shelf.of(store, config)
    if shelf is None or not mentions_a_reference(args):
        return None
    try:
        return resolved(args, shelf.values(ids_in(args)))
    except UnknownReference:
        return None


def summary_of(value: Any) -> str:
    """What a held result holds: its own summary when it states one, else its shape, so a model can plan with it."""
    if isinstance(value, dict):
        for name in SUMMARY_FIELDS:
            said = value.get(name)
            if isinstance(said, str) and said.strip():
                return said
    if isinstance(value, list):
        fields = sorted({key for item in value if isinstance(item, dict) for key in item})
        return f"{len(value)} items" + (f", each with {', '.join(fields)}" if fields else "")
    if isinstance(value, dict):
        return f"{len(value)} field{'' if len(value) == 1 else 's'}: {', '.join(list(value)[:12])}"
    return f"{len(str(value))} characters"


def signpost(shelf: Shelf | None, reference: str) -> str:
    """What a model is told when a reference names nothing: what is held, and how a reference is written."""
    kept = "; ".join(f"@{ref} ({holds})" for ref, holds in (shelf.listing() if shelf else [])) or "nothing yet"
    return (f"{reference} names no result held in this run. Held: {kept}. A reference is @ and an id, then .field, "
            "[n] for one item or [] for every item.")


def _shown(value: Any) -> str:
    """What a reference in the person's answer is replaced with: a value in place, a list one item per line, an
    object one `field: value` per line. Plain lines, not JSON: the person reads it."""
    if isinstance(value, list):
        return "\n" + "\n".join(f"- {_line(item)}" for item in value)
    if isinstance(value, dict):
        return "\n" + "\n".join(f"{key}: {_line(item)}" for key, item in value.items())
    return str(value)


def _line(value: Any) -> str:
    if isinstance(value, dict):
        return ", ".join(f"{key}: {item}" for key, item in value.items())
    return str(value)


def answered(text: str, shelf: Shelf | None) -> str:
    """`text` with each reference that names a held result replaced by what it names; any other left as written."""
    if shelf is None or not _REFERENCE.search(text):
        return text
    held = shelf.values(ids_in(text))

    def value(match: re.Match[str]) -> str:
        try:
            return _shown(selected(held, match.group(0)))
        except UnknownReference:
            return match.group(0)

    return _REFERENCE.sub(value, text)


def _read(reference: str, runtime: ToolRuntime) -> str:
    shelf = Shelf.of(runtime.store, runtime.config)
    try:
        return json.dumps(selected(shelf.values(ids_in(reference)) if shelf else {}, reference), default=str)
    except UnknownReference:
        return signpost(shelf, reference)


async def _aread(reference: str, runtime: ToolRuntime) -> str:
    return await asyncio.to_thread(_read, reference, runtime)


read_result = StructuredTool.from_function(
    func=_read, coroutine=_aread, name=READ,
    description=("Read the part of a result held by reference that you need, such as `@h3f9a2c41d0.lots[2]` or "
                 "`@h3f9a2c41d0.lots[].lot_id`. Name only what you need: the whole of a large result is rarely it."))


def _parsed(content: str) -> Any:
    try:
        return json.loads(content)
    except ValueError:
        return content


class PassByReference(AgentMiddleware):
    """Holds a tier's large results and resolves the references it is handed; one per tier.

    **Outer of the tier's run record** (`seen.RememberWhatWasCalled`), so a repeat is recognised by the values a tool
    receives, not by the reference a model wrote: two references naming the same values are one question. And outer
    of the tier's recording and grading, so they see what the model was shown and said, while the person is given
    values.

    - `product`: the product's tools on this tier; a large result of one is held where it runs.
    - `in_full`: tools whose results are always shown in full.
    - `reports`: the orchestrator's: each worker's report is held, with its large fields shown as references.
    - `answers`: the chat-manager's: a reference left in its answer is replaced with what it names.
    """

    def __init__(self, *, over: int = HOLD_OVER, product: frozenset[str] = frozenset(),
                 in_full: frozenset[str] = frozenset(), reports: bool = False, answers: bool = False) -> None:
        super().__init__()
        self.tools = [read_result]
        self._over = over
        self._product = product - in_full
        self._reports = reports
        self._answers = answers

    # --- tool calls: resolve the arguments, hold the result --------------------------------------------------------

    def wrap_tool_call(self, request: Any, handler: Any) -> Any:
        shelf = Shelf.of(request.runtime.store, request.runtime.config)
        resolved_request, refusal = self._resolve(request, shelf)
        if refusal is not None:
            return refusal
        return self._hold(request, handler(resolved_request), shelf)

    async def awrap_tool_call(self, request: Any, handler: Any) -> Any:
        shelf = Shelf.of(request.runtime.store, request.runtime.config)
        resolved_request, refusal = await asyncio.to_thread(self._resolve, request, shelf)
        if refusal is not None:
            return refusal
        return await asyncio.to_thread(self._hold, request, await handler(resolved_request), shelf)

    def _resolve(self, request: Any, shelf: Shelf | None) -> tuple[Any, ToolMessage | None]:
        """The request with its references made values; or, for one that names nothing, the signpost instead."""
        call = request.tool_call
        args = call.get("args") or {}
        # A brief keeps its references: the worker it starts passes them on, and the data reaches no model.
        if call.get("name") in (READ, DISPATCH) or not mentions_a_reference(args):
            return request, None
        try:
            values = resolved(args, shelf.values(ids_in(args)) if shelf else {})
        except UnknownReference as unknown:
            return request, ToolMessage(content=signpost(shelf, str(unknown)), tool_call_id=call.get("id", ""),
                                        name=call.get("name", ""))
        return request.override(tool_call={**call, "args": values}), None

    def _hold(self, request: Any, result: Any, shelf: Shelf | None) -> Any:
        name = request.tool_call.get("name")
        if shelf is None:
            return result
        if name == DISPATCH:
            return self._held_report(result, shelf) if self._reports else result
        if name in self._product:
            return self._held_result(result, shelf)
        return result

    def _held_result(self, result: Any, shelf: Shelf) -> Any:
        """A large tool result held, and shown as a reference with its summary."""
        # A served repeat says it is one, and a failure is the model's to read: holding either would hide it.
        if (not isinstance(result, ToolMessage) or not isinstance(result.content, str) or result.status == "error"
                or len(result.content) <= self._over
                or (isinstance(result.artifact, dict) and "served_from_record" in result.artifact)):
            return result
        value = _parsed(result.content)
        holds = summary_of(value)
        ref = shelf.hold(value, holds)
        return result.model_copy(update={"content": json.dumps({"$ref": f"@{ref}", "holds": holds})})

    def _held_report(self, result: Any, shelf: Shelf) -> Any:
        """A worker's report held, and shown with each large field a reference; a small report as it came."""
        update = result.update if isinstance(result, Command) and isinstance(result.update, dict) else None
        messages = (update or {}).get("messages") or ([result] if isinstance(result, ToolMessage) else [])
        message = next((m for m in messages if isinstance(m, ToolMessage)), None)
        report = _parsed(str(message.content)) if message is not None else None
        if not isinstance(report, dict):
            return result
        large = {name for name, value in report.items()
                 if _FIELD.fullmatch(name) and len(json.dumps(value, default=str)) > self._over}
        if not large:
            return result
        ref = shelf.hold(report, summary_of(report))
        view = {"$ref": f"@{ref}", **{name: ({"$ref": f"@{ref}.{name}", "holds": summary_of(value)}
                                              if name in large else value) for name, value in report.items()}}
        shown = message.model_copy(update={"content": json.dumps(view, default=str)})
        if update is None:
            return shown
        return Command(graph=result.graph, goto=result.goto, resume=result.resume,
                       update={**update, "messages": [shown if m is message else m for m in messages]})

    # --- model calls: explain, resolve a report, answer with values ------------------------------------------------

    def wrap_model_call(self, request: Any, handler: Any) -> Any:
        request = _told(request)
        try:
            response, failed = handler(request), None
        except StructuredOutputValidationError as exc:
            response, failed = None, exc
        return self._finished(request, response, failed, Shelf.of(request.runtime.store))

    async def awrap_model_call(self, request: Any, handler: Any) -> Any:
        request = _told(request)
        try:
            response, failed = await handler(request), None
        except StructuredOutputValidationError as exc:
            response, failed = None, exc
        shelf = Shelf.of(request.runtime.store)  # the thread is read here, in the graph's own context
        return await asyncio.to_thread(self._finished, request, response, failed, shelf)

    def _finished(self, request: Any, response: Any, failed: Any, shelf: Shelf | None) -> Any:
        reported = _report_resolved(request, response, failed, shelf)
        if reported is not None:
            return reported
        if failed is not None:
            raise failed
        if not self._answers or shelf is None:
            return response
        return ModelResponse(
            result=[m.model_copy(update={"content": answered(m.content, shelf)})
                    if isinstance(m, AIMessage) and not m.tool_calls and isinstance(m.content, str) else m
                    for m in response.result],
            structured_response=response.structured_response)


def _told(request: Any) -> Any:
    """The request with `EXPLAINED` added to its system prompt, when a reference is in its context."""
    if not any(_REFERENCE.search(str(getattr(m, "content", "") or "")) for m in request.messages or []):
        return request
    system = request.system_message
    text = f"{system.content}\n\n{EXPLAINED}" if system is not None and system.content else EXPLAINED
    return request.override(system_message=SystemMessage(content=text))


def _report_resolved(request: Any, response: Any, failed: Any, shelf: Shelf | None) -> ModelResponse | None:
    """A worker's report that names held results, read with their values; `None` when it names none.

    **Here, after the library has parsed it**, because a report is parsed inside the innermost model handler, where no
    middleware reaches: a field typed as a list does not accept a reference, and one typed as text would keep it. So the
    report as written is read again, with its references made values, against the worker's own report schema. Both ways
    a provider returns structured output are read: a tool call named after the schema, and JSON content.
    """
    schema = getattr(request.response_format, "schema", request.response_format)
    if shelf is None or not (isinstance(schema, type) and issubclass(schema, BaseModel)):
        return None
    output = failed.ai_message if failed is not None else next(
        (m for m in response.result if isinstance(m, AIMessage)), None)
    if output is None:
        return None
    call = next((c for c in output.tool_calls if c["name"] == schema.__name__), None)
    written = call["args"] if call is not None else (_parsed(output.content) if isinstance(output.content, str)
                                                     and not output.tool_calls else None)
    if not isinstance(written, dict) or not mentions_a_reference(written):
        return None
    try:
        report = schema.model_validate(resolved(written, shelf.values(ids_in(written))))
    except UnknownReference as unknown:
        if call is None:
            return None
        return ModelResponse(result=[output, ToolMessage(content=signpost(shelf, str(unknown)), tool_call_id=call["id"],
                                                         name=call["name"])], structured_response=None)
    except ValidationError:
        return None
    if call is None:
        return ModelResponse(result=[output], structured_response=report)
    # The report as written, references and all: the values are in the structured response, not in this context.
    said = ToolMessage(content=f"Returning structured response: {json.dumps(written, default=str)}",
                       tool_call_id=call["id"], name=call["name"])
    return ModelResponse(result=[output, said], structured_response=report)


def by_reference(definition: Any, **tier: Any) -> list:
    """This tier's `PassByReference`, or none when the product turned holding off (`hold_over=None`)."""
    over = getattr(definition, "hold_over", None)
    if over is None:
        return []
    return [PassByReference(over=over, in_full=frozenset(getattr(definition, "shown_in_full", frozenset())), **tier)]
