"""A worker may act by writing code: programmatic tool calling and CodeAct (ADR-0161).

**Code-acting is a setting, not an engine per mode.** `CodeActing` names what the code reaches and where it runs; the
modes are presets over it:

- `react`, the default: tools, one call a model turn. No interpreter.
- `ptc`: the worker keeps its tools and also has `eval`, a program that may call them, so a loop over forty reads is
  one model turn and only what the program returns enters the context.
- `codeact`: the worker acts only through `eval`; its tools are reachable from code alone.
- `rlm`: `codeact` plus a sub-model call from code, `llm_query` and `llm_query_batch` (`rag_wright.api.SubQueries`, the
  one the engine's RLM capabilities use): the input stays data in the program, and the model is asked about the pieces
  it chooses. Each sub-call is one of the tier's model calls, refused past its share; a batch streams its progress.

Two runtimes: `quickjs` (`langchain_quickjs`), JavaScript in-process with no filesystem, network, shell or clock -- the
code reaches only what is bridged to it; and `sandbox`, Python in a named sandbox profile, whose programs reach the
worker's tools through the Python tool bridge (`rag_wright.harness.sandbox`).

**A call made from code is the harness's call.** The interpreter's bridge invokes a tool directly, past the agent's tool
node, so every tool middleware the worker carries would be skipped: the run's call record, its budget, its error policy,
its decisions. Each tool is therefore bridged through the worker's own tool middleware, in the order the agent applies
it. The one exception is holding a large result by reference: a program needs the value, not a reference to it.

**A result crosses into QuickJS whole.** The interpreter copies a value into a program cell by cell, slowly, and outside
the program's time limit; so a table or a list crosses as one JSON text (`rag_wright.harness.packing`).

**Code reaches only the worker's own tools.** A tier's program cannot call a tool its tier does not hold, so the
orchestrator still runs nothing (and a worker cannot reach another worker's operations).

**The mode is gated by the model.** A model profile lists the modes its model may use (`code_modes`); a model that
codes poorly does worse acting by code, so a mode its profile does not list falls back to `react`, with a warning.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Literal

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.constants import TAG_NOSTREAM
from langgraph.prebuilt import ToolRuntime

logger = logging.getLogger(__name__)

Mode = Literal["react", "ptc", "codeact", "rlm"]
MODES: tuple[str, ...] = ("react", "ptc", "codeact", "rlm")
RUNTIMES: tuple[str, ...] = ("quickjs", "sandbox")


@dataclass(frozen=True, slots=True)
class CodeActing:
    """How a worker may act by writing code. The default is no code at all."""

    mode: Mode = "react"
    #: Where the code runs: `quickjs`, JavaScript in-process with no ambient capabilities, or `sandbox`, Python in the
    #: named sandbox profile (`sandbox=`).
    runtime: str = "quickjs"
    #: The sandbox profile a `sandbox` runtime runs in.
    sandbox: str | None = None
    #: The most tool calls one program may make; the next one fails inside the program, which is told why.
    calls_per_program: int = 50
    #: How long one program may run.
    timeout_s: float = 10.0
    #: How much memory one program's interpreter may use.
    memory_mb: int = 64
    #: `rlm`: the model `llm_query` asks (a model id, through the seam); `None` asks the worker's own model.
    sub_model: str | None = None
    #: `rlm`: how many of a batch's sub-calls are in flight at once.
    sub_concurrency: int = 8

    def __post_init__(self) -> None:
        if self.mode not in MODES:
            raise ValueError(f"code-acting mode {self.mode!r} is not one of {MODES}")
        if self.runtime not in RUNTIMES:
            raise ValueError(f"code-acting runtime {self.runtime!r} is not one of {RUNTIMES}")
        if self.runtime == "sandbox" and not self.sandbox:
            raise ValueError("a sandbox runtime names its profile: CodeActing(runtime='sandbox', sandbox=...)")
        if self.calls_per_program < 1 or self.timeout_s <= 0 or self.memory_mb < 1 or self.sub_concurrency < 1:
            raise ValueError("calls_per_program, timeout_s, memory_mb and sub_concurrency must be positive")


def code_mode_for(acting: CodeActing, profile: Any) -> str:
    """The mode `acting` runs in on a model with `profile`: its own when the profile allows it, else `react`.

    `profile` is `None` for a model passed in rather than configured (a test, an eval): it has no profile to say
    otherwise, and whoever passed it chose it, so its mode is trusted.
    """
    if acting.mode == "react" or profile is None or acting.mode in profile.code_modes:
        return acting.mode
    logger.warning("model %s is not measured to act by %s (its profile allows %s); the worker acts by react",
                   profile.model_id, acting.mode, sorted(profile.code_modes))
    return "react"


def code_profile(model: Any, model_id: str | None) -> Any:
    """The profile that gates a worker's mode: `None` for a model passed in (it has none), else its id's profile."""
    if model is not None or not model_id:
        return None
    from rag_wright.api import profile_for

    return profile_for(model_id)


def sub_model_for(spec: dict[str, Any], *, model: Any, model_id: str | None, settings: Any) -> Any:
    """What `llm_query` asks, built when first called: the setting's `sub_model`, else the model passed in, else the
    worker's own model id, else the product's."""
    acting: CodeActing | None = spec.get("code_acting")
    chosen = acting.sub_model if acting is not None else None
    if chosen is None and model is not None:
        return model
    from rag_wright.harness.models import agent_chat_model

    return lambda: agent_chat_model(settings, chosen or spec.get("model_id") or model_id)


def with_its_code(spec: dict[str, Any], *, profile: Any, sub_model: Any = None) -> dict[str, Any]:
    """The worker's spec as the library takes it: its `code_acting` made into an interpreter, or dropped.

    **Applied last**, once every builder has added its middleware, so a bridged call passes through all of it.
    `sub_model` is what an `rlm` worker's `llm_query` asks (`sub_model_for`).
    """
    acting: CodeActing | None = spec.get("code_acting")
    own = {key: value for key, value in spec.items() if key != "code_acting"}
    if acting is None:
        return own
    mode = code_mode_for(acting, profile)
    if mode == "react":
        return own
    if mode == "rlm":
        if sub_model is None:
            raise ValueError(f"worker {own['name']!r} acts by rlm, so it needs the model its llm_query asks")
        own, mode = {**own, "tools": [*own.get("tools", []), *_sub_queries(own, acting, sub_model)]}, "codeact"
    if acting.runtime == "sandbox":
        return _sandboxed(own, acting, mode)
    from langchain_quickjs import CodeInterpreterMiddleware

    from rag_wright.harness.packing import packing, unpacking

    middleware = list(own.get("middleware", []))
    tools = list(own.get("tools", []))
    bridged = [packing(bridge(tool, middleware)) for tool in tools]
    interpreter = CodeInterpreterMiddleware(ptc=bridged or None, subagents=False, timeout=acting.timeout_s,
                                            memory_limit=acting.memory_mb * 1024 * 1024,
                                            max_ptc_calls=acting.calls_per_program)
    interpreter.tools = [_naming_its_limit(unpacking(program), acting.timeout_s) for program in interpreter.tools]
    return {**own, "tools": [] if mode == "codeact" else tools, "middleware": [*middleware, interpreter]}


def _naming_its_limit(program: BaseTool, timeout_s: float) -> BaseTool:
    """The interpreter's `eval`, which tells the model when its program ran out of time.

    The library calls a program stopped by its limit after an `await` a deadlock, and says to look for a missing
    resolver. A real deadlock before the limit has passed keeps the library's words. One after it, behind a slow tool,
    cannot be told from the limit, so the message names both.
    """
    run = program.coroutine  # type: ignore[attr-defined]

    async def timed(runtime: Any, code: str) -> Any:
        began = time.monotonic()
        message = await run(runtime=runtime, code=code)
        printed, deadlock, _ = message.content.rpartition('<error type="Deadlock">')
        if not deadlock or not message.content.endswith("</error>") or time.monotonic() - began < timeout_s:
            return message
        return message.model_copy(update={"content": (
            f'{printed}<error type="Timeout">The program was stopped: it ran past its limit of {timeout_s:g} s, not '
            "counting its waits for tools. Do less in one program. (If it cannot have run that long, it awaits a "
            "promise that nothing resolves.)</error>")})

    timed.__annotations__ = dict(run.__annotations__)
    return program.model_copy(update={"coroutine": timed})


def _sub_queries(spec: dict[str, Any], acting: CodeActing, model: Any) -> list[BaseTool]:
    """`llm_query` and `llm_query_batch` for an `rlm` worker's programs: each sub-call is one of the tier's model calls,
    refused past its share, and a batch's progress is streamed as `{"progress": {...}}`."""
    from rag_wright.api import SubQueries

    queries = SubQueries(model, concurrency=acting.sub_concurrency)
    tally = next((m for m in spec.get("middleware", []) if type(m).__name__ == "SpendTheRunBudget"), None)

    def meter(runtime: ToolRuntime) -> Any:
        return tally.meter(_dispatch_of(runtime.config)[0]) if tally is not None else None

    def progress(runtime: ToolRuntime) -> Any:
        def told(done: int, total: int) -> None:
            if runtime.stream_writer is not None:
                runtime.stream_writer({"progress": {"of": "llm_query_batch", "worker": spec["name"], "done": done,
                                                    "total": total}})
        return told

    async def llm_query(prompt: str, runtime: ToolRuntime) -> str:
        return await queries.query(prompt, meter=meter(runtime))

    async def llm_query_batch(prompts: list[str], runtime: ToolRuntime) -> list[str]:
        return await queries.batch(prompts, meter=meter(runtime), progress=progress(runtime))

    made = []
    for function, engine in zip((llm_query, llm_query_batch), queries.tools()):
        function.__annotations__["runtime"] = ToolRuntime
        made.append(StructuredTool.from_function(coroutine=function, name=engine.name, description=engine.description))
    return made


