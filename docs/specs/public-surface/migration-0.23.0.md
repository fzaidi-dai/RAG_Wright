# Migrating to the next release: the chat-manager holds no product tool

For a product building on `rag_wright.harness` (TexWright, RuleWright). Written ahead of the release, for CM-1
(ADR-0160). **A product that installs the engine editable from a checkout runs it as soon as it lands on `main`.**

## 1. Breaking: what you must change

| Change | What to do |
|---|---|
| **`AgentDefinition.planning` is gone.** There is no tier split to declare: the chat-manager holds no product tool. | Remove `planning=` from your `AgentDefinition`. |
| **Every operation on the agent's tool surface (`exposed_names`) must be held by a worker**, or `build_chat_agent` / `build_orchestrator` raises `ValueError: no worker holds [...]`. Operations registered in ARD or implemented but not on the agent's surface are not affected: leave a future one off the surface until a worker holds it. | Give each operation the chat-manager used to hold directly to a worker: an existing one, or a records worker that holds your reads. TexWright already has none on the chat-manager. |
| **`chat_manager_tools` and `direct_names` are removed** from `rag_wright.harness`. | Drop the imports. A guard on your roster uses `worker_operations(definition, context)`, which must equal `definition.surface.exposed_names`. |
| **`AgentPrompts.chat` is added to the engine's role**, not used alone: the system prompt is `CHAT_MANAGER_PROMPT` followed by your `chat`. | Cut your chat prompt down to what is yours: the product's vocabulary, its screens and the views a person may have open, what it declines. Remove what the role now says (delegate the request, present what comes back, ask when you cannot tell, keep the conversation). TexWright's generic core is what the engine's role was written from. |

## 2. Behaviour you will see, with no code change

- **D1 offers `delegate`, `ask_the_user` and `reply`.** A request that went to a direct tool goes to the orchestrator.
  `reply` leaves a greeting or a confirmation to the chat-manager's model with every tool.
- **A run's first message reaches the orchestrator verbatim**, whoever wrote the brief (`TheFirstBriefIsVerbatim`): a
  test whose scripted orchestrator keys on a brief the chat-manager wrote now sees the person's words.
- **`TheReportIsTheAnswer` is removed**: it took the chat-manager's direct tools away once a report was back, and there
  are none to take.
- Your `orchestrator_description` is what the chat-manager and the decision model read about delegating: describe
  everything the agent can do, reads included.

## 3. TexWright

Its definition (`src/texwright/agent/definition.py`) puts every operation in `planning` to empty the direct surface:
remove the argument, and confirm every operation is held by one of its three workers (`refuse_unworked` already
required it). `tests/agent/test_what_the_router_reads.py` uses `direct_names`; the condition it guarded ("holds no
tools" is claimed exactly when the direct surface is empty) is now always true, so the test can assert the claim
alone. Its chat prompt keeps the vocabulary list, `screens_block()`, its per-tier rules and the `<on_screen>` framing.
