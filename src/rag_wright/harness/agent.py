"""The agent a run is conducted by.

**The top of three tiers.** The harness has three -- chat-manager, orchestrator, workers -- and this
module builds the chat-manager: the conversation. It asks the person, delegates to the orchestrator, and relays
what comes back. It holds no product tool (ADR-0160): every operation is a worker's.

**Built per run, not per process.** Every tool in the manifest closes over the run's context, so an
agent assembled from one is tenant-specific and must not be cached or pooled across runs — `tools.py`
records the consequence, and this is where it binds.

**The system prompt is a guardrail, not decoration.** It tells the model that its scope is the run's scope and
that it cannot widen it, because the alternative is a model that *tries* — and a tool that refuses is a
better answer than a prompt that persuades. The prompt never carries the tenant: tenancy is kept out
of everything the model can read, and a workspace id in a system prompt is a workspace id an injected
passage can quote back.
"""

from __future__ import annotations

from typing import Any

from deepagents import create_deep_agent
from langgraph.checkpoint.memory import InMemorySaver

from rag_wright.harness.budget import CHAT_MANAGER, WhatTheRunSpent, run_budget
from rag_wright.harness.clarify import clarification_tool
from rag_wright.harness.confirm import ConfirmTheView
from rag_wright.harness.decider import Decider
from rag_wright.harness.decisions import RecordTheDecisions, WhatTheRunDecided
from rag_wright.harness.dispatch import dispatch_bound
from rag_wright.harness.errors import error_middleware
from rag_wright.harness.grading import Grading, graded
from rag_wright.harness.handover import by_reference, store_for_holding
from rag_wright.harness.memory import (
    MEMORY_SOURCES,
    build_memory_backend,
    memory_permissions,
)
from rag_wright.harness.models import agent_chat_model, catch_all_disabled
from rag_wright.harness.routing import RouteTheTurn, TheFirstBriefIsVerbatim
from rag_wright.harness.scope import RunScope
from rag_wright.harness.seen import WhatTheRunCalled
from rag_wright.harness.tiers import orchestrator_subagent, remembering
from rag_wright.harness.stalled import stall_guard
from rag_wright.harness.withhold import WITHHELD_FROM_CHAT, withhold

#: **What a chat-manager turn may produce, and why there is a number here at all**. With
#: reasoning off the measured turn was 42 output tokens; a cap of 2048 is ~50x that, so it cannot
#: truncate real work, and it bounds the runaway the resume block already records (8192 tokens, 104.5s).
#: A turn that can outlive its own deadline makes the deadline decorative and the retry pointless.
CHAT_TURN_TOKEN_CAP = 2048

#: **The chat-manager's role, the same for every product** (ADR-0160), so it is the engine's to write. A product adds
#: its vocabulary, its screens and what it declines (`AgentPrompts.chat`); it does not restate the role.
CHAT_MANAGER_PROMPT = """You are the conversation. You talk with the person, and the work is done beneath you.

- **Delegate the request.** Anything that needs data, a search, a reading, a comparison or a check goes to the \
orchestrator with the `task` tool. Hand it over as the person put it, with what they are looking at: do not add \
details they did not ask for, and do not say where or how to look. You do not read the records yourself: you have \
no tool that does, and what you remember of them is not grounds for an answer.
- **Present what comes back.** The orchestrator's report is the answer: relay it faithfully and plainly, with its \
citations. "That is not recorded" is an answer you relay, not one you decide.
- **Ask when you cannot tell.** When the request is ambiguous or a detail only the person knows is missing, ask \
with `ask_the_user`, one clear question.
- **Keep the conversation.** Follow what was said earlier in this thread, and resolve "it", "those" and "the \
second one" from it before you delegate.
- **Decline what is out of scope** in one sentence, and say what you can help with."""