def _sandboxed(spec: dict[str, Any], acting: CodeActing, mode: str) -> dict[str, Any]:
    """The worker with `run_python`, its programs run in one sandbox per dispatch of the named profile and calling
    the worker's tools through the Python tool bridge. In `ptc` the worker keeps its tools too; in `codeact` it acts
    only through programs."""
    from rag_wright.api import sandbox_profile
    from rag_wright.harness.sandbox import SandboxedPython

    profile = sandbox_profile(acting.sandbox or "")
    middleware, tools = list(spec.get("middleware", [])), list(spec.get("tools", []))
    tally = next((m for m in middleware if type(m).__name__ == "SpendTheRunBudget"), None)
    python = SandboxedPython(profile, worker=spec["name"], spent=getattr(tally, "_spent", None))
    bridged = {tool.name: bridge(tool, middleware) for tool in tools}

    async def run_python(code: str, runtime: ToolRuntime) -> dict:
        run, dispatch = _dispatch_of(runtime.config)
        callable_tools = {name: _called(tool, runtime) for name, tool in bridged.items()}
        return await python.run(code, run=run, dispatch=dispatch, tools=callable_tools,
                                calls=acting.calls_per_program)

    run_python.__annotations__["runtime"] = ToolRuntime
    run_python.__doc__ = (f"Run a Python program in a sandbox ({_described(profile)}). Files the program writes "
                          f"under /outputs are saved and their locations returned; files elsewhere stay for this "
                          f"task's later programs. Returns its exit code, stdout, stderr and outputs."
                          + _tools_described(tools, acting.calls_per_program))
    tool = StructuredTool.from_function(coroutine=run_python, name="run_python")
    return {**spec, "tools": [*(tools if mode == "ptc" else []), tool],
            "middleware": [*middleware, _CloseTheSandbox(python)]}


