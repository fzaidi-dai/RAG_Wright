"""The three tiers, and which operations each one holds.

```
user  <->  CHAT-MANAGER        conversation, threads, the view, asking, delegating, relaying
               |
               +-- ORCHESTRATOR (CompiledSubAgent)   planning, decomposition, fan-out, re-planning
                       |
                       +-- WORKER subagents          one skill, few tools
```

**Every operation a product exposes is a worker's** (ADR-0160). The chat-manager holds no product tool and
the orchestrator calls none (PS-84): it plans from each worker's description. TexWright measured why the
conversation tier holds nothing: with even one query tool it answered from that tool and delegated 0 questions of 10,
and with the schema it refused from what it could read instead of asking the tier that could look. A hop to the
orchestrator costs a model call; a tier answering from half the tools costs the answer.

An exposed operation no worker holds could not run at all, so it is refused when the agent is built.
"""

from __future__ import annotations

from typing import Any

from rag_wright.harness.clarify import clarification_tool
from rag_wright.harness.patterns import build_pattern, members_of
from rag_wright.harness.shown import shows_its_views



#: Keyed on the facts the ANSWER depends on, and deliberately not on the context. See below.
_WORKER_OPERATIONS: dict[tuple, tuple[frozenset[str], frozenset[str]]] = {}


def worker_operations(definition: Any, context: Any) -> frozenset[str]:
    """The operations some worker holds, derived from the workers themselves.

    **It takes a real context rather than constructing one** (engine ADR-0139 addendum). Binding each
    worker's tools to read their names needs a context, and a product's context is its own type with its
    own tenancy, which the substrate cannot invent.

    **The context is NOT part of the cache key, and that is the load-bearing detail.** Which operations a
    worker holds is a static fact about the roster; the context only supplies bindings that are built and
    thrown away. Keying on it would make the cache miss on every run, and deriving this uncached added
    ~45 seconds to the fast suite when it was measured.
    """
    return _held(definition, context)[0]


def worker_tools(definition: Any, context: Any) -> frozenset[str]:
    """The names of the tools some worker holds (cached as `worker_operations` is)."""
    return _held(definition, context)[1]


def _held(definition: Any, context: Any) -> tuple[frozenset[str], frozenset[str]]:
    key = (definition.workers, frozenset(definition.surface.exposed_names), definition.surface)
    if key not in _WORKER_OPERATIONS:
        _WORKER_OPERATIONS[key] = _worker_operations(definition, context)
    return _WORKER_OPERATIONS[key]


class _NothingIsNeededHere:
    """Stands in for a product's resource bundle while deriving which worker holds which operation.

    Every attribute is `None`. The tools built during that derivation are discarded, so a real bundle
    would be work for nothing -- and naming its fields here would put one product's shape in the
    substrate, which is what this replaced.
    """

    def __getattr__(self, name: str) -> None:
        return None


def _worker_operations(definition: Any, context: Any) -> tuple[frozenset[str], frozenset[str]]:
    """The operations some worker holds, and their tools' names, derived from the workers themselves.

    **The caller's cache is not premature.** Deriving this builds every worker and every bound tool, and
    it is consulted on each `build_orchestrator`; uncached it added ~45 seconds to the fast suite. The
    answer is a static fact about which worker holds which operation -- it does not depend on the run's
    tenancy, and the tools built here are thrown away, which is exactly why the context is outside the key.
    """
    # **A stand-in, not the product's bundle.** Building a real bundle here would name one product's
    # fields in the substrate, so a product whose bundle had different fields could not be derived from
    # at all. The tools built here are thrown away; nothing is ever read off this.
    resources = _NothingIsNeededHere()
    held: set[str] = set()
    names: set[str] = set()
    for worker in definition.workers:
        for spec in members_of(worker(context, resources)).values():
            bare = [tool.name for tool in spec["tools"]]
            twice = sorted({name for name in bare if bare.count(name) > 1})
            if twice:
                # a model calls a tool by its bare name, so a worker holding two of one name cannot reach one of them
                raise ValueError(f"worker {spec.get('name')!r} holds two tools named {twice}: a served tool keeps its "
                                 "server's name, so consume it with `McpToolSurface.connect(only=...)` or rename one")
            held |= {_operation(tool) for tool in spec["tools"]}
            names |= set(bare)
    # **held by the operation a tool was built for, not by its bare name** (PS-107): a served `mill.list_mills` is a
    # tool named `list_mills`, as a product's own `fabric.list_mills` may be
    return frozenset(name for name in definition.surface.exposed_names
                     if _operation(definition.surface.build(context, resources, only=[name])[0]) in held), \
        frozenset(names)