def chat_prompt(definition: Any) -> str:
    """The chat-manager's system prompt: the engine's role, then what the product adds."""
    added = definition.prompts.chat.strip()
    return f"{CHAT_MANAGER_PROMPT}\n\n{added}" if added else CHAT_MANAGER_PROMPT


def chat_thinking() -> Any:
    """The conversation tier does not reason, and this is measured rather than preferred.

    Same question, same 10 tools, same model: reasoning ON took **34.8s** and 1,812 output tokens (1,905
    of them reasoning); reasoning OFF took **4.3s** and 42 tokens. **Both chose `list_documents`.**
    The tier's job is `D1` -- ask, delegate or reply -- which is a
    classification, and 1,905 tokens of deliberation bought nothing.

    It is a MIDDLEWARE because a `ProviderProfile` keys on the model and both tiers run the same one;
    the same reason `withhold.py` exists.
    """
    from rag_wright.harness.thinking import HowMuchToThink

    return HowMuchToThink(reasoning=False, tier="chat-manager", max_tokens=CHAT_TURN_TOKEN_CAP)


def forces_a_tool(definition: Any, settings: Any, model: Any = None) -> bool:
    """Whether the router may FORCE the one tool it chose (HD-9): only for the configured model, and only when its
    profile is measured to honour a forced tool choice. A model passed in has no profile to say so."""
    from rag_wright.api import profile_for

    return model is None and profile_for(definition.model_id_for(settings)).forced_tool_choice


