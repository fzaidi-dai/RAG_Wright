"""What a product declares to build an agent on the substrate -- and nothing the substrate can derive (PS-32).

These are the types a product FILLS, so they belong to the public tier: a product imports them from
`rag_wright.harness` rather than copying another product's. The substrate reads a definition through these fields
only; everything else about the tiers follows from them:

- `surface` -- which operations an agent may call, and how each binds (`ToolSurface`)
- `workers` -- the roster the orchestrator may dispatch, which between them hold every exposed operation

The chat-manager holds no product tool and the orchestrator calls none (ADR-0160), so there is no split to declare:
an exposed operation no worker holds is refused when the agent is built.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

#: The default threshold for holding a result by reference (PS-96): a product tool's result, or a worker report's field,
#: longer than this as JSON is held, and the model shown a reference with a summary. About a thousand tokens: a page
#: of a table is held, a count or a short answer is not.
HOLD_OVER = 4000


@runtime_checkable
class ToolSurface(Protocol):
    """What a product offers an agent run, and the two things the substrate asks about it."""

    def build(self, context: Any, resources: Any, *, only: Any = None) -> list[Any]:
        """This run's bound tools, or just the named ones. Bound to the run's own scope, so a tool never takes a
        scope argument the model could name. `only` filters the registry (not a built list), so each worker gets
        the same bound objects from the same factories."""
        ...

    @property
    def exposed_names(self) -> set[str]:
        """The operations the model may call, each held by a worker; the product decides what is on it."""
        ...


@dataclass(frozen=True, slots=True)
class AgentPrompts:
    """Every word a product says to its model: the tier prompts, the memory line and the authored skills.

    **Frozen**: a prompt a middleware could edit mid-run is one where two turns were given different instructions.
    """

    #: What this product adds to the chat-manager's prompt: its vocabulary, its screens, what it declines. The role
    #: itself -- talk, ask, delegate, relay -- is the engine's (`CHAT_MANAGER_PROMPT`) and comes first.
    chat: str
    #: The orchestrator's, with the product's worker roster already interpolated into it.
    orchestrator: str
    #: One line of guidance about the agent's own memory, shown above whatever is in it.
    memory: str
    #: `{published path: text}` -- the procedures a tier may read when they apply.
    skills: dict[str, str]
    #: The paragraph that introduces the skills above.
    skills_preamble: str
    #: The signpost a wrong filesystem call is answered with by default (it names the product's own tools). Every
    #: tier reads it, workers included, so it names no route only one tier has (a worker cannot delegate).
    not_a_filesystem: str
    #: The signpost for a filesystem search plainly hunting the subject documents (a path or pattern ending in
    #: one of `subject_file_endings`): it says where those documents ARE, rather than where they are not.
    looking_for_subjects: str
    #: File extensions that mean "this model is hunting the subject documents it was shown", not notes.
    subject_file_endings: tuple[str, ...]
    #: What a worker is told about its own filesystem: `worker_spec(definition=)` appends it to each worker's prompt.
    worker_filesystem_note: str
    #: How the orchestrator is described to the chat-manager: the `description` of its compiled subagent, which
    #: is what the chat-manager reads when deciding whether to hand a request down.
    orchestrator_description: str
    #: What the model is shown as the SOURCE of the skills: the product's name.
    label: str

    def __post_init__(self) -> None:
        for path, text in self.skills.items():
            _check_skill(path, text)


def _check_skill(path: str, text: str) -> None:
    """Refuse a skill the skills middleware would never advertise (PS-48a).

    **The library skips such a skill with a logged warning**, so the model is never told it exists and the
    product does not find out. The verdict is deepagents' own frontmatter parser, so the two cannot disagree.
    """
    import logging
    from pathlib import PurePosixPath

    from deepagents.middleware.skills import _parse_skill_metadata

    from rag_wright.harness.skills import SKILLS_ROOT

    parts = PurePosixPath(path).parts
    if len(parts) != 4 or "/" + parts[1] != SKILLS_ROOT or parts[3] != "SKILL.md":
        raise ValueError(f"skill {path!r} is never listed: a skill is published at {SKILLS_ROOT}/<name>/SKILL.md")

    said: list[str] = []

    class _Heard(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            said.append(record.getMessage())

    log, heard = logging.getLogger("deepagents.middleware.skills"), _Heard()
    log.addHandler(heard)
    try:
        parsed = _parse_skill_metadata(text, path, parts[2])
    finally:
        log.removeHandler(heard)
    if parsed is None:
        raise ValueError(f"skill {path!r} would be skipped by the skills middleware: "
                         f"{'; '.join(said) or 'its frontmatter does not parse'}")


@dataclass(frozen=True, slots=True)
class RoutingThresholds:
    """The probability at or above which the decision model's routing answer is taken (ADR-0146); below it the
    tier decides as it did before there was a decider. The defaults are the measured ones on the harness's routing
    gold sets; a product overrides them on its `AgentDefinition` after measuring its own."""

    #: D1, the chat-manager's route: ask the person, or delegate to the orchestrator.
    d1: float = 0.7
    #: D2, which workers the orchestrator dispatches: a worker is sent at this probability of "needed" or more. Not used
    #: where a run opens at the orchestrator: its own model takes the first step there, and may ask the person.
    d2: float = 0.5
    #: B1, whether the brief can be the person's words verbatim.
    b1: float = 0.6

    def __post_init__(self) -> None:
        for point in ("d1", "d2", "b1"):
            if not 0.0 <= getattr(self, point) <= 1.0:
                raise ValueError(f"routing threshold {point}={getattr(self, point)!r} is not a probability")


@dataclass(frozen=True, slots=True)
class RunBudget:
    """What one question may spend across every tier, and what each tier keeps back for the tiers above it.

    **Per question, counted from the person's latest message**: a run kept for a conversation has the budget
    again for each message, and an answer to a clarification continues the question it answers. `WhatTheRunSpent`
    still counts every call of the run.

    **A tier stops at the budget less the reserve of every tier above it**: a worker (two tiers above it) at
    `model_calls - 2 * reserve`, the orchestrator at `model_calls - reserve`, the chat-manager at the whole budget. So a
    worker that spends all it may still leaves the orchestrator and the chat-manager the calls to compose an answer: a
    cost control that cannot become a failure. The same holds for tool calls.

    **Beside the per-invocation caps, not instead of them** (`errors.MODEL_CALLS_PER_INVOCATION`): those bound one
    tier's one invocation; this bounds the run's bill, which a run with several dispatches would otherwise multiply.
    """

    #: Model calls one question may make, every tier and dispatch together.
    model_calls: int = 60
    #: Tool calls one question may make. A tier past its share is called with no tools, so it answers.
    tool_calls: int = 100
    #: Calls each tier keeps back for the tiers above it, to compose with.
    reserve: int = 2
    #: Workers the orchestrator may dispatch for each thing the person asks. A dispatch past it never runs, and
    #: the orchestrator is told to report from what came back. The chat-manager's own bound stays `DISPATCHES_PER_RUN`.
    dispatches: int = 6

    def __post_init__(self) -> None:
        for limit in ("model_calls", "tool_calls"):
            if getattr(self, limit) <= 2 * self.reserve:
                raise ValueError(f"budget {limit}={getattr(self, limit)!r} leaves a worker nothing past two reserves "
                                 f"of {self.reserve}")
        if self.reserve < 1:
            raise ValueError(f"budget reserve={self.reserve!r}: a tier above needs at least one call to compose")
        if self.dispatches < 1:
            raise ValueError(f"budget dispatches={self.dispatches!r}: the orchestrator could dispatch no worker")


@dataclass(frozen=True, slots=True)
class SameQuestion:
    """When two calls to one tool, written differently, ask the same question.

    **A repeat was recognised only when written byte for byte the same.** Measured on TexWright: the same cases named
    in a different order, and the same filter with a page size of 50, then 20, then 8 when every page held all 8
    matches, each ran as a new question. Whether a difference changes the answer is the product's to say, per tool.
    """

    #: Arguments whose order does not matter: their list values are compared as sets.
    unordered: frozenset[str] = frozenset()
    #: The argument that sets a page's size. A call that differs from an earlier one only in it (and in `unordered`)
    #: is the same question when the earlier result held every match, by `complete`.
    page_size: str | None = None
    #: `(result) -> bool`: whether a result, as the tool returned it, held every match. One that raises means no.
    complete: Any = None

    def __post_init__(self) -> None:
        if self.page_size is not None and self.complete is None:
            raise ValueError(f"page size {self.page_size!r} needs `complete`: whether an earlier page held every match "
                             "is the product's to say, and a page that did not cannot answer a larger one")


def _check_views(views: dict[str, Any]) -> None:
    from rag_wright.api import HtmlView, PrefabView

    wrong = sorted(name for name, view in views.items() if not isinstance(view, (HtmlView, PrefabView)))
    if wrong:
        raise TypeError(f"the views for {wrong} are not an HtmlView or PrefabView")
    if any(isinstance(view, PrefabView) for view in views.values()):
        try:
            import prefab_ui  # noqa: F401 - drawn in the run; missing, every view would be lost there in silence
        except ImportError as missing:
            raise ImportError("a PrefabView needs the rag-wright[apps] extra: install rag-wright[apps]") from missing


@dataclass(frozen=True, slots=True)
class AgentDefinition:
    """One product's agent, as the substrate needs to see it.

    **Frozen**: a definition a middleware could edit mid-run is one where the tier split differs between two calls
    in the same run.
    """

    surface: ToolSurface
    #: The worker factories the orchestrator may dispatch.
    workers: tuple[Any, ...]
    #: The type a run's context has, passed to the agent as `context_schema`; it must satisfy `RunScope`. The
    #: product's context stays its own: typed ids, its own construction rule, whatever else it wants.
    context_schema: Any
    #: Which exceptions the retry middleware may re-attempt. **Named, never `Exception`** -- the library's default
    #: would retry a scope violation, which is re-attempting a leak with backoff.
    retry_on: tuple[type[BaseException], ...]
    #: `(error) -> str | None`: what the model is told about a failure, or `None` to let it surface. Never asked
    #: about a failure in `retry_on`: that one is retried, and surfaces once the retries are spent.
    message_for: Any
    #: `(settings) -> str`: the ENGINE model id this product's agent reasons with (a registered profile's key).
    #: A model id is configuration: adopting a better model is a new profile and a changed setting.
    model_id_for: Any
    #: Every word this product says to its model (`AgentPrompts`).
    prompts: AgentPrompts
    #: Tools whose answer is the same twice in one run, so a repeat is served from the record, on every tier: the
    #: chat-manager, the orchestrator and each worker. A tool not listed runs every time it is called. A
    #: served reply carries `artifact={"served_from_record": n}`, and once one call is served a second time to the
    #: same context the model's next call has no tools, so it answers from what it has; a re-dispatched
    #: worker is a fresh context, so it counts from its own first repeat. When the earlier result is in the
    #: asking context, a served reply quotes it (its `result`/`detail`/`answer`/`note` headline when it is a dict
    #: carrying one) and says which it quotes; a quote over 400 characters says it is cut, with both lengths. When it
    #: is not (a re-dispatched worker), the reply carries the whole result; the tool still does not run. A run
    #: resumed on a rebuilt agent keeps its record when both are built with the same `seen=`.
    repeatable: frozenset[str]
    #: `{tool: argument}` -- which argument carries a QUESTION, so two phrasings of one ask are one ask.
    question_argument: dict[str, str]
    #: Tools that FRAME a request rather than answer it, for the framing decision point.
    framings: tuple[str, ...]
    #: `(record, tool, content) -> content | None`, or `None`: the product's chance to amend a result in the light
    #: of what this run already found. `None` amends nothing.
    carry_forward: Any
    #: The rules this product holds its own runs to (`Rule`). The grading machinery is the substrate's; the rubric is
    #: not. Read by the builders when a run is given `grading=`: each tier with a rule is recorded and graded.
    rules: tuple[Any, ...]
    #: The decisions a run of this product takes; the ledger reads each point's option space from here.
    decision_points: tuple[Any, ...]
    #: `(tool_name, parsed_result) -> {chose, confidence, inputs} | None`: how this product reads its own framing
    #: tool's reply.
    read_framing: Any
    #: When the decision model's routing answers are taken (ADR-0146). Optional: the measured defaults. `None` turns
    #: routing off: no tier asks the decision model, and nothing is sent to its provider.
    routing: RoutingThresholds | None = RoutingThresholds()
    #: What one question may spend across every tier, each tier keeping a reserve for the tiers above it.
    budget: RunBudget = RunBudget()
    #: Results longer than this, as JSON characters, are held by reference: a product tool's result where the
    #: tool runs, and a worker report's field on the orchestrator. The model is shown a reference and the result's own
    #: summary (`result`/`detail`/`answer`/`note`) or its shape; the data stays in the LangGraph store, so a durable run
    #: needs `store=`. `None` turns holding off: every result is shown in full.
    hold_over: int | None = HOLD_OVER
    #: Tools whose results are always shown in full, for a worker that must reason over the whole of one.
    shown_in_full: frozenset[str] = frozenset()
    #: `{tool: SameQuestion}`: when two calls to a `repeatable` tool written differently ask the same question, so the
    #: second is served from the record: an argument whose order does not matter, and a page size with the
    #: product's test of whether a page held every match. A tool not listed is the same question only byte for byte.
    same_question: dict[str, SameQuestion] = field(default_factory=dict)
    #: `{tool name: HtmlView | PrefabView}` (ADR-0166): how a tool's result is shown, in a run's client (a `view` run
    #: event) and on any MCP host. One registry for both: pass it to `build_operations_mcp(views=definition.views)`
    #: too. Keyed by the name the tool is called by; a name no worker's tool has is refused when the agent is built.
    views: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _check_views(self.views)
        unserved = sorted(set(self.same_question) - set(self.repeatable))
        if unserved:
            raise ValueError(f"same_question names {unserved}, which `repeatable` does not: a tool not repeatable is "
                             "never served from the record, so how its calls are written cannot matter")