def _operation(tool: Any) -> str:
    """The operation a built tool is: its exposed name when its surface recorded one, else its own name."""
    from rag_wright.harness.mcp_surface import EXPOSED_AS

    return (getattr(tool, "metadata", None) or {}).get(EXPOSED_AS) or tool.name


def refuse_unworked(definition: Any, context: Any) -> None:
    """Refuse a definition with an exposed operation no worker holds: nothing could run it (PS-84).

    The chat-manager holds no product tool and the orchestrator calls none, so an operation is a worker's or
    nobody's.
    """
    missing = set(definition.surface.exposed_names) - worker_operations(definition, context)
    if missing:
        raise ValueError(f"no worker holds {sorted(missing)}: every exposed operation must be held by a worker, "
                         "since the chat-manager holds no product tool and the orchestrator calls none")
    unviewed = set(definition.views) - worker_tools(definition, context)
    if unviewed:
        raise ValueError(f"views name {sorted(unviewed)}, which no worker's tool is called: a view is keyed by the "
                         "name its tool is called by")


def orchestrator_thinking() -> Any:
    """The planning tier KEEPS its reasoning, deliberately.

    An A/B measured one question on the chat-manager and found 1,905 reasoning tokens buying the same
    tool call as 42. **That says nothing about this tier.** The orchestrator's job is decomposition --
    which workers a question needs, and whether a result is worth accepting -- and those are the run's
    hardest decisions. Turning its reasoning off on the chat-manager's evidence would be precisely the
    kind of unmeasured change that has had to be reverted before.

    Present rather than absent so the decision is visible: a tier with no `HowMuchToThink` would look
    like one nobody had considered.
    """
    from rag_wright.harness.thinking import HowMuchToThink

    return HowMuchToThink(reasoning=True, tier="orchestrator")


