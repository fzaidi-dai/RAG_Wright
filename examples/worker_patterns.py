"""Workers that choose a model, and that move up to a stronger one (`docs/harness.md` section 15), in one file.

The maintenance desk of `examples/harness_quickstart.py`, with its two workers' attempts arranged:
  - `ticket_worker` has a `Route`: a function of the product's picks one model for each task;
  - `fault_worker` has a `Cascade` with a `Judge`: the first model tries, and tries once more with the reason when its
    report is rejected; then the second model gets the task. Code checks that the tickets exist, and the judge that they
    are alike.
The orchestrator still sees two ordinary workers. Each dispatch's record is printed: who tried, how it ended, the cost.

Run it from the repo root (each model is a registered engine model profile id, with its credentials in `.env`):

    export DESK_AGENT_MODEL=deepseek-flash DESK_STRONG_MODEL=qwen/qwen3.7-plus DESK_JUDGE_MODEL=qwen3.8-27b-or
    uv run python examples/worker_patterns.py --try-the-judge     # first: does it know a good report from a bad one?
    uv run python examples/worker_patterns.py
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

from rag_wright.harness import (AgentDoor, Called, Cascade, Checked, Chosen, Judge, Judgement, Route, RouteTask,
                                 RunResult, worker_spec)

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


# --- 2. Cascade: the small model first, once more with the reason, then the strong one. ----------------------


def judge_of(resources: Any) -> Judge:
    """What a good report is: first what code can be sure of, then what needs reading."""
    def only_real_tickets(answer: Checked) -> str | None:
        """Why the report is not good enough, or `None`."""
        # read here, not when the worker is made: the engine also makes it with no resources, to see its tools
        known = {ticket for tickets in resources.tickets.values() for ticket in tickets}
        unknown = {t for found in answer.report.tickets.values() for t in found} - known
        return f"the desk has no record of {sorted(unknown)}" if unknown else None

    return Judge({"alike": "Every ticket in the report has the same kind of fault as the symptom it is listed under."},
                 # a model of its own: one tends to miss its own mistakes
                 model_id=os.environ.get("DESK_JUDGE_MODEL"), check=only_real_tickets)


def fault_worker(context: Any, resources: Any, ledger: Any = None) -> dict:
    return worker_spec("fault_worker", "Finds past tickets whose fault resembles a symptom.",
                       f"You compare a symptom with past tickets and report the ones that resemble it. {ALL_THERE_IS}",
                       desk.DeskSurface().build(context, resources, only=["desk.find_similar_faults"]),
                       desk.FaultFindings, ledger=ledger, definition=DEFINITION,
                       # its tool only reads, so doing the task twice changes nothing
                       pattern=Cascade(models(), check=judge_of(resources), tries=2, repeat_safe=True))


RESOURCES = desk.DeskResources(tickets={"site-1": ["pump P-3 leaking", "door sensor stuck"],
                                        "site-2": ["pump P-7 leaking"]})
# without the desk's skill on escalating, which needs each ticket's site: these tools do not return it, so a model asks
PROMPTS = dataclasses.replace(desk.PROMPTS, skills={})
DEFINITION = dataclasses.replace(desk.DEFINITION, workers=(ticket_worker, fault_worker), prompts=PROMPTS)


# --- 3. Try the judge before relying on it, on reports you know are right and wrong. ------------------------

#: `{symptom: the tickets reported for it}`, and whether that is right. Yours come from your own records, both kinds.
KNOWN = (({"pump leaking at the seal": ["pump P-7 leaking"]}, True),
         ({"pump leaking at the seal": ["door sensor stuck"]}, False),   # a real ticket, and another fault
         ({"pump leaking at the seal": ["pump P-9 leaking"]}, False))    # no such ticket


async def try_the_judge() -> list[tuple[dict, bool, Judgement]]:
    """Each known report, whether it is right, and what the judge says of it."""
    judge = judge_of(RESOURCES)
    [look_up] = desk.DeskSurface().build(None, RESOURCES, only=["desk.find_similar_faults"])

    async def judged(tickets: dict) -> Judgement:
        [symptom] = tickets
        evidence = Called(look_up.name, {"symptom": symptom}, str(look_up.invoke({"symptom": symptom})))
        return await judge.judge(Checked("fault_worker", "known", f"Find past tickets like: {symptom}",
                                         desk.FaultFindings(status="done", tickets=tickets), None, "try-the-judge",
                                         (evidence,)))

    said = await asyncio.gather(*(judged(tickets) for tickets, _right in KNOWN))
    return [(tickets, right, judgement) for (tickets, right), judgement in zip(KNOWN, said)]


# --- 4. The run. A `dispatch` event carries the record; keep it if you want it, the door does not. ----------


async def ask(question: str, *, model: Any = None) -> tuple[RunResult, list[dict]]:
    """The run, and the last record told of each dispatch of a worker."""
    door = AgentDoor(definition=DEFINITION, resources_for=lambda context: RESOURCES, model=model, name="desk",
                     settings=SimpleNamespace(agent_model=models()["small"]), skills=PROMPTS.skills)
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
    if "--try-the-judge" in sys.argv:
        for tickets, right, judgement in asyncio.run(try_the_judge()):
            print(f"{'as expected' if judgement.accepted is right else 'WRONG'}: {tickets} "
                  f"{'accepted' if judgement.accepted else f'rejected, {judgement.why}'}")
        sys.exit()
    result, dispatches = asyncio.run(ask(" ".join(sys.argv[1:]) or QUESTION))
    waiting = result.waiting_on  # a run may stop on a question; `AgentDoor.answer` takes the person's reply
    print(f"It asks: {waiting.question}" if waiting else result.state["messages"][-1].content, "\n")
    for dispatch in dispatches:
        print(f"{dispatch['worker']} ({dispatch['pattern']})")
        for tried in dispatch["attempts"]:
            ended = tried["not_accepted"] or tried["outcome"]
            print(f"  {tried['member']} ({tried['model_id']}): {ended}; {tried['model_calls']} calls, "
                  f"${tried['cost_usd']:.4f}; chosen because: {tried['why']}")