def build_chat_agent(
    context: RunScope,
    #: The product's own per-run resource bundle, opaque here: the substrate hands it
    #: to the product's tools and workers and never reads a field off it.
    resources: Any,
    settings: Any,
    *,
    model: Any = None,
    #: The product's agent: its tool surface, planning classification, worker roster and context type.
    #: **Required, with no default** -- see `tiers.build_orchestrator` for why the default had to go.
    definition: Any,
    checkpointer: Any = None,
    store: Any = None,
    ledger: Any = None,
    #: Opt-in: record and grade every tier the definition has a rule for (`Grading`). `None` builds no grader.
    grading: Grading | None = None,
    #: The run's tally of what each tier spent (`WhatTheRunSpent`), for the product to read after the run (PS-80). One
    #: is made when none is given: every tier is held to `definition.budget` either way.
    spent: WhatTheRunSpent | None = None,
    #: The run's call records (`WhatTheRunCalled`), every tier's and every worker's. **Pass the same one to the agent a
    #: resume is built with**, as `ledger` and `spent`: without it a resumed run starts with none, and a call the paused
    #: half made runs again (PS-91). One is made when none is given.
    seen: WhatTheRunCalled | None = None,
) -> Any:
    """The chat-manager for one run, holding the manifest bound to that run's scope.

    **`model`, when given, is the model of every tier this builds** -- the chat-manager and the orchestrator
    beneath it. When it is not, each tier builds the product's configured one (`definition.model_id_for`).

    **A `context_schema` is required, not conventional.** It comes from `definition.context_schema` --
    the product's own context type, which the substrate never names -- and `start_run` refuses an agent
    without one, because an agent compiled with `context_schema=None` accepts `context=` and drops it
    silently.

    **The checkpointer defaults to in-memory, which is a real limitation.** A run
    outlives the view that started it, and an in-memory saver does not outlive the process. A
    durable checkpointer is the caller's to pass, and re-attaching to a run by id is the requirement that
    forces it.
    """

    # **One ledger for the whole run, shared by every tier**. A dispatch is recorded by the
    # worker and attributed to the orchestrator, and `D1` is taken up here -- so a ledger per tier could
    # never say that the worker this run re-dispatched had already answered. Built here rather than held
    # per process because an agent is built per run: the ledger lives and dies with the run it describes,
    # which is also what keeps one scope's briefs out of another's memory.
    decisions = (ledger if ledger is not None
                 else WhatTheRunDecided(points=definition.decision_points))

    tally = spent if spent is not None else WhatTheRunSpent()
    calls = seen if seen is not None else WhatTheRunCalled()
    # Where large results are held (PS-96): refused here, before anything is built, for a durable run with no store.
    holding = store_for_holding(definition, store, checkpointer)
    orchestrator = orchestrator_subagent(context, resources, settings, ledger=decisions, definition=definition,
                                         model=model, grading=grading, spent=tally, seen=calls)

    memory: dict[str, Any] = {}
    if store is not None:
        # **Memory is granted, never assumed.** With no store there is no durable memory at all, which is
        # the right behaviour for a test and for any caller that has not decided where memory lives --
        # rather than silently falling back to a namespace shared by every tenant, which is exactly what
        # `StoreBackend(namespace=None)` would do.
        memory = {
            "backend": build_memory_backend(store),
            "memory": MEMORY_SOURCES,
            "permissions": memory_permissions(),
        }

    # **No product tool** (ADR-0160): asking is the one tool of its own; delegating is the orchestrator subagent.
    tools = [clarification_tool()]

    return create_deep_agent(
        model=catch_all_disabled(model) if model is not None else agent_chat_model(
            settings, definition.model_id_for(settings)),
        tools=tools,
        # **The model given is the model every tier uses** (PS-48c). Passed to the chat-manager only, the
        # orchestrator built its own from configuration, so a scripted agent made a real call on delegating.
        subagents=[orchestrator],
        system_prompt=chat_prompt(definition),
        context_schema=definition.context_schema,
        # **The four error levels, and the one exception that halts.** Without this the library's defaults
        # apply: `retry_on=(Exception,)` would retry a `ScopeViolation` -- re-attempting a leak, with
        # backoff -- and nothing would cap a runaway loop.
        middleware=[
            # **Per-AGENT, not per-model**. `HarnessProfileConfig.excluded_tools` keys on the
            # model, and both tiers run the same one -- it would take from the orchestrator whatever
            # is taken from this tier.
            withhold(*WITHHELD_FROM_CHAT),
            chat_thinking(),
            # **A count, not a request**. Measured: this tier delegated 3 times with reasoning
            # on and 24 with it off, each time after reading "Complete -- nothing further is needed".
            # Both numbers are the model's judgement; this one is not.
            dispatch_bound(spent=tally),
            RecordTheDecisions(decisions, tier="chat-manager",
                               read_framing=definition.read_framing),  # the top tier: nobody dispatches it
            # Outer of the run record, so a repeat is recognised by the values a tool receives (PS-96).
            *by_reference(definition, answers=True),
            *remembering(definition, calls, "chat-manager"), ConfirmTheView(), *error_middleware(retry_on=definition.retry_on,
                             message_for=definition.message_for, top=True),
            # Outer of the router, so a turn it settles without a model call is still recorded.
            *graded("chat-manager", "chat-manager", definition, settings, grading),
            # A run's first message goes down as the person said it, routed or not (ADR-0160).
            TheFirstBriefIsVerbatim(orchestrator=orchestrator["name"]),
            # **Innermost**, so everything above still shapes and observes the routed call (ADR-0146); absent when the
            # product turned routing off.
            *([RouteTheTurn(Decider(ledger=decisions),
                            delegating=definition.prompts.orchestrator_description, orchestrator=orchestrator["name"],
                            thresholds=definition.routing, force=forces_a_tool(definition, settings, model))]
              if definition.routing is not None else []),
            # A reply that does nothing is asked for once, then ends the tier (PS-93); outside the budget, so it counts.
            stall_guard("chat-manager", top=True),
            # Innermost: it counts the calls that reached the model, and holds the tier to the run's budget.
            run_budget(tally, definition, tier="chat-manager", depth=CHAT_MANAGER),
        ],
        checkpointer=checkpointer if checkpointer is not None else InMemorySaver(),
        # Every tier's held results: the orchestrator and the workers run nested, on this graph's store.
        store=holding,
        **memory,
    )