def build_orchestrator(
    context: Any,
    resources: Any,
    settings: Any,
    *,
    model: Any = None,
    tools: Any = None,
    system_prompt: str | None = None,
    extra_middleware: list | None = None,
    #: **The product's agent: its workers and its tools.** The substrate builds none of its own, so a
    #: greenfield product gets its own workers and tools and nobody else's, which
    #: `tests/harness/test_greenfield_conformance.py` asserts.
    #:
    #: **Required, with no default.** A default here would be one product's agent, and a default is a
    #: dependency wearing a convenience.
    definition: Any,
    checkpointer: Any = None,
    store: Any = None,
    ledger: Any = None,
    #: Opt-in: record and grade this tier and each worker against the definition's rules (`Grading`).
    grading: Any = None,
    #: The run's tally of what each tier spent (`WhatTheRunSpent`), to read after the run. One is made when none is given.
    spent: Any = None,
    #: The run's call records (`WhatTheRunCalled`), passed again to the agent a resume is built with (PS-91). One is
    #: made when none is given.
    seen: Any = None,
    #: Whether a run opens at this tier (`AgentDoor(entry="orchestrator")`), so that nothing above it has considered asking
    #: the person. Its own model then takes the first step: the decision model is asked only which workers a request
    #: needs, and one it dispatched left the question of what the person meant unasked (AG-5a).
    opens_the_run: bool = False,
) -> Any:
    """The planning tier, compiled as an agent in its own right.

    **`context_schema` is declared rather than inherited.** A compiled child does receive the parent's
    context without declaring it — pinned in `test_harness_grounding.py` — but declaring it is what lets
    this be driven DIRECTLY, which the orchestration eval does and which `start_run` refuses without the schema.

    `model`, `tools`, `system_prompt` and `extra_middleware` are overridable for tests and evals;
    **production passes none of them.** `system_prompt` and `extra_middleware` exist so an eval can run
    the two orchestration arms through the REAL builder rather than assembling its own agent -- an eval
    that builds its own would be measuring something the product does not ship.
    """
    from deepagents import create_deep_agent
    from langchain.agents.middleware.todo import TodoListMiddleware

    from rag_wright.harness.agent import agent_chat_model
    from rag_wright.harness.models import catch_all_disabled
    from rag_wright.harness.batch import BatchTheQuestions
    from rag_wright.harness.budget import ORCHESTRATOR, WhatTheRunSpent, budgeted, run_budget
    from rag_wright.harness.decisions import WhatTheRunDecided
    from rag_wright.harness.decider import Decider
    from rag_wright.harness.dispatch import dispatch_bound
    from rag_wright.harness.errors import error_middleware
    from rag_wright.harness.grading import graded
    from rag_wright.harness.handover import by_reference, store_for_holding
    from rag_wright.harness.routing import RouteTheBrief
    from rag_wright.harness.seen import WhatTheRunCalled
    from rag_wright.harness.skills import orchestrator_skill
    from rag_wright.harness.stalled import stall_guard
    from rag_wright.harness.withhold import WITHHELD_FROM_ORCHESTRATOR, withhold
    from rag_wright.harness.workers import build_worker, with_its_model

    refuse_unworked(definition, context)
    # **One ledger, and one is MADE when the caller supplies none.** `build_chat_agent` passes
    # its own down, but the decomposition eval drives this builder directly -- and a harness that measures
    # decisions while recording none would be the exact shape of instrument this phase was reset over.
    decisions = (ledger if ledger is not None
                 else WhatTheRunDecided(points=definition.decision_points))
    # **One tally for the run, as one ledger**: every tier counts into it and is held to the run's budget (PS-80).
    tally = spent if spent is not None else WhatTheRunSpent()
    # **One holder of the run's call records**, and each worker's taken into it under its name (PS-91).
    calls = seen if seen is not None else WhatTheRunCalled()
    products = definition.model_id_for(settings) if model is None else None

    def dressed(spec: dict[str, Any]) -> dict[str, Any]:
        """A worker's spec, or a pattern's member's, with what this run adds to it."""
        return _graded_worker(shows_its_views(calls.keep_the_workers(spec), definition), definition, settings, grading)

    def compiled(spec: dict[str, Any]) -> dict[str, Any]:
        """The spec as the library takes it: its own, or the pattern's graph."""
        if "pattern" not in spec:
            return with_its_model(_with_code(budgeted(dressed(spec), tally, definition.budget), model=model,
                                             model_id=products, settings=settings), settings, products)
        graph = build_pattern(spec, spent=tally, budget=definition.budget, decider=Decider(ledger=decisions), model_id=products,
                              context_schema=definition.context_schema,
                              build=lambda member, tier: build_worker(dressed(member), settings, model=model,
                                                                      model_id=products, spent=tally,
                                                                      budget=definition.budget, tier=tier))
        return {"name": spec["name"], "description": spec["description"], "runnable": graph}

    workers = [compiled(worker(context, resources, decisions)) for worker in definition.workers]

    return create_deep_agent(
        # **A passed model is given the same roster as a built one** (PS-48g): without this the catch-all
        # `general-purpose` subagent stayed on every scripted tier, a route round every worker.
        model=catch_all_disabled(model) if model is not None else agent_chat_model(
            settings, definition.model_id_for(settings)),
        # **No product operation, ever** (PS-84): a tool bound here is one this tier can run. It plans from the
        # workers' descriptions, which say what each can call, and asking the person is not an operation.
        tools=tools if tools is not None else [clarification_tool()],
        system_prompt=(system_prompt if system_prompt is not None
                       else definition.prompts.orchestrator),
        context_schema=definition.context_schema,
        # **No `ConfirmTheView` here.** The view belongs to the conversation, and a tier that never talks
        # to the user has nothing to confirm -- it would ask about a screen it cannot see.
        # **Batching clarifications lives HERE, not on the chat-manager**, which runs no workers and so has nothing to
        # batch: the only question it ever sees is its own.
        middleware=[
            withhold(*WITHHELD_FROM_ORCHESTRATOR),
            # **The product's count of workers per thing asked** (PS-86): measured, one question dispatched one worker
            # 17 times from a single plan. A planner may dispatch several, so this is `RunBudget.dispatches`, not 1.
            dispatch_bound(definition.budget.dispatches, tier="orchestrator", spent=tally),
            orchestrator_thinking(),
            # **The mechanism for batched clarifications and authored product knowledge.** What
            # goes in it is decided by FREQUENCY: the decomposition rules are needed every turn and stay
            # in `definition.prompts.orchestrator`; batching a clarification is needed only when a worker returns
            # `blocked`, so it is read on demand and costs one line until then.
            orchestrator_skill(preamble=definition.prompts.skills_preamble,
                               label=definition.prompts.label),
            # **`write_todos` is OURS to add now, and that is a change, not a preference.** Up to
            # `deepagents` 0.6.12 the todo middleware was part of the base stack every agent got for
            # free. 0.7 moved it to `langchain.agents.middleware.todo` and stopped adding it, so the
            # upgrade silently took the planning tier's todo list away -- a product's TODO panel renders
            # exactly this list, so losing it would have deleted a product surface with the suite still
            # green everywhere else. `test_THE_PLANNING_TIER_KEEPS_IT` is what caught it.
            #
            # **Only this tier gets it.** Declarative subagents do not inherit the main agent's
            # middleware, so workers stay without a todo list -- which is what `WITHHELD_FROM_WORKERS`
            # was asking for by hand when the framework still forced one on them.
            TodoListMiddleware(),
            # Each worker's report held, its large fields shown as references (PS-96); outer of the run record.
            *by_reference(definition, reports=True),
            *remembering(definition, calls, "orchestrator"), *_recording(decisions, definition), BatchTheQuestions(), *error_middleware(retry_on=definition.retry_on,
                             message_for=definition.message_for),
            # Outer of the router, so a brief it dispatches in code, with no model call, is still recorded.
            *graded("orchestrator", "orchestrator", definition, settings, grading),
            # **Innermost of the tier's own**, so everything above still shapes and observes the routed call; absent
            # when the product turned routing off, and when this tier opens the run.
            *([RouteTheBrief(Decider(ledger=decisions), workers={spec["name"]: spec["description"] for spec in workers},
                             ledger=decisions, threshold=definition.routing.d2)]
              if definition.routing is not None and not opens_the_run else []),
            *(extra_middleware or []),
            # A reply that does nothing is asked for once, then ends the tier (PS-93); outside the budget, so it counts.
            stall_guard("orchestrator"),
            # Innermost: it counts the calls that reached the model, and holds the tier to the run's budget.
            run_budget(tally, definition, tier="orchestrator", depth=ORCHESTRATOR),
        ],
        # **Workers hang off the orchestrator, never off the chat-manager** (ADR-0160): the conversation tier
        # delegates whole requests and relays what comes back; it dispatches no worker itself.
        subagents=workers,
        checkpointer=checkpointer,
        # Run nested, it holds on the chat-manager's store; driven directly, on this one.
        store=store_for_holding(definition, store, checkpointer),
        name="orchestrator",
    )