def _called(tool: BaseTool, runtime: ToolRuntime) -> Any:
    async def call(args: dict[str, Any]) -> Any:
        return await tool.coroutine(runtime=runtime, **args)  # type: ignore[attr-defined]
    return call


def _tools_described(tools: list[BaseTool], calls: int) -> str:
    if not tools:
        return ""
    listed = "; ".join(f"{t.name}({', '.join(t.args)}): {(t.description or '').strip().splitlines()[0]}"
                       if t.description else f"{t.name}({', '.join(t.args)})" for t in tools)
    return (f" The program may call this task's tools by keyword, e.g. `from tools import {tools[0].name}`; each "
            f"returns the tool's value or raises tools.ToolError, at most {calls} calls a program. Tools: {listed}.")


def _described(profile: Any) -> str:
    network = "no network" if profile.network == "blocked" else "network to " + ", ".join(profile.network)
    gpu = f", a {profile.gpu} GPU" if profile.gpu else ""
    return f"{profile.cpu:g} CPU, {profile.memory_mb} MB{gpu}, {network}, {profile.program_timeout_s}s a program"


def _dispatch_of(config: Any) -> tuple[str, str]:
    """The run (its thread) and this dispatch of the worker: the worker graph's own namespace, the same for every
    node inside one dispatch and different for the next."""
    configurable = (config or {}).get("configurable", {})
    namespace = str(configurable.get("checkpoint_ns", ""))
    parts = namespace.split("|")
    return str(configurable.get("thread_id", "")), "|".join(parts[:-1]) if len(parts) > 1 else namespace


