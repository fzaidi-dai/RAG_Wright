"""PS-32 (ADR-0139): the agent harness substrate, the engine's third public tier.

A product builds its agent on this: a chat-manager tier a person talks to, an orchestrator that plans, and
workers it dispatches, on Deep Agents / LangGraph. The product declares what only it knows -- its tools
(`ToolSurface`), the workers that hold them, its run context, its prompts, its rules -- in an
`AgentDefinition`, and the substrate derives the rest. It names no domain, no model, no vendor and no tenancy
shape: the run's context satisfies `RunScope` (a namespace prefix the product supplies), the model comes from
an engine profile id, and the product passes its checkpointer and memory store in.

**One door.** Everything the agent can do arrives through the product's tool surface, and every agent invocation
goes through `start_run` / `resume_run` / `stream_run`. The harness reaches the rest of the engine only through
`rag_wright.api` (an import contract in `pyproject.toml`), and nothing else in the engine imports the harness.
`__all__` is the public surface; anything not named here is the harness's own.
"""

from rag_wright.harness.accounting import accounted_run
from rag_wright.harness.agent_eval import (NoAnswer, RunPaused, RunStopped, ToolRefused, agent_task,
                                           answers_given_before)
from rag_wright.harness.agent import CHAT_MANAGER_PROMPT, build_chat_agent
from rag_wright.harness.budget import RunSpend, TierSpend, WhatTheRunSpent
from rag_wright.harness.code import CodeActing
from rag_wright.api import (BucketMount, FileTrajectories, HostCopy, OutputStore, PostgresTrajectories, ProviderCapabilities,
                            RunSummary, SandboxBackend, SandboxProfile, SandboxRun, SandboxSession, SnapshotGone, TrajectoryStore,
                            check_trajectory_store, export_trajectory, register_output_store, register_sandbox_backend,
                            register_sandbox_profile, sandbox_profile)
from rag_wright.harness.clarify import clarification_tool
from rag_wright.harness.confirm import ConfirmTheView
from rag_wright.harness.decisions import ANY_WORKER, DecisionPoint, RecordTheDecisions, WhatTheRunDecided
from rag_wright.harness.dispatch import DISPATCHES_PER_RUN
from rag_wright.harness.door import ENTRIES, AgentCapability, AgentDoor, NoSuchRun, NotWaiting, RunBusy
from rag_wright.harness.nesting import NESTED_AGENT, agent_tool
from rag_wright.harness.definition import (
    AgentDefinition,
    AgentPrompts,
    RoutingThresholds,
    RunBudget,
    SameQuestion,
    ToolSurface,
)
from rag_wright.harness.errors import ModelAttemptTooSlow, ModelTooSlow, ModelTurnTooSlow, error_middleware
from rag_wright.harness.events import RunEvent, translate, what_was_finished
from rag_wright.harness.faults import Fault, InjectFaults
from rag_wright.harness.grading import GRADER_ERROR, GradeThisTier, Grading, Verdict, grading_middleware, regrade, rule_tools
from rag_wright.harness.handover import aforget_held, forget_held
from rag_wright.harness.cases import load_cases, write_cases
from rag_wright.harness.judged import JudgedTurn, judged_turns
from rag_wright.harness.liveness import InMemoryRuns, Live, RunRegistry, ValkeyRuns
from rag_wright.harness.mcp import RUNNING, build_agent_mcp, build_operations_mcp, envelope
from rag_wright.harness.mcp_surface import CombinedSurface, McpToolSurface
from rag_wright.harness.oauth import DEFAULT_CLIENT_REDIRECTS, McpAuth, mcp_auth
from rag_wright.harness.memory import MemoryWithoutTenancy, scope_namespace_of, shared_namespace_of
from rag_wright.harness.models import agent_chat_model
from rag_wright.harness.judging import Called, Finding, Judge, Judgement, Same
from rag_wright.harness.voting import BestOf, Vote
from rag_wright.harness.patterns import Attempt, Cascade, Checked, Chosen, PatternRun, Route, RouteTask
from rag_wright.harness.policy import Refused, RoutePolicy, TaskKind
from rag_wright.harness.preflight import (
    STUB_ORCHESTRATOR_REPLY,
    WhatWillRun,
    only_the_chat_manager,
    report,
    stub_orchestrator,
    what_will_run,
)
from rag_wright.harness.recording import RecordTheContext, compare, describe, every_call, spend, transcript
from rag_wright.harness.rules import (
    Rule,
    blocked_without_saying_what_it_needs,
    broken,
    dispatched_more_than_once,
    guessed_identifiers,
    reached_elsewhere_after_a_refusal,
    instructions_for,
    reached_for_the_filesystem,
    rule_named,
    wrote_a_program_for_a_single_call,
)
from rag_wright.harness.runs import (
    Pending,
    RunOutcome,
    RunResult,
    outcome_of,
    read_run,
    stream_resume,
    resume_run,
    start_run,
    stream_run,
    thread_for,
)
from rag_wright.harness.scope import RunScope, scope_namespace, shared_namespace, thread_key, validate_scope
from rag_wright.harness.seen import WhatTheRunCalled, run_key
from rag_wright.harness.skills import ORCHESTRATING_PATH
from rag_wright.harness.tiers import (
    build_orchestrator,
    worker_operations,
)
from rag_wright.harness.tracing import harness_tracing_on
from rag_wright.harness.trajectory_store import register_trajectory_store
from rag_wright.harness.verdicts import RunVerdict, record_verdict, verdicts_on
from rag_wright.harness.withhold import withhold
from rag_wright.harness.workers import CANNOT_ASK, DO_WHAT_WAS_ASKED, WorkerReport, build_worker, worker_spec

