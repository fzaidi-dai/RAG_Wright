"""One benchmark task done by one of the engine's workers: its tools, its instructions, one model, one record."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

import openai

from rag_wright.api import measure_usage, traced_run
from rag_wright.harness import (AgentDefinition, AgentDoor, AgentPrompts, ModelAttemptTooSlow, RunBudget, RunOutcome,
                                 WorkerReport, agent_chat_model, worker_spec)

from eval.model_routing.ledger import Ledger, PayFirst, RunLimitReached

#: Each call's output limit, thinking included: at 8,000 the cheap models' replies were cut in the middle of a thought
#: (MR-4). A call holds the price of all of it, so it also decides how early the campaign's limit bites.
MAX_TOKENS = 24_000
#: Troubles that pass: the call is made again (and its cost set aside again), so a long run is not lost to one of them.
PASSING = (ModelAttemptTooSlow, openai.APIConnectionError, openai.RateLimitError, openai.InternalServerError)
#: How the outcome of a run that an error or the campaign's limit ended begins. It is run again, never graded.
BROKE = "error: "


class Report(WorkerReport):
    answer: str = ""


@dataclass
class Row:
    """What became of one task on one model. `passed` is None until it is graded."""

    bench: str
    task: str
    model: str
    repeat: int
    run: str = field(default_factory=lambda: uuid.uuid4().hex)
    passed: bool | None = None
    score: float | None = None
    #: `done`, `blocked`, or why the worker did not finish (`BROKE...` when that was not its own doing).
    outcome: str = ""
    calls: int = 0
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    usd: float = 0.0
    calls_without_cost: int = 0
    seconds: float = 0.0
    served: list[str] = field(default_factory=list)
    #: What the grader said, and what it graded.
    detail: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> tuple[str, str, str, int]:
        return self.bench, self.task, self.model, self.repeat

    @property
    def broke(self) -> bool:
        return self.outcome.startswith(BROKE)

    def failed(self, why: str = "") -> None:
        """No answer to grade: a failure of the model's, unless the run broke."""
        self.detail |= {"why": why or self.outcome}
        if not self.broke:
            self.passed, self.score = False, 0.0

    def record(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Scope:
    campaign: str

    @property
    def scope(self) -> tuple[str, ...]:
        return ("model-routing", self.campaign)

    @property
    def shared_scope(self) -> tuple[str, ...]:
        return ("model-routing",)


class _Tools:
    """The worker's tools as the harness's `ToolSurface`."""

    def __init__(self, tools: list[Any]) -> None:
        self.tools = tools

    def build(self, context: Any, resources: Any, *, only: Any = None) -> list[Any]:
        return [t for t in self.tools if only is None or t.name in only]

    @property
    def exposed_names(self) -> set[str]:
        return {t.name for t in self.tools}


def _definition(prompt: str, tools: list[Any], note: str, calls: int, report: type[WorkerReport]) -> AgentDefinition:
    surface = _Tools(tools)

    def worker(context: Any, resources: Any, ledger: Any = None) -> dict:
        return worker_spec("worker", "Does the task.", prompt, surface.build(context, resources), report, ledger=ledger,
                           definition=definition, model_calls=calls, tool_calls=calls * 4)

    prompts = AgentPrompts(chat="", orchestrator="", memory="{agent_memory}", skills={},
                           skills_preamble="{skills_list}{skills_locations}{skills_load_warnings}", not_a_filesystem=note,
                           looking_for_subjects="", subject_file_endings=(), worker_filesystem_note=note,
                           orchestrator_description="", label="Benchmark")
    definition = AgentDefinition(
        surface=surface, workers=(worker,), context_schema=Scope, retry_on=PASSING, message_for=lambda error: None,
        model_id_for=lambda settings: "", prompts=prompts,
        repeatable=frozenset(),  # what a tool reads changes, so an equal call always runs and is never answered from the record
        question_argument={}, framings=(), carry_forward=None, rules=(), decision_points=(), read_framing=None,
        budget=RunBudget(model_calls=calls + 2, tool_calls=calls * 4 + 2))
    return definition


class Worker:
    """A worker that can be asked several times: each `ask` is the next turn of one conversation."""

    def __init__(self, row: Row, ledger: Ledger, *, prompt: str, tools: Callable[[], list[Any]] | list[Any] = (),
                 note: str = "The filesystem is yours, for notes. The task is not on it.", calls: int = 40,
                 run_limit_usd: float | None = None, model: Any = None, report: type[WorkerReport] = Report) -> None:
        self.report = report
        self.row, self.ledger, self.tools = row, ledger, tools if callable(tools) else (lambda: list(tools))
        self.prompt, self.note, self.calls = prompt, note, calls
        made = model or agent_chat_model(None, row.model)
        self.guard = PayFirst(ledger, row.run, row.model, run_limit_usd)
        self.model = made.model_copy(update={"max_tokens": MAX_TOKENS, "callbacks": [*(made.callbacks or []), self.guard]})
        self.door = AgentDoor(definition=self._define(), resources_for=lambda context: None, entry="worker",
                              worker="worker", model=self.model, name="model-routing")

    def _define(self) -> AgentDefinition:
        return _definition(self.prompt, self.tools(), self.note, self.calls, self.report)

    async def ask(self, message: str) -> Any:
        """The report of this turn, or None with `row.outcome` saying why there is none."""
        self.door.definition = self._define()  # a turn may bring new tools
        began, row = time.monotonic(), self.row
        report = None
        with (measure_usage() as used,
              traced_run(job_id=row.run, name=f"{row.bench} {row.task} {row.model}", one_trace=True)):
            try:
                run = await self.door.ask(Scope(row.bench), message, run_id=row.run)
                # an earlier turn's report stays in the state, so it counts only when this turn ended on it
                report = run.state.get("structured_response") if run.outcome is RunOutcome.COMPLETE else None
                cut = f", {self.guard.cut} replies cut at the output limit" if self.guard.cut else ""
                row.outcome = report.status if report else f"stopped without a report{cut}"
            except RunLimitReached as error:
                row.outcome = str(error)
            except Exception as error:  # noqa: BLE001 - kept on the row: it says nothing about the model
                row.outcome = f"{BROKE}{type(error).__name__}: {error}"[:400]
        row.seconds += round(time.monotonic() - began, 1)
        row.calls += used.calls
        row.input_tokens += used.input_tokens
        row.cached_tokens += used.cached_input_tokens
        row.output_tokens += used.output_tokens
        row.usd += used.cost_usd
        row.calls_without_cost += used.calls_without_cost
        row.served = sorted({*row.served, *(m for each in used.by_model.values() for m in each.served_models)})
        return report