class _CloseTheSandbox(AgentMiddleware):
    """Closes the dispatch's sandbox when the worker's dispatch ends (snapshotting it first if the profile says so)."""

    def __init__(self, python: Any) -> None:
        super().__init__()
        self._python = python

    async def aafter_agent(self, state: Any, runtime: Any) -> None:
        from langgraph.config import get_config

        run, dispatch = _dispatch_of(get_config())
        await self._python.close(run=run, dispatch=dispatch)


def bridge(tool: BaseTool, middleware: list[Any]) -> BaseTool:
    """`tool` as a program calls it: through the worker's tool middleware, outermost first, returning its value.

    The wrapper takes the run's `runtime`, which the interpreter injects into a tool that names one, so each
    middleware sees the same request a tool node would hand it.
    """
    wrapping = [m for m in middleware if _wraps_tool_calls(m) and type(m).__name__ != "PassByReference"]

    async def call(runtime: ToolRuntime, **args: Any) -> Any:
        from langchain.agents.middleware.types import ToolCallRequest

        produced: dict[str, Any] = {}
        call_id = runtime.tool_call_id

        async def run_it(request: Any) -> ToolMessage:
            given = dict(request.tool_call["args"])
            if "runtime" in getattr(tool, "_injected_args_keys", frozenset()):
                given["runtime"] = request.runtime
            # The interpreter calls from a thread of its own, where the run's callbacks are lost: without them a
            # program's model calls reached neither Langfuse nor the run's trajectory (AT-2).
            config = request.runtime.config or {}
            produced["value"] = value = await tool.arun(
                given, callbacks=config.get("callbacks"), metadata=config.get("metadata"),
                tags=[TAG_NOSTREAM])  # what a program asks a model is not the agent talking
            produced["reply"] = ToolMessage(content=value if isinstance(value, str) else json.dumps(value, default=str),
                                            name=tool.name, tool_call_id=call_id)
            return produced["reply"]

        handler = run_it
        for outer in reversed(wrapping):
            handler = _layer(outer, handler)
        from rag_wright.harness.seen import FROM_CODE

        request = ToolCallRequest(tool_call={"name": tool.name, "args": args, "id": call_id, "type": "tool_call",
                                             FROM_CODE: True},  # kept on the record, never served from it
                                  tool=tool, state=runtime.state, runtime=runtime)
        message = await handler(request)
        if getattr(message, "status", None) == "error":
            raise RuntimeError(str(message.content))
        # The tool ran and nothing replaced its reply (a served repeat, a refusal): the program gets the value itself.
        if message is produced.get("reply"):
            return produced["value"]
        return getattr(message, "content", message)

    # Resolved, not the string postponed annotations leave: LangChain reads the signature to find what it injects.
    call.__annotations__["runtime"] = ToolRuntime
    return _Bridged(name=tool.name, description=tool.description, args_schema=tool.args_schema, coroutine=call)


class _Bridged(StructuredTool):
    """A bridged tool, which keeps the injected `runtime` when the tool it wraps takes no arguments.

    `BaseTool._to_args_and_kwargs` calls a tool whose schema has no fields with nothing at all, so the runtime the
    interpreter injected was dropped and a no-argument tool failed from code (`langchain_core/tools/base.py`, the
    "StructuredTool with no args" branch). A tool with arguments keeps it through `_parse_input`.
    """

    def _to_args_and_kwargs(self, tool_input: Any, tool_call_id: str | None) -> tuple[tuple, dict[str, Any]]:
        args, kwargs = super()._to_args_and_kwargs(tool_input, tool_call_id)
        if isinstance(tool_input, dict) and "runtime" in tool_input and "runtime" not in kwargs:
            kwargs = {**kwargs, "runtime": tool_input["runtime"]}
        return args, kwargs


def _layer(middleware: Any, handler: Any) -> Any:
    async def layered(request: Any) -> Any:
        return await middleware.awrap_tool_call(request, handler)
    return layered


def _wraps_tool_calls(middleware: Any) -> bool:
    own = type(middleware).awrap_tool_call
    return own is not AgentMiddleware.awrap_tool_call