def _with_code(spec: dict[str, Any], *, model: Any, model_id: str | None, settings: Any) -> dict[str, Any]:
    """A worker's `code_acting` made into its interpreter, after every other middleware, gated by the profile of the
    model it runs on: its own `model_id`, else the product's. Before `with_its_model`, which builds that model."""
    from rag_wright.harness.code import code_profile, sub_model_for, with_its_code

    if "code_acting" not in spec:
        return spec
    return with_its_code(spec, profile=code_profile(model, spec.get("model_id") or model_id),
                         sub_model=sub_model_for(spec, model=model, model_id=model_id, settings=settings))


def _graded_worker(spec: dict[str, Any], definition: Any, settings: Any, grading: Any) -> dict[str, Any]:
    """A worker's spec with its grader added, under the worker's own name; unchanged when nothing grades it."""
    from rag_wright.harness.grading import graded

    extra = graded("worker", spec["name"], definition, settings, grading, model_id=spec.get("model_id"))
    return {**spec, "middleware": [*spec.get("middleware", []), *extra]} if extra else spec


def _recording(ledger: Any, definition: Any) -> list:
    """The decision ledger, on the tier the dispatch decisions are ATTRIBUTED to.

    **Attached here even though the dispatches are observed on the workers**, because this tier takes the
    decisions that are not dispatches -- `D4`, escalate or proceed -- and they land next. An orchestrator
    without it would leave the ledger able to say what was dispatched and never who chose it.
    """
    from rag_wright.harness.decisions import (
        DISPATCHER_OF_THE_ORCHESTRATOR,
        RecordTheDecisions,
    )

    return ([RecordTheDecisions(ledger, tier="orchestrator", framings=definition.framings,
                                read_framing=definition.read_framing,
                               dispatched_by=DISPATCHER_OF_THE_ORCHESTRATOR)]
            if ledger is not None else [])


