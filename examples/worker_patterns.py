"""Workers that choose a model, and that move up to a stronger one (`docs/harness.md` section 15), in one file.

The maintenance desk of `examples/harness_quickstart.py`, with its two workers' attempts arranged:
  - `ticket_worker` has a `Route`: a function of the product's picks one model for each task;
  - `fault_worker` has a `Cascade`: the first model tries, and the second gets the task when that attempt fails, is
    stopped, is blocked, or reports a ticket the desk has no record of.
The orchestrator still sees two ordinary workers. Each dispatch's record is printed: who tried, how it ended, the cost.

Run it from the repo root (each model is a registered engine model profile id, with its credentials in `.env`):

    DESK_AGENT_MODEL=deepseek-flash DESK_STRONG_MODEL=qwen3.8-27b-or uv run python examples/worker_patterns.py
"""

from __future__ import annotations

import asyncio
import dataclasses
import importlib.util
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from dotenv import load_dotenv

from rag_wright.harness import AgentDoor, Cascade, Checked, Chosen, Route, RouteTask, RunResult, worker_spec

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("harness_quickstart_example", HERE / "harness_quickstart.py")
desk = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = desk  # a dataclass resolves its annotations through its module
_spec.loader.exec_module(desk)  # its context, tools, reports and prompts

QUESTION = "Which tickets are open here, and which past tickets resemble a pump leaking at the seal?"


#: Without it a worker may stop to ask a person for details the desk does not have.
ALL_THERE_IS = "A ticket's name is all the desk holds about it: report names, word for word, and nothing more."


def models() -> dict[str, str]:
    return {"small": os.environ.get("DESK_AGENT_MODEL", ""), "strong": os.environ.get("DESK_STRONG_MODEL", "")}


# --- 1. Route: one model for each task, chosen before it starts. --------------------------------------------


def by_length(task: RouteTask) -> Chosen:
    """The product's own rule. Without a `choose`, the decision model picks from `Route(when=...)`."""
    if len(task.brief) > 600:
        return Chosen("strong", "a long brief")
    return Chosen("small", "a short brief: one lookup")


def ticket_worker(context: Any, resources: Any, ledger: Any = None) -> dict:
    return worker_spec("ticket_worker", "Lists the open tickets at this site.",
                       f"You list the open tickets at this site and report them. {ALL_THERE_IS}",
                       desk.DeskSurface().build(context, resources, only=["desk.list_open_tickets"]), desk.OpenTickets,
                       ledger=ledger, definition=DEFINITION, pattern=Route(models(), default="small", choose=by_length))


# --- 2. Cascade: the small model first, and one move up when its attempt is not accepted. -------------------


def fault_worker(context: Any, resources: Any, ledger: Any = None) -> dict:
    def only_real_tickets(answer: Checked) -> str | None:
        """Why the report is not good enough, or `None`. Only what code can be sure of belongs here."""
        # read here, not when the worker is made: the engine also makes it with no resources, to see its tools
        known = {ticket for tickets in resources.tickets.values() for ticket in tickets}
        unknown = {t for found in answer.report.tickets.values() for t in found} - known
        return f"the desk has no record of {sorted(unknown)}" if unknown else None

    return worker_spec("fault_worker", "Finds past tickets whose fault resembles a symptom.",
                       f"You compare a symptom with past tickets and report the ones that resemble it. {ALL_THERE_IS}",
                       desk.DeskSurface().build(context, resources, only=["desk.find_similar_faults"]),
                       desk.FaultFindings, ledger=ledger, definition=DEFINITION,
                       # its tool only reads, so doing the task twice changes nothing
                       pattern=Cascade(models(), check=only_real_tickets, repeat_safe=True))


DEFINITION = dataclasses.replace(desk.DEFINITION, workers=(ticket_worker, fault_worker))


# --- 3. The run. A `dispatch` event carries the record; keep it if you want it, the door does not. ----------


async def ask(question: str, *, model: Any = None) -> tuple[RunResult, list[dict]]:
    """The run, and the last record told of each dispatch of a worker."""
    resources = desk.DeskResources(tickets={"site-1": ["pump P-3 leaking", "door sensor stuck"],
                                            "site-2": ["pump P-7 leaking"]})
    door = AgentDoor(definition=DEFINITION, resources_for=lambda context: resources, model=model, name="desk",
                     settings=SimpleNamespace(agent_model=models()["small"]), skills=desk.PROMPTS.skills)
    records: dict[str, dict] = {}

    def keep(event: Any) -> None:
        if event.name == "dispatch":
            records[event.namespace] = event.data

    run = await door.ask(desk.DeskContext(organisation="acme", site="site-1"), question, on_event=keep)
    return run, list(records.values())


if __name__ == "__main__":
    load_dotenv(HERE.parent / ".env")
    if not all(models().values()):
        sys.exit("Set DESK_AGENT_MODEL and DESK_STRONG_MODEL to registered engine model profile ids.")
    result, dispatches = asyncio.run(ask(" ".join(sys.argv[1:]) or QUESTION))
    waiting = result.waiting_on  # a run may stop on a question; `AgentDoor.answer` takes the person's reply
    print(f"It asks: {waiting.question}" if waiting else result.state["messages"][-1].content, "\n")
    for dispatch in dispatches:
        print(f"{dispatch['worker']} ({dispatch['pattern']})")
        for tried in dispatch["attempts"]:
            ended = tried["not_accepted"] or tried["outcome"]
            print(f"  {tried['member']} ({tried['model_id']}): {ended}; {tried['model_calls']} calls, "
                  f"${tried['cost_usd']:.4f}; chosen because: {tried['why']}")
