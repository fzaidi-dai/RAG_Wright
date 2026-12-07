# ADR-0160: The chat-manager talks, delegates and relays; every operation is a worker's

**Status:** accepted · **Date:** 2026-12-07 · **Amends:** ADR-0146 (D1's options), ADR-0139 (the tier split a
product declared) · **Related:** PS-84 (the orchestrator calls no operation), PS-76, PS-87, TexWright ADR-0060

## Context

A product declared which of its operations needed planning (`AgentDefinition.planning`), and the chat-manager held the
rest directly (`direct_names`, `chat_manager_tools`), so that a listing would not pay for three tiers of model calls.
Built on in TexWright, the direct surface cost more than it saved:

- The chat-manager resolved requests itself and rarely delegated. With one query tool left on it, a live run delegated
  0 questions of 10; once that tool moved to a worker, delegation worked.
- Holding the schema, it concluded it could not answer and refused without asking the orchestrator.
- Its tools duplicated the workers', so the tier split had to be debugged and then forced by prompt. Eight prompt
  rewrites and a reworded delegation description did not stop it answering from its own tools.
- Mechanisms existed only to restrain it: `TheReportIsTheAnswer` (PS-76: it re-derived a delegated report with its own
  reads, 31k to 330k input tokens), and the `answer` route PS-87 had to withdraw.

TexWright ended with every operation behind a worker (its ADR-0060), reaching that shape through the engine by putting
every operation in `planning`. The hop it gave up is one model call on the chat-manager, reasoning off.

## Decision

1. **The chat-manager holds no product tool.** It talks with the person, asks (`ask_the_user`), delegates to the
   orchestrator (`task`), relays what comes back, and keeps its thread and memory.
2. **Every operation on the agent's tool surface (`ToolSurface.exposed_names`) is held by a worker**, and a definition
   with one no worker holds is refused when the agent is built: the model would be offered an operation no tier can
   run. Operations registered in ARD or implemented but left off the agent's surface are not affected. `AgentDefinition.planning`, `direct_names` and `chat_manager_tools` are removed;
   which worker holds what is still derived (`worker_operations`).
3. **D1 chooses between asking, delegating and replying.** There is no direct-tool route. `reply` is not PS-87's
   `answer`: it leaves the turn to the chat-manager's model with every tool, `task` included, so a data question routed
   there can still be delegated, and its probability is not recorded as the confidence of what the model then chose.
   Measured live before it existed: a person's "confirm it in one sentence" was routed to `delegate` and the question
   asked again, in 3 runs of 6; with it, 6 of 6 completed.
4. **A run's first message goes to the orchestrator verbatim** (`TheFirstBriefIsVerbatim`), routed or not. Told to hand
   the request over as the person put it, the chat-manager still added details nobody asked for, and the orchestrator
   dispatched its worker six times for a two-item list (26 to 34 calls, $0.05 to $0.20 a question; verbatim, 11 calls
   and $0.003). A first message has no earlier turns to refer back to (B1); a later one, or one the person has since
   answered a question about, keeps the brief the model wrote.
5. **The engine writes the chat-manager's role** (`CHAT_MANAGER_PROMPT`: delegate the request, present what comes back,
   ask when you cannot tell, keep the conversation, decline what is out of scope). `AgentPrompts.chat` is what a
   product adds to it: its vocabulary, its screens, what it declines.
6. `TheReportIsTheAnswer` is removed: it took the chat-manager's direct tools away once a report was back, and there
   are none.

## Consequences

- Breaking for a product: drop `planning=` from its `AgentDefinition`, give every exposed operation to a worker, and
  cut its chat prompt down to what it adds. The migration guide lists the steps.
- Every request that needs data costs the orchestrator's call. That is the trade TexWright measured and chose.
- The routing gold set for D1 was relabelled (a direct tool became `delegate`, `answer` became `reply`), and Loom's
  record reads moved to a `records_worker`.
- ADR-0146's D1 measurements (four and twelve direct tools) describe the old option space; D2 and B1 are unchanged.