__all__ = [
    # what a product declares
    "AgentDefinition", "AgentPrompts", "RoutingThresholds", "RunBudget", "SameQuestion", "ToolSurface", "RunScope",
    "validate_scope",
    # running an agent: the one door
    "start_run", "resume_run", "stream_run", "stream_resume", "read_run", "RunResult", "RunOutcome", "outcome_of", "thread_for",
    "Pending",
    # one door over the agent, opened at a configured tier, and the same agent served over MCP
    "AgentDoor", "AgentCapability", "agent_tool", "NESTED_AGENT", "ENTRIES", "NoSuchRun", "NotWaiting", "RunBusy", "build_agent_mcp", "build_operations_mcp", "envelope", "RUNNING",
    # MCP servers as tools a worker calls, beside the product's own (ADR-0166)
    "McpToolSurface", "CombinedSurface",
    # whether a run is still going, in one process or shared through Valkey
    "RunRegistry", "Live", "InMemoryRuns", "ValkeyRuns",
    # OAuth 2.1 for the MCP servers, by configuration
    "McpAuth", "mcp_auth", "DEFAULT_CLIENT_REDIRECTS",
    "build_chat_agent", "CHAT_MANAGER_PROMPT", "build_orchestrator", "agent_chat_model", "accounted_run", "run_key", "harness_tracing_on",
    # namespaces the product's stores are keyed by
    "scope_namespace", "shared_namespace", "thread_key", "MemoryWithoutTenancy", "scope_namespace_of",
    "shared_namespace_of",
    # which worker holds which operation, derived from the definition: for a product's guards on its own roster
    "worker_operations",
    "withhold", "DISPATCHES_PER_RUN",
    # workers and their reports; a worker that acts by writing code
    "worker_spec", "CodeActing",
    # how a worker's attempts are arranged, and the record each dispatch leaves
    "Route", "RouteTask", "Chosen", "Refused", "RoutePolicy", "TaskKind", "Cascade", "Vote", "BestOf", "Checked", "PatternRun", "Attempt",
    # whether two answers are the same, and whether one is good enough
    "Same", "Judge", "Judgement", "Finding", "Called",
    # where a worker's Python runs: named sandbox profiles over a provider
    "SandboxProfile", "HostCopy", "BucketMount", "ProviderCapabilities", "SandboxRun", "SnapshotGone", "SandboxSession", "SandboxBackend",
    "OutputStore", "register_sandbox_profile", "register_sandbox_backend", "register_output_store", "sandbox_profile", "WorkerReport", "CANNOT_ASK", "DO_WHAT_WAS_ASKED", "build_worker",
    # human in the loop and the run's event stream
    "clarification_tool", "ConfirmTheView", "RunEvent", "translate", "what_was_finished",
    # failures and their bounds
    "ModelTooSlow", "ModelAttemptTooSlow", "ModelTurnTooSlow", "error_middleware",
    # the rules a run is graded against, and the decisions it records
    "Rule", "dispatched_more_than_once", "reached_for_the_filesystem", "wrote_a_program_for_a_single_call",
    "guessed_identifiers", "reached_elsewhere_after_a_refusal", "blocked_without_saying_what_it_needs", "rule_named", "broken", "instructions_for", "DecisionPoint", "ANY_WORKER",
    "WhatTheRunDecided", "RecordTheDecisions",
    # what a run spent, tier by tier (PS-80)
    "WhatTheRunSpent", "RunSpend", "TierSpend",
    # what a run called, tier by tier, kept across a resume (PS-91)
    "WhatTheRunCalled",
    # results held by reference in the store, removed with a thread (PS-96)
    "forget_held", "aforget_held",
    "ORCHESTRATING_PATH",
    # the store each run's trajectory goes to
    "TrajectoryStore", "FileTrajectories", "PostgresTrajectories", "RunSummary", "register_trajectory_store",
    "check_trajectory_store", "export_trajectory", "RunVerdict", "record_verdict", "verdicts_on",
    "JudgedTurn", "judged_turns", "write_cases", "load_cases",
    "agent_task", "answers_given_before", "NoAnswer", "RunStopped", "RunPaused", "ToolRefused",
    # what a run did, recorded; and grading it against the rules
    "RecordTheContext", "every_call", "spend", "compare", "transcript", "describe",
    "Grading", "regrade", "GradeThisTier", "grading_middleware", "rule_tools", "Verdict", "GRADER_ERROR",
    # an eval's instruments: faults on demand, and what a run will build
    "Fault", "InjectFaults", "WhatWillRun", "what_will_run", "report", "only_the_chat_manager", "stub_orchestrator",
    "STUB_ORCHESTRATOR_REPLY",
]