def remembering(definition: Any, seen: Any = None, tier: str = "") -> list:
    """The run record and the middlewares that read it, on each tier (each worker builds its own).

    **The chat-manager repeats itself too** (PS-73): with direct tools and no orchestrator, it cycled five
    byte-identical calls until the run's model-call limit stopped it, every repeat a second payload in the context.
    **So does the orchestrator**: it re-dispatched a worker with a byte-identical brief, and
    called `grep('3f1c9d2a', '/')` hunting a check id. 25 of 194 recorded tool calls were exact repeats.
    **And a model told it is repeating can ask again regardless** (PS-74), so `TheModelWasTold` takes its tools away.
    """
    from rag_wright.harness.filesystem import TheSubjectIsNotAFilesystem
    from rag_wright.harness.seen import (
        question_encoder,
        OneAnswerPerTurn,
        RememberWhatWasCalled,
        TheModelWasTold,
        WhatTheRunHasSeen,
    )

    record = WhatTheRunHasSeen(repeatable=definition.repeatable,
                               question_argument=definition.question_argument,
                               same_question=definition.same_question)
    if seen is not None:  # the run's records, which a resumed run is built with again (PS-91)
        seen.keep(tier, record)
    return [OneAnswerPerTurn(definition.same_question), TheModelWasTold(),
            RememberWhatWasCalled(record, encoder=question_encoder() if definition.question_argument else None,
                                  carry_forward=definition.carry_forward),
            TheSubjectIsNotAFilesystem(record, signposts=definition.prompts)]




def orchestrator_subagent(context: Any, resources: Any, settings: Any, *, definition: Any,
                          **kwargs: Any) -> dict[str, Any]:
    """The orchestrator as the chat-manager sees it.

    A `CompiledSubAgent` rather than a `SubAgent` spec, because this tier is a deep agent in its own right:
    a `SubAgent` spec would have the parent build it, and its prompt, middleware and its
    workers would be the parent's to supply.
    """
    return {
        "name": "orchestrator",
        "description": definition.prompts.orchestrator_description,
        "runnable": build_orchestrator(context, resources, settings, definition=definition, **kwargs),
    }
