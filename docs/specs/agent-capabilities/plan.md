# Agent capabilities (PS-33): an `agent` capability kind

**Status:** approved 2026-12-07 with the `worker` entry; starts after CM-1 (the chat-manager made chat-only) · **Date:** 2026-12-07 · **Amends:** ADR-0041 (the kind rubric), ADR-0156
(the invokable kinds) · **Builds on:** ADR-0159 (the harness behind one door)

## Why

A product's agent can be driven today through its `AgentDoor`, from MCP or a route. It cannot be **registered under
a capability name, discovered in the catalog and ARD, and invoked by name** the way a subgraph or model is. So one
agent cannot call another as a capability, and an agent has no typed contract at its boundary. PS-33 closes that.

## What exists, and the one constraint

- `rag_wright.api.invoke`: `ainvoke_subgraph`, `invoke_model`, `ainvoke_model`. Each validates against the catalog,
  resolves `impl_ref` lazily, binds the workspace's models and opens a trace span.
- `rag_wright.harness.AgentDoor`: `ask` / `answer` / `read`, the entry tier set by configuration, a paused run's
  `Pending` and a `RunOutcome`.
- **Import contracts:** `rag_wright.api` may not import `rag_wright.harness`. So the invoker in `api` speaks to a
  small protocol (an object with `ask` and `answer`) that the door satisfies, never to the door itself.

## Decisions proposed

0. **An agent capability is a door; its configured `entry` is its shape**, with nothing else coupled to the choice:
   `worker` (one named worker, a Deep Agent with its tools, run as the whole agent; added in AG-2), `orchestrator`
   (planning plus workers; **the default for a capability**, since its caller has no conversation to hold) or
   `chat_manager` (the whole assistant, for a capability meant to carry a conversation). Contracts, pausing,
   limits, ARD and MCP behave the same for all three.

1. **A new kind, `agent`:** a harness compiled to a LangGraph graph that plans, calls tools or workers, and may
   pause for an answer. Rubric line for ADR-0041: more than one model call **and the chaining is the model's own**
   (a `subgraph` chains deterministically). It is a callable kind with `response_bounds`.
2. **The manifest declares the boundary:** an input contract and an output contract (Pydantic, by `impl_ref`), and
   whether the agent may pause (`interrupts: bool`). The `impl_ref` resolves to a factory
   `(resources) -> door-like object`.
3. **`ainvoke_agent(name, inputs, *, resources, run_id=None, answer=None) -> AgentResult`** on `rag_wright.api`.
   - Typed input becomes the message and the run's context.
   - The output is held to the contract through `response_format`. A run that does not produce it follows the
     graceful-degrade rule: a declared degrade value plus the outcome, never a raw error.
   - `AgentResult` is either **done** (`output`, `outcome`, `run_id`) or **suspended** (`run_id`, the `Pending`'s
     question and needs). Resuming is the same call with `run_id` and `answer`. A suspended result from an agent
     that declared `interrupts=False` is refused.
4. **Limits pass down nested agents:** the deadline, the cost budget and a dispatch depth or limit. They are
   carried in a context variable that the invoker sets, so an agent invoked from inside another agent's tool gets
   what remains of its caller's limits, not a fresh set. Going over a limit is a `RunOutcome`, not an exception.
5. **Discovery and serving.**
   - ARD: an agent's card is published with its own media type. Open question 1 below.
   - The operations MCP adapter serves agent capabilities through the existing door tools (`ask`, `answer`,
     `status`) rather than refusing them.
6. **A worked example and an eval:** an agent capability over the neutral quickstart corpus (public data). Its eval
   follows the `creating-evals` skill, with a gate on the output contract and on behaviour classes (answers,
   pauses when it should, degrades).

## Tasks (one at a time, each with its gate)

| Id | Task | Verify |
|---|---|---|
| CM-1 | Before AG-1: the chat-manager holds no product tool and talks, asks, delegates and relays (ADR-0160). `planning`, `direct_names`, `chat_manager_tools` and `TheReportIsTheAnswer` removed; every exposed operation held by a worker or the build is refused; D1 is ask or delegate; the engine writes the chat-manager's role (`CHAT_MANAGER_PROMPT`); `reply` route and the verbatim first brief, from the live gate. Status: done 2026-12-07. | `tests/harness/test_harness_chat_only.py`; the harness suite; live: a three-tier run on a real model. |
| AG-1 | The `agent` kind: `EntryKind`, `CALLABLE_KINDS`, the media type, the manifest fields (input and output contracts, `interrupts`, degrade), the rubric in ADR-0041, and the catalog guard. | Hermetic manifest tests; the arch and doc guards. |
| AG-2 | The `worker` entry on `AgentDoor` (one named worker as the whole agent), then `ainvoke_agent` and `AgentResult`: typed input in, the output contract out with the degrade rule, suspend and resume, over the door protocol, with no harness import. | Hermetic tests with a scripted model; import contracts; live: one agent capability invoked by name, paused and resumed. |
| AG-3 | Limits down nested agents: deadline, budget and depth carried by the invoker; an agent calling an agent capability from a tool. | Hermetic nesting tests (inherited, exhausted, depth refused); live: two-level nesting. |
| AG-4 | Discovery and serving: ARD publication of an agent card; agent capabilities served over MCP through the door tools. | Publish to a temporary root; MCP client tests (plain and task-capable). |
| AG-5 | The worked example on public data, its eval, and the docs (`docs/harness.md`, the authoring and harness skills, the API reference). | Eval run live with X/N progress; doc and skill guards. |

## Open questions

1. **The ARD media type for an agent.** The candidates are an A2A agent card (`application/a2a-agent-card+json`, if
   the ARD spec lists it) or our own vendor type beside the function one. I will ground it against the ARD spec in
   AG-1 and take A2A if it is listed.
2. **Is "invoked by name" enough for nesting?** Or should an agent also be able to hand a worker slot to another
   agent capability inside the harness (`worker_spec` pointing at a capability)? I propose invocation through a
   tool first (AG-3), with worker slots later only if a product asks.
