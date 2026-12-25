# The agent harness: reference design

**What this is.** The design reference for `rag_wright.harness`, the engine's third public tier, for a developer
building a product's agent on it: the idea, every customization point with its API, and where the substrate goes
quiet rather than failing. RuleWright, the first product built on the tier, drafted it.

**The tables are generated** from the installed tier by `scripts/build_harness_doc.py`, and the test suite fails if
they drift (`tests/arch/test_api_docs_current.py`). Edit the prose; regenerate the tables.
<!-- generated:counts -->
162 public names; `AgentDefinition` has 20 fields (14 required; optional: `routing`, `budget`, `hold_over`, `shown_in_full`, `same_question`, `views`); `AgentPrompts` has 11 fields, every one required.
<!-- /generated -->

| document | answers |
|---|---|
| ADR-0139 | why the substrate is engine scope |
| [`docs/api/harness.md`](api/harness.md) | every signature and docstring |
| `building-an-agent-harness` (skill) | the practice: the doors the domain comes through, the build order, the lessons |
| [`configuration.md`](configuration.md#environment-variables) | the tier's environment variables |
| this document | the design, and what a product must declare |

---

## 1. The idea

The substrate runs an agent; it does not know your domain. It owns the parts that are expensive to get right:

- **Three tiers.** A chat-manager a person talks to, an orchestrator that plans, and dispatched workers. **The
  chat-manager holds no product tool** (ADR-0160): it talks, asks, delegates to the orchestrator and relays what
  comes back, under a role the engine writes (`CHAT_MANAGER_PROMPT`) and your `AgentPrompts.chat` adds to. The
  orchestrator plans from each worker's description (to which the engine adds what that worker can call) and calls
  no operation itself, so every operation on the agent's tool surface (`exposed_names`) must be held by a worker, or
  the build is refused. Operations registered in ARD but left off the surface are not affected.
  Measured in TexWright: with even one query tool, the chat-manager answered from it and delegated 0 questions of
  10; the hop it saved was one model call.
- **One entry point per lifecycle event**, because runtime context is per invocation: a resume without it would wake
  every tool with no scope.
- **The failure model**: named retry sets, a per-attempt clock inside the retry and a whole-turn ceiling outside it,
  call and tool caps, and no retry after a deadline breach.
- **Human-in-the-loop under replay.** An interrupt replays the node, so anything before the question runs twice; the
  protocol is built around that.
- **Memory** with a namespace factory that refuses rather than falling back, run records that recognise a repeated
  ask, checkpoints, metering, tracing, and grading against your own rules.

**What it never holds:** your tools, workers, prompts, scope shape, retry set, model id, rules or decision points.
Those are the fields of an `AgentDefinition`, and the substrate reads nothing else about you.

**The asymmetry.** `AgentDefinition` and `AgentPrompts` are **total**: every field without a default is required, so
an agent cannot be under-declared. The per-worker builder `worker_spec` is **permissive**, and that is where silence
lives (section 6).

---

## 2. `AgentDefinition`: what a product declares

Hand one object to the builders. A value that follows from two others is derived, not accepted: which worker holds
which operation comes from the workers themselves.

<!-- generated:definition -->
| field | type | what it is for |
|---|---|---|
| `surface` | `ToolSurface` | What a product offers an agent run, and the two things the substrate asks about it. |
| `workers` | `tuple[Any, ...]` | The worker factories the orchestrator may dispatch. |
| `context_schema` | `Any` | The type a run's context has, passed to the agent as `context_schema`; it must satisfy `RunScope`. The product's context stays its own: typed ids, its own construction rule, whatever else it wants. |
| `retry_on` | `tuple[type[BaseException], ...]` | Which exceptions the retry middleware may re-attempt. **Named, never `Exception`** -- the library's default would retry a scope violation, which is re-attempting a leak with backoff. |
| `message_for` | `Any` | `(error) -> str \| None`: what the model is told about a failure, or `None` to let it surface. Never asked about a failure in `retry_on`: that one is retried, and surfaces once the retries are spent. |
| `model_id_for` | `Any` | `(settings) -> str`: the ENGINE model id this product's agent reasons with (a registered profile's key). A model id is configuration: adopting a better model is a new profile and a changed setting. |
| `prompts` | `AgentPrompts` | Every word this product says to its model (`AgentPrompts`). |
| `repeatable` | `frozenset[str]` | Tools whose answer is the same twice in one run, so a repeat is served from the record, on every tier: the chat-manager, the orchestrator and each worker. A tool not listed runs every time it is called. A served reply carries `artifact={"served_from_record": n}`, and once one call is served a second time to the same context the model's next call has no tools, so it answers from what it has; a re-dispatched worker is a fresh context, so it counts from its own first repeat. When the earlier result is in the asking context, a served reply quotes it (its `result`/`detail`/`answer`/`note` headline when it is a dict carrying one) and says which it quotes; a quote over 400 characters says it is cut, with both lengths. When it is not (a re-dispatched worker), the reply carries the whole result; the tool still does not run. A run resumed on a rebuilt agent keeps its record when both are built with the same `seen=`. |
| `question_argument` | `dict[str, str]` | `{tool: argument}` -- which argument carries a QUESTION, so two phrasings of one ask are one ask. |
| `framings` | `tuple[str, ...]` | Tools that FRAME a request rather than answer it, for the framing decision point. |
| `carry_forward` | `Any` | `(record, tool, content) -> content \| None`, or `None`: the product's chance to amend a result in the light of what this run already found. `None` amends nothing. |
| `rules` | `tuple[Any, ...]` | The rules this product holds its own runs to (`Rule`). The grading machinery is the substrate's; the rubric is not. Read by the builders when a run is given `grading=`: each tier with a rule is recorded and graded. |
| `decision_points` | `tuple[Any, ...]` | The decisions a run of this product takes; the ledger reads each point's option space from here. |
| `read_framing` | `Any` | `(tool_name, parsed_result) -> {chose, confidence, inputs} \| None`: how this product reads its own framing tool's reply. |
| `routing` | `RoutingThresholds \| None` | When the decision model's routing answers are taken (ADR-0146). Optional: the measured defaults. `None` turns routing off: no tier asks the decision model, and nothing is sent to its provider. |
| `budget` | `RunBudget` | What one question may spend across every tier, each tier keeping a reserve for the tiers above it. |
| `hold_over` | `int \| None` | Results longer than this, as JSON characters, are held by reference: a product tool's result where the tool runs, and a worker report's field on the orchestrator. The model is shown a reference and the result's own summary (`result`/`detail`/`answer`/`note`) or its shape; the data stays in the LangGraph store, so a durable run needs `store=`. `None` turns holding off: every result is shown in full. |
| `shown_in_full` | `frozenset[str]` | Tools whose results are always shown in full, for a worker that must reason over the whole of one. |
| `same_question` | `dict[str, SameQuestion]` | `{tool: SameQuestion}`: when two calls to a `repeatable` tool written differently ask the same question, so the second is served from the record: an argument whose order does not matter, and a page size with the product's test of whether a page held every match. A tool not listed is the same question only byte for byte. |
| `views` | `dict[str, Any]` | `{tool name: HtmlView \| PrefabView}` (ADR-0166): how a tool's result is shown, in a run's client (a `view` run event) and on any MCP host. One registry for both: pass it to `build_operations_mcp(views=definition.views)` too. Keyed by the name the tool is called by; a name no worker's tool has is refused when the agent is built. |
<!-- /generated -->

---

## 3. `AgentPrompts`: what your agent says

Every word the model reads is the product's; the substrate ships no prompt.

<!-- generated:prompts -->
| field | type | what it is for |
|---|---|---|
| `chat` | `str` | What this product adds to the chat-manager's prompt: its vocabulary, its screens, what it declines. The role itself -- talk, ask, delegate, relay -- is the engine's (`CHAT_MANAGER_PROMPT`) and comes first. |
| `orchestrator` | `str` | The orchestrator's, with the product's worker roster already interpolated into it. |
| `memory` | `str` | One line of guidance about the agent's own memory, shown above whatever is in it. |
| `skills` | `dict[str, str]` | `{published path: text}` -- the procedures a tier may read when they apply. |
| `skills_preamble` | `str` | The paragraph that introduces the skills above. |
| `not_a_filesystem` | `str` | The signpost a wrong filesystem call is answered with by default (it names the product's own tools). Every tier reads it, workers included, so it names no route only one tier has (a worker cannot delegate). |
| `looking_for_subjects` | `str` | The signpost for a filesystem search plainly hunting the subject documents (a path or pattern ending in one of `subject_file_endings`): it says where those documents ARE, rather than where they are not. |
| `subject_file_endings` | `tuple[str, ...]` | File extensions that mean "this model is hunting the subject documents it was shown", not notes. |
| `worker_filesystem_note` | `str` | What a worker is told about its own filesystem: `worker_spec(definition=)` appends it to each worker's prompt. |
| `orchestrator_description` | `str` | How the orchestrator is described to the chat-manager: the `description` of its compiled subagent, which is what the chat-manager reads when deciding whether to hand a request down. |
| `label` | `str` | What the model is shown as the SOURCE of the skills: the product's name. |
<!-- /generated -->

**Constraints on your text.** `skills_preamble` must contain the slots
`{skills_list}{skills_locations}{skills_load_warnings}` or the build raises. Each skill is published at
`/skills/<name>/SKILL.md` and opens with YAML frontmatter carrying a `name` and a `description`, or `AgentPrompts`
raises (otherwise the skills middleware would skip it silently). No prompt may name a scope identifier: an injected
instruction in an uploaded document can quote back whatever the prompt contains.

**The signposts never stand between a tier and its own files.** `/memories/`, `/large_tool_results/` and `/skills/`
are the agent's own space, so `read_file` reaches them; any other path gets your `not_a_filesystem` or
`looking_for_subjects` text.

---

## 4. The two protocols

<!-- generated:tool_surface -->
**`ToolSurface`**: What a product offers an agent run, and the two things the substrate asks about it.

| member | shape |
|---|---|
| `build` | `(self, context: 'Any', resources: 'Any', *, only: 'Any' = None) -> 'list[Any]'` |
| `exposed_names` | a property |
<!-- /generated -->

<!-- generated:run_scope -->
**`RunScope`**: The only thing the substrate needs to know about a run's tenancy.

| member | shape |
|---|---|
| `scope` | `tuple[str, ...]` |
| `shared_scope` | `tuple[str, ...] \| None` |
<!-- /generated -->

**`scope` is opaque to the substrate.** It keys the memory namespaces and the run's thread; products with two or three
scope levels differ only in the tuple. `shared_scope` is the one wider scope a run may promote a learned fact into, and
must be a strict, non-empty prefix of `scope`, so a sideways scope or the root is unrepresentable. The memory mounts
are `/memories/scope/`, `/memories/shared/` and the read-only `/memories/product/`.

---

## 5. Entry points and builders

Runs (`outcome` is read with `read_run`):

<!-- generated:runs -->
| name | what it does |
|---|---|
| `start_run` | Begin a run under `context`, and supply it to every invocation. |
| `resume_run` | Answer a run that paused for a person, and re-supply its context. |
| `stream_run` | Begin a run and yield `(run_id, namespace, mode, chunk)` as it happens. |
| `read_run` | Where a run got to, by its id alone — or `None` if it is not this scope's. |
<!-- /generated -->

**A paused run says what it asked.** `RunResult.waiting_on` is a `Pending` while the run waits on a person, else
`None`; `start_run`, `resume_run` and `read_run` all fill it (the last from the checkpoint alone, so a reloaded page
shows the question). `kind` is `ask_the_user` (the chat-manager asked), `confirm_view` (the view moved) or
`batched_needs` (workers' needs, asked by the orchestrator); `question` is the message to show and `needs` the
questions behind it, for a form. Two questions pending at once are one `batched_needs`, and the one answer goes to
each. On the stream, `translate` emits one `waiting` event with the same fields.

**A worker with a `pattern` (section 15) tells the client which member is working** (WP-3). A `member` event comes before each attempt:
`worker`, `member`, `model_id` and `why` it was chosen. Its namespace is the one that member's own `tool`, `token` and
`view` events carry, so a client files them under it. A `dispatch` event carries the dispatch's record (`PatternRun` as
plain data: the members, and each attempt's outcome, calls, tokens and cost) each time an attempt ends, fails or pauses,
in the namespace of the worker; the last one told there stands. **Keep that one if you want the record**: the door drops a
finished run's tally, and a run started without `on_event` tells nobody. Both name models and `dispatch` carries cost,
so choose what of them your users see before you forward events to a browser.

**A viewed tool's result is sent to the client as a view** (ADR-0166). For each tool named in
`AgentDefinition.views` (`{tool name: HtmlView | PrefabView}`, the registry `build_operations_mcp(views=)` takes
too), a successful call emits a `view` event in the namespace of the worker that called it. It carries `tool`,
`call_id`, `input`, `kind` (`html` or `prefab`), `output` and `text`. For an `HtmlView` the output is the tool's
result, which becomes the view's `structuredContent`; for a `PrefabView` it is the drawn Prefab JSON. The model is
told the tool's text as before. A result held by reference reaches the view whole. A failed call, or a repeat served
from the record, shows no view. A view that fails to draw is logged and the answer stands.

**The product's chat is the host.** Its back end serves two routes over `AgentDoor`:
- **`view_resource(tool)`** returns the view's page as an MCP host reads it: `uri`, `mimeType`, `text` and
  `_meta.ui` (the CSP, permissions and border to build the sandboxed frame with).
- **`call_from_view(context, tool, arguments)`** runs a tool the view calls (`tools/call`) under the caller's scope.
  It is metered and charged with `paywall` at `tool_pricing`, and returns `content`, `structuredContent` and
  `isError` for the view.

A tool whose view is `visibility=["model"]` is refused to views, and so is a tool the surface does not offer the
scope. The front end renders the page in a sandboxed iframe with the MCP Apps host bridge, and passes the `view`
event's input and output to it.

**MCP servers are a tool surface.** `await McpToolSurface.connect({name: connection}, headers_for=...)` reads each
server's tools and views once. It is then a `ToolSurface`: a worker is given `surface.build(context, resources,
only=["<server>.<tool>"])`, and `CombinedSurface(own_surface, mcp_surface)` serves both as the definition's
`surface`.
- **Credentials.** Every call sends `headers_for(context)`, the caller's own credentials. A context with none
  (`None`) gets no tools, and is never given a shared credential.
- **Views.** A served tool's view (its `ui://` page, CSP and permissions) is in `surface.views`, for
  `AgentDefinition(views={**own, **surface.views})`.
- **View-only tools.** A tool only a view may call (`visibility: ["app"]`) is never offered to the model.
  `call_from_view` still reaches it.
- **Consume what you name.** Every exposed operation must be held by a worker, so take only the tools your workers
  use: `connect(..., only=["<server>.<tool>"])`. A name no server offers is refused.
- **Held by its exposed name.** A served tool keeps its server's bare name, which one of your own tools may share. The
  build check counts `mill.list_mills` as held only by a worker given that tool, and refuses a worker holding two
  tools of one name, since the model calls a tool by its bare name.

Builders:

<!-- generated:builders -->
| name | what it does |
|---|---|
| `build_chat_agent` | The chat-manager for one run, holding the manifest bound to that run's scope. |
| `build_orchestrator` | The planning tier, compiled as an agent in its own right. |
| `worker_spec` | A `SubAgent` spec, deliberately the opposite choice from the orchestrator's `CompiledSubAgent`. |
<!-- /generated -->

**Import from `rag_wright.harness`, never from a submodule.** Everything a product's agent, evals and guards need is in
its `__all__` ([API reference](api/harness.md)); a submodule may change without notice.

### One door, with or without a chat-manager, and over MCP

A surface (a route, a job, an MCP server) can drive the agent through `AgentDoor` instead of the builders and run
calls. Which tier opens a run is the `entry` setting, so a product with no conversation to hold opens at the
orchestrator by configuration and changes nothing else:

```python
from rag_wright.harness import AgentDoor, build_agent_mcp

door = AgentDoor(definition=DEFINITION, resources_for=lambda context: resources_for(context), settings=settings,
                 entry=settings.agent_entry,          # "chat_manager", "orchestrator" or "worker" (`ENTRIES`)
                 checkpointer=checkpointer, store=store)
run = await door.ask(context, "Which tickets are open?")          # `answer(context, run_id, answer)`, `read(context, run_id)`

server = build_agent_mcp(door, scope_for=lambda token: context_from(token), auth=auth_provider)
server.run(transport="http")
```

`AgentDoor` builds the agent per call and keeps a paused run's records (decisions, spend, calls) until it stops
waiting, in its process; pass a durable `checkpointer` when served. The MCP server has three tools, `ask`, `answer`
and `status`, and each returns `{run_id, outcome, answer, waiting_on, finished}`. A pause is returned as
`waiting_on_a_person` with `waiting_on.question` (the chat-manager's question, or the workers' needs batched by the
orchestrator), and the caller sends `answer` with the same `run_id`. A client that declares MCP elicitation is asked
inside the same call instead, and the call returns when the run stops waiting; if it declines, the pause is returned
(`ask_inline=False` always returns it).

A worker entry (`entry="worker"`) answers with its report, so a run that ends on the report is `complete`, `blocked`
included: the report's `status` and `need` say what it needs. The report is your own type, so the door names it to
its checkpointer, yours or its own, which then reads it back under LangGraph's strict checkpoint mode
(`LANGGRAPH_STRICT_MSGPACK`); the door's own in-process saver is strict already.

**A long run outlasts the call, for every kind of client.** A call that waits is sent MCP progress, one note per run
event. The tools are optional MCP tasks, so a client that speaks the tasks protocol calls `ask` as a task and the run
goes on in the server's task worker. Any other client passes `wait: false`, gets `outcome: "running"` at once and
follows the run with `status`; the envelope's `error` says how a failed attempt ended. On the door these are
`start`, `resume` and `live`, and `ask`/`answer` take `on_event=` to be told each event.

Serving from several processes needs the runs shared: a durable `checkpointer`, the task queue on Valkey
(`FASTMCP_DOCKET_URL=redis://<valkey>:6379/0`) and `AgentDoor(runs=ValkeyRuns(url))`, whose running mark expires when
the process that held it dies. Valkey is the BSD-licensed fork of Redis; the URL scheme stays `redis://`.

**Operations as typed tools, beside the agent.** A caller that wants one operation rather than the agent gets it from
`build_operations_mcp`, mounted on the same server:

```python
from rag_wright.harness import build_operations_mcp

server.mount(build_operations_mcp(SURFACE, only={"desk.list_open_tickets"}, scope_for=context_from,
                                  resources_for=resources_for, auth=auth_provider), namespace="desk")
```

Each request builds the agent's own tools for the caller's scope (`SURFACE.build(context, resources, only=only)`), so
a served tool is typed from its signature, answers as the agent's does, and has no scope parameter. `only` is
required: which operations other agents may call is the product's decision.

**OAuth, so Claude and ChatGPT can connect.** Both servers take `auth=mcp_auth(McpAuth(...))`:

```python
from rag_wright.harness import McpAuth, mcp_auth

auth = mcp_auth(McpAuth(mode="oidc_proxy", resource_url="https://mcp.example.com/mcp",
                        discovery_url="https://accounts.google.com/.well-known/openid-configuration",
                        client_id="<your client id>", storage_url="redis://valkey:6379/0"))
server = build_agent_mcp(door, scope_for=lambda token: context_from(token.claims), auth=auth)
server.run(transport="http", path="/mcp")
```

- `oidc_proxy`: your server is the authorization server toward the MCP client and signs people in through your OIDC
  provider (Google, Entra, Okta, Keycloak). It accepts Client ID Metadata Documents (Claude and ChatGPT prefer them)
  and Dynamic Client Registration, requires PKCE, shows a consent page, rotates refresh tokens, and returns `iss` on
  every authorization response (RFC 9207). Register `<base>/auth/callback` at your provider. Secrets come from
  `MCP_OAUTH_CLIENT_SECRET` and `MCP_OAUTH_SIGNING_KEY` (names configurable).
- `resource_server`: an authorization server that already speaks the MCP flow (Keycloak, Auth0, WorkOS) issues the
  tokens; give its `issuer` and `jwks_uri`, and make it put `resource_url` in the token's audience.

`resource_url` is the exact public URL of the MCP endpoint and every token's audience; serve the endpoint at its
path. The redirect URIs of Claude, ChatGPT and loopback clients (Claude Code) are allowed by default
(`DEFAULT_CLIENT_REDIRECTS`). `scope_for` receives the verified token: map its claims (`sub`, an organisation claim)
to your scope. `scope_for` turns the request's access token
(`None` without `auth`) into the run's scope on every call; no tool takes a scope (ADR-0159).

**Views, on hosts that support MCP Apps** (ADR-0164). `build_agent_mcp(..., view=True)` shows `ask`, `answer` and
`status` in the engine's run view: where a run is, its question answered in place, and its answer with its links; a
run started with `wait: false` is followed by the view itself. `build_operations_mcp(..., views={tool: view})` gives
an operation a `PrefabView` (Prefab components, the `rag-wright[apps]` extra) or an `HtmlView` (your own page), and a
call from a view runs the same scope, metering and paywall as any call. The `building-an-mcp-app` skill covers both;
`examples/mcp_app.py` serves the quickstart's workspace with one of each.

---

## 6. Where the substrate goes quiet: build workers with `definition=`

`worker_spec` takes a worker's policy as optional parameters, each defaulting to something inert, because a substrate
that knows no product will not invent a retry set or a decision registry. A worker built without them is quietly less
capable with nothing going red: no retries, a signpost naming no tool, nothing repeat-suppressed, no decision
recording. **So pass the definition**: `worker_spec` takes each parameter left at its default from it, and an explicit
value still wins.

<!-- generated:worker_spec -->
| parameter | inert default | with `definition=`, taken from |
|---|---|---|
| `ledger` | `None` | not from the definition: the run's, passed down by the builder |
| `retry_on` | `()` | `definition.retry_on` |
| `message_for` | `None` | `definition.message_for` |
| `signposts` | `None` | `definition.prompts` |
| `repeatable` | `frozenset()` | `definition.repeatable` |
| `question_argument` | `None` | `definition.question_argument` |
| `framings` | `()` | `definition.framings` |
| `carry_forward` | `None` | `definition.carry_forward` |
| `read_framing` | `None` | `definition.read_framing` |
| `model_id` | `None` | not from the definition: this worker's own model; without it, `definition.model_id_for` |
| `model_calls` | `None` | not from the definition: this worker's own cap on one dispatch; without it, the harness's `MODEL_CALLS_PER_INVOCATION` / `TOOL_CALLS_PER_INVOCATION` |
| `tool_calls` | `None` | not from the definition: this worker's own cap on one dispatch; without it, the harness's `MODEL_CALLS_PER_INVOCATION` / `TOOL_CALLS_PER_INVOCATION` |
| `same_question` | `None` | `definition.same_question` |
| `code` | `None` | not from the definition: the run's, passed down by the builder |
| `pattern` | `None` | not from the definition: the run's, passed down by the builder |
| `temperature` | `None` | not from the definition: the run's, passed down by the builder |
<!-- /generated -->

With `definition=`, the worker's prompt also gains `definition.prompts.worker_filesystem_note`, unless it already
carries it.

**A worker can reason with a model of its own**: `worker_spec(..., model_id="deepseek/deepseek-v4-flash")` names an
engine model id (a registered profile's key) for that worker alone, built through the profile seam
(`agent_chat_model`). Its calls are metered under its own id, a graded verdict names the model its tier ran on, and
the grader stays the product's model, so both arms of an A/B are judged by one judge.

**The report is all the orchestrator sees of a worker**: the worker's structured report, serialized, not its messages
or tool results. Design your `WorkerReport` subclass to carry what the plan needs, keyed the way the plan asks; a flat
list the plan cannot map back to its sub-questions makes the orchestrator re-dispatch.

```python
from rag_wright.harness import worker_spec

def my_worker(context, resources, ledger=None):
    return worker_spec("my_worker", "What it does, for the orchestrator.", MY_WORKER_PROMPT,
                       MY_SURFACE.build(context, resources), MyWorkerReport,
                       ledger=ledger, definition=MY_DEFINITION)
```

**If you set the values yourself, guard the consequence, not the call.** Build a real spec for each worker and check
the middleware it produced (a non-empty retry set, your repeatable set, question map, framings, signposts), then prove
the guard by removing the policy from one worker and watching it fail. The engine's version is
`test_A_WORKER_TAKES_ITS_POLICY_FROM_THE_DEFINITION_IT_IS_GIVEN` in `tests/harness/test_greenfield_conformance.py`.

**A minimal composition.** `resources` is whatever your tools need at run time, passed to your factories untouched;
`settings` is your own settings object, read only by your `model_id_for`. A whole small product, run by the engine's
tests, is `examples/harness_quickstart.py`:

```python
from rag_wright.harness import AgentDefinition, AgentPrompts, build_chat_agent, start_run

definition = AgentDefinition(
    surface=MyToolSurface(),             # build(context, resources, only=None) + exposed_names
    workers=(my_worker,),                # factories: (context, resources, ledger=None) -> worker_spec(...); between
                                         # them they hold every operation the surface exposes
    context_schema=MyContext,            # satisfies RunScope: scope + shared_scope
    retry_on=(MyUpstreamOffline,),       # named, never Exception
    message_for=my_message_for,          # (error) -> str | None; None lets it surface
    model_id_for=lambda settings: settings.my_agent_model,
    prompts=AgentPrompts(...),           # every field, every word yours
    repeatable=frozenset({"my.read_one"}),
    question_argument={"my.ask": "question"},
    framings=("my.frame_the_request",),
    carry_forward=None,                  # a real answer: amend nothing
    rules=(my_rule,),
    decision_points=(my_point,),
    read_framing=my_read_framing,
)

agent = build_chat_agent(context, resources, settings, definition=definition,
                         checkpointer=my_checkpointer, store=my_store)
result = await start_run(agent, context, message=question, settings=settings,
                         skills=definition.prompts.skills)
```

No worker-to-operation map appears: the substrate derives it, and refuses an operation no worker holds. `start_run` takes
`skills` explicitly because seeding them is the product's decision. A `model=` passed to `build_chat_agent` or
`build_orchestrator` becomes every tier's, with the same roster a configured model gets.

---

## 7. Configuration is the engine's

The tier reads the process environment, not your settings object:

| variable | effect |
|---|---|
| `RAG_TRACE_LEVEL` | `off` / `generations` / `verbose`. `verbose` sends prompts, which are customer content |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_HOST` | a level alone traces nothing; the keys are needed too |
| `RAG_TRAJECTORY_DIR` | a folder to keep each run's trajectory in (below); unset, and with no store registered, none is written. The files hold the full text of the run |
| `RAG_QUESTION_ENCODER` | `off` stops the harness embedding tool questions to recognise a repeated ask; without a `question_argument` it loads no model anyway |
| `OPENROUTER_API_KEY`, or the profile's `api_key_env` | the model credentials, read where the engine builds the model |

Set them before anything builds an agent, in the application and in any script, eval or test that builds a real
model; otherwise the model client fails with *"Missing credentials"* and nothing names the cause.

### A run's lasting record

Langfuse shows a run as it happens. For work that reads many runs later (finding faults, improving a prompt, making an
eval from a failed run), name a folder in `RAG_TRAJECTORY_DIR` and every run leaves its trajectory there, in
[ATIF v2.0](https://atif.harborframework.com/spec/v2.0.md) (ADR-0169):

- **One file for each run**, at `<folder>/<scope>/@runs/<run id>/events.atif-e.jsonl`, written as the run goes and
  readable by its owner only. An answer or a later turn adds to it, and nothing is written twice. With several servers, use
  PostgreSQL (below) or put the folder on a disk they share: one that cannot see the file starts another.
- **One trajectory for each agent**: what it was told and offered, every message, reply and tool call, with errors,
  times, tokens and cost. A call the harness refused is there too. A result the model saw shortened or as a reference is
  kept as it was shown, with the whole beside it.
- **Linked**: a worker, a cascade's member or an agent used as a tool names the call that started it
  (`parent_action_id`), and a member says how its attempt ended and why it was not accepted. A model call that failed
  and was made again is a branch (`parent_reason: "retry"`), and a summary of a long conversation says what it replaced.
- **What a person was asked, and their answer**, is an action of the type `user_interaction` on the run's own trajectory.
- **Read it with the `atif` package**, which the engine installs: `atif.validate(path)`, and
  `atif.consolidate(atif.load(path))` for whole trajectories.
- **Images, and texts over 64 KiB, are kept beside the record**, under `blobs/`, and named in it by their SHA-256; a long
  text's beginning stays in its place. A linked image is not fetched: its address is kept, without its query.
- **Secrets are taken out before anything is stored**, and `[REDACTED]` stands in their place: the values of this
  process's own settings (an environment variable named as a key, a token, a secret or a password), the common kinds of
  key, and the values of fields named as one. A secret in plain words is not found, nor one inside an image, so the
  record is still the tenant's own data and is kept where that may be kept.
- **Whose it is.** Each segment names the tenant (the first part of the run's `scope`) and the scope, and says whether it
  may be used for anyone else: `cross_tenant_use`, `False` unless the run's context has a `cross_tenant_use` that is
  `True`. Check every segment of a run before using it beyond its tenant.

**Say how a run turned out**, when that is known: a test's result at once, a customer's complaint days later, from any
server. A run nobody has judged is unknown, not passed; a later verdict stands over an earlier one, and both are kept.

```python
from rag_wright.harness import RunVerdict, record_verdict, verdicts_on

record_verdict(("acme", "ss26"), "run-1", RunVerdict(passed=False, by="a reviewer", why="The cloth is 140 gsm, not 120."))
last = verdicts_on(("acme", "ss26"), "run-1")[-1]
```

In a chat, say which answer it is of: `RunVerdict(..., turn=2)`. Without it, a verdict is of the last turn when it is given.

It raises when the run has no record or the verdict could not be written, and it may block, so call it with
`asyncio.to_thread` from async code. How each tier behaved, when the run is graded against your rules (section 8), is
recorded by itself, as a `grade` on that tier's trajectory. That says nothing of whether the answer was right.

**Collect the answers that were judged wrong**, to find a fault or to make an eval of them:

```python
from rag_wright.harness import judged_turns

for wrong in judged_turns(("acme",)):  # with passed=True, the ones judged right
    print(wrong.request, wrong.earlier, wrong.answer, wrong.verdict.why, wrong.repeats)
```

Each is one turn: what was asked, the turns before it, what the agent asked a person, and its answer as it was when it was
judged. The same request failing again is one item. It takes a scope, so it never mixes tenants; `cross_tenant_use` says
whether an item may serve anyone else. What the right answer would have been is for a person or a check to say.

**Make eval cases of them.** Write them to a new spreadsheet or `.jsonl` file, for a reviewer to complete:

```python
from rag_wright.harness import judged_turns, load_cases, write_cases

wrong, right = judged_turns(("acme",)), judged_turns(("acme",), passed=True)
write_cases([*wrong, *right], "cases.xlsx")  # the right ones show later that a fix broke nothing
# ... the reviewer fills in Expected, or Check, on each row ...
gold = load_cases("cases.xlsx", name="wrong answers", version="1", checks=["names_the_weight"])
```

On each row the reviewer gives the `Expected` result, or in `Check` the name of one of your own checks, or both, and
deletes the rows that make no useful case. A row with neither is refused: the engine never takes an agent's answer for the
right one, even when it was judged right. The reviewer may edit the request too, and the case keeps its id. The same
request failing later has that id as well (`JudgedTurn.id`), so you can leave out what has been reviewed. A file is never
written over. A spreadsheet's cell holds 32,767 characters; a longer text is refused, and a `.jsonl` file holds it.

`gold` is a `GoldSet` for the [eval toolkit](evals.md), kept off any hosted backend (`local_only`). Each case names its
runs in `metadata` (`scope`, `runs`): when you delete a tenant's runs, delete its cases too. Cases of several tenants are
refused in one file unless every one has `cross_tenant_use`.

**Run your agent on the cases**, through its own door:

```python
from rag_wright.api import arun_eval
from rag_wright.harness import agent_task

task = agent_task(door, context_for=lambda case: test_context, may_run={"search_cloths", "read_sheet"}, cap_usd=0.25)
report = await arun_eval(gold, task, [my_scorer], repeats=3, concurrency=4)
```

- **No tool runs until you name it** in `may_run`: only you know which ones change data. The model still sees every tool; a
  case that calls one you did not name ends as an error, `ToolRefused`. The ones you name run for real, so let
  `context_for` give the scope of your test data. Naming a tool that is an agent allows all of that agent's tools, and a
  sandbox's own network and writable mounts are not covered.
- **`cap_usd` is for the whole eval**, beside your own spend caps. A call holds the most it could cost before it is sent, so
  a small cap with many cases side by side is reached early: lower `concurrency` or `max_output_tokens`. The agent's model
  needs a `price` in its profile, because a call of unknown cost is refused; the default profile, which follows the newest
  version, has none, so name a version that does.
- **A run that gave no answer is an error, not a wrong answer**: `RunStopped` (by its budget, a cap or the eval's cap),
  `RunPaused` (it asked a person something) or `ToolRefused`. `EvalReport` keeps errors apart, and a scorer counts them
  wrong.
- When the agent asks what it asked in the judged run, it gets the person's answer from then. Its wording must be the same,
  apart from spaces and case; to answer more, pass `answers=`, a function of the case and the question.
- Each case starts with its earlier turns, as the words that were said, without the tool calls behind them, and with an
  empty memory. Nothing is charged; usage still goes to your sink, under the agent's name with `/eval`.
- The runs are recorded like any other, with ids that start with `eval-`.

Then [compare the eval before and after a fix](evals.md#compare-before-and-after-a-change): which cases it fixed, which it
broke, and which cannot be told. `checked_by` judges each case by the check its reviewer named.

**In PostgreSQL**, for several servers, search and totals (the `rag-wright[postgres]` extra). Two roles: the one that
creates the tables, once, when you deploy, and the one the product connects as, which the database holds to one tenant at
a time:

```python
from datetime import UTC, datetime, timedelta

from rag_wright.harness import PostgresTrajectories, export_trajectory, register_trajectory_store

PostgresTrajectories("postgresql://owner@db/product").setup(role="product_app")  # when deploying

store = PostgresTrajectories("postgresql://product_app@db/product")
register_trajectory_store(store)  # at start-up

week = datetime.now(UTC) - timedelta(days=7)
for run in store.runs(("acme",), status="failed", since=week, text="washed linen"):
    print(run.run_id, run.error, run.models, run.cost_usd)
    export_trajectory(store, run.scope, run.run_id, f"exports/{run.run_id}")  # an ATIF file, for any tool that reads it

wrong = store.runs(("acme",), passed=False)  # by their last verdict: each is a case for an eval
```

- **The agent does not wait for it.** Records are written in the background, a quarter of a second at a time, and only the
  end of a run (or of its part before a question) waits for them. With the database away, recording ends and the run goes
  on. A process that crashes loses what it had not written yet.
- **A reporting tool reads the table `runs`** in the schema `rag_wright_trajectories`: a row a run, with its tenant, status,
  models, calls, errors, tokens, cost and last verdict (`passed`, empty when unknown). The database shows it no row until it names a tenant, with
  `SELECT set_config('ragwright.tenant', 'acme', false)`. For totals over every tenant, give your own operators' tool a
  role with `BYPASSRLS`.
- **Images and long texts** are in the database too, or in another store with `blobs=`, such as `FileTrajectories` or your
  own over object storage.

**In another store**, implement `TrajectoryStore` (`read`, `append`, `keep`, `kept`, `flush`, `judged`, `delete`), run
`check_trajectory_store(your_store)` in your tests, and register it once at start-up:

```python
from rag_wright.harness import FileTrajectories, register_trajectory_store

store = FileTrajectories("/var/lib/product/runs")  # or your own
register_trajectory_store(store, secret_patterns=(r"ACCT-\d{8}",))  # your own kinds of secret, for traces too
store.delete(("acme",))  # every run of a tenant that asks for it
```

---

## 8. Verifying your own composition

In this order:

1. **A second product, about 200 lines, hermetic**: a fake product in an unrelated domain that implements the seams
   and builds a real agent, written before your seams are final. It is the only measure of reusability. The engine's
   is `tests/harness/fabric.py` (scope three parts deep); the harness's behaviour tests run against it.
2. **Guards on the consequence** of each permissive default (section 6), each proved by planting.
3. **Your own rules and decision points**, graded against the registries you declared.

**Grading a run against your rules.** Declare each rule on `AgentDefinition.rules` as a `Rule` (`id`, `applies_to`,
the `instruction` the model reads, the `criterion` the grader checks, and a `detect` function when it can be
counted), and pass `grading=Grading(on_evaluation=...)` to `build_chat_agent`. Every tier with a rule (chat-manager,
orchestrator, each worker) is recorded and graded when it finishes, and each verdict reaches `on_evaluation` with its
`tier`. Without `grading`, nothing is built.

- A rule with a `detect` is settled in code.
- A judgement rule is asked of the decision model, one yes/no per `;`-separated part of its `criterion`, with each
  sentence of the answer checked in the same call so a fail names its sentence. It reads the tier's run as named
  fields: what was asked, each tool's description, every call in order with arguments, result and failure, the
  latest six turns cut to 500 characters each, and the answer's first 20 sentences. A rule breaks when one part is surely broken and holds only when every part surely held. Write short,
  literal parts; "rather than" and "not about" clauses are where it is least sure.
- `Grading(rules_per_call=N)` sets how many judgement rules one decision-model call carries, the calls made
  together; the default, None, asks all of a tier's rules in one. Fewer per call settles more: TexWright measured one
  rule per call settling 9 of 9 where every rule in one call settled 8 of 69 tiers. Find your N with `regrade`.
- The LLM grader judges only the rules the decision model left unsettled: a part's answer below
  `Grading(threshold=...)` (0.8), or the decision model unavailable. Each criterion's `graded_by` says which settled
  it, `code`, `decision_model` or `llm`, and the verdict's `graded_by` is the costliest. `Grading(model=...)` sets the LLM grader's
  model, else your `model_id_for`. `grading_middleware`, for an eval grading its own arms, keeps the LLM grader on
  every rule.
- **Grading again without the run.** `Grading(on_recording=...)` is handed, per graded tier, what its grade is taken
  from, as JSON you can store: `{"tier", "label", "model", "recording", "messages"}`. `await regrade(saved,
  rules=..., threshold=..., decision_model=..., rules_per_call=...)` grades it again on the same path and returns the same
  verdict, so reworded criteria, another threshold or another decision model cost a grading, not an agent turn. A grading that fails comes back as a `GRADER_ERROR` verdict, as it does live, so a sweep goes on.

`applies_to` names `chat-manager`, `orchestrator`, `worker`, or `coded` (an arm an eval drives itself). Grading
observes and never changes the run: a grader that fails reports `GRADER_ERROR`. Grade evals and sampled runs, not
every served one.

**A rule's instruction is yours to deliver.** Put it in the prompt of the tier it applies to (`carried_by` records
where) and test it: `instructions_for(tier, rules)` lists what each tier must be told, and
`broken(recording, tier=, rules=)` runs the detectors over a recording offline.

**Detectors the harness ships**, each a `Rule.detect` for your own rule: `guessed_identifiers({tool: argument})` (an id
nobody supplied) and `reached_elsewhere_after_a_refusal(asking=(...))` (after a tool refused, the run called other
tools instead of answering from the refusal or asking the person; calling the refused tool again is allowed, and
`asking` names your tools that put a question to the person). A refusal is a tool result your `message_for` turned
into a message for the model: the recording keeps it with `status: "error"`.

**Grading is not answer scoring.** A rule is a property of how a run behaved; whether an answer was the right kind
(answered, refused, declined) is an eval with `arun_eval` and `score_classification` ([evals](evals.md)).

**Recording a run.** `RecordTheContext(sink, label)` writes what a tier was given and did, turn by turn (system
prompt, messages, tool calls with arguments, briefs, tokens), and the detectors and grader read it. An eval building
its own agent attaches it with `grading_middleware(tier, sink, settings, rules=...)`. `every_call`, `spend`, `compare`
and `transcript` read a recording back; `compare(alone, orchestrated)` shows whether a worker costs the same under a
parent as alone.

**Causing a failure on demand.** `InjectFaults(*faults, seed=)` causes one deterministically:
`Fault(nth_model_call=2, delay_s=...)` slows a model call, `Fault(tool="my_tool", raises=MyError)` fails a tool, and
`empty=` / `truncate_to=` spoil a response; `probability=` draws from the seeded generator, and `fired` lists where it
landed. Put it after `error_middleware(...)` in an eval's own agent (or `build_orchestrator(..., extra_middleware=)`),
never in a served agent.

**Measuring one tier.** `what_will_run(definition, context)` reports what a run would build (real or stubbed
orchestrator, which workers). Inside `with only_the_chat_manager(definition):` the chat-manager delegates to
`stub_orchestrator`, which keeps your orchestrator's name and description, answers each brief as finished work and
records into the ledger.

**The trap:** a conformance test that hands the substrate your own context type proves nothing about a product whose
scope has a different depth. When a seam changes, change the fake product first.

---

## 9. Routing with the decision model

The harness routes three decisions with a decision model (Jev, through the engine's `jev_decision` capability); the
tier's own model decides only below a threshold or when the decision model is unavailable (ADR-0146). On the engine's
routing gold sets the routed tiers match or beat the model-only ones, at about $0.00002 and under a second a call.

| decision | where | the decision model asks | taken at | otherwise |
|---|---|---|---|---|
| **D1** | the chat-manager's opening call of a turn, and its first call after the person answers a question | one choice: `delegate`, `ask_the_user` or `reply` | `routing.d1` (0.7) | the tier's model routes |
| **B1** | a routed `delegate` with earlier turns | can the message be understood without them? | `routing.b1` (0.6) | the tier's model writes the brief |
| **D2** | the orchestrator's opening call, beneath a chat-manager | one yes/no per worker | `routing.d2` (0.5) | the orchestrator plans |

**What a route does.** `ask_the_user`, or a `delegate` whose brief must be written, is offered to the model alone.
`reply` leaves the turn to the model with every tool, so a data question routed there can still be delegated; it is
not a tool-less `answer`, which had the model answer from its own knowledge (ADR-0160). **A run's first message is
handed down verbatim whoever writes the brief**: told not to, the chat-manager still added details nobody asked for,
and the orchestrator chased them (six dispatches for a two-item list). A later delegated message
that stands on its own (B1 yes) is handed over in the person's own words, `<viewing>` block
included. In the orchestrator, no worker means its opening call runs normally, one worker is dispatched in code with
the brief, and several are planned by the orchestrator.

**An orchestrator that opens the run is not routed** (`AgentDoor(entry="orchestrator")`). D2 asks which workers a request
needs, never whether the request is clear, and beneath a chat-manager D1 has already considered asking. With no tier
above it, a routed orchestrator never got to ask: measured 2026-12-25 on the plate desk, it asked back on 0 of 22 open
questions the decision model dispatched and on 23 of 24 its own model saw. Its model now takes the first step, with
every tool: 33 of 36 open questions asked back, and no clear one of 24. A clear question costs one more model call.

**A person's answer is routed too.** On a resume the answer arrives as the result of `ask_the_user`, and D1 is asked
of the original request, the question and the answer together; the ledger records it as a second D1 row with
`resumed`. The chat-manager may dispatch once per thing the person asked, so a resumed turn can still delegate. A
worker's question asked through the orchestrator is answered by re-running the same `task` call, which counts as the
same dispatch.

**Nothing to turn on.** The harness registers and calls `jev_decision` itself. It needs the decision model's
credentials (`OPENROUTER_API_KEY` by default; a self-hosted deployment registers its profile with
`register_decision_profile` from `rag_wright.api`). Without them every tier routes with its own model, with one logged
warning. A profile names a `fallback` (the default `jev-1.14` falls back to `pplx-decider-v1.2`), asked once when it
fails; the run then asks whichever answered. The ledger records which answered (`decision_model`) and when none could
(`decision_model_unavailable`). **To turn routing off**, for example where messages must not reach the decision
model's provider, declare `AgentDefinition(..., routing=None)`.

**Your declarations are the criteria.** The decision model reads the `orchestrator_description` and each worker's
description (which `worker_spec` ends with the name and first line of each of its tools). Say in
`orchestrator_description` everything the agent can do, reads included, so a request that needs data is never mistaken
for one to ask about.

**Thresholds are yours to change**, after measuring on your own gold sets with `arun_eval`:

```python
from rag_wright.harness import AgentDefinition, RoutingThresholds

definition = AgentDefinition(..., routing=RoutingThresholds(d1=0.8))
```

**What is recorded.** D1 carries the decision model's probability as `confidence`, the `route`, and for a delegation
`brief_by` (`verbatim` or `model`) and B1's `self_contained`. Each worker's D2 row carries the decision model's yes,
as `confidence` when it dispatched the worker and as `decision_model_yes` when the orchestrator did; a brief sent to
no worker is a D2 row `none`.

**A routed tool is forced only when the model is known to honour it**: `ModelProfile.forced_tool_choice`, read with
`profile_for`, measured per model. A product on another model measures it and registers its profile with
`forced_tool_choice=True`.

**Limits and data.** A brief needing several workers is still planned by the orchestrator's model. The person's
message and the brief are sent to the decision model's provider.

---

## 10. What a run spends: the budget and the tally

**Two bounds.** The per-invocation caps (25 model calls, 40 tool calls) bound one invocation of one tier: the
chat-manager's start or resume, and each dispatch of the orchestrator or a worker. `AgentDefinition.budget`, a
`RunBudget`, bounds each question across every tier (60 model calls and 100 tool calls by default), counted from the
person's latest message; an answer to a clarification continues the question it answers. A model call is counted when it
starts and given back if it fails, so workers running together cannot pass the bound together.

**Each tier keeps a reserve for the tiers above it**, so a cost control never becomes a failure: a worker stops at the
budget less two reserves, the orchestrator less one, the chat-manager at the whole budget. A tier past its share of
tool calls is called with no tools and answers from what it has; one past its share of model calls ends with a message
saying the budget ran out, carrying the tool results that came back (a need the person answered is passed on as their
answer). The tier above answers from those.

**Dispatches are bounded.** The chat-manager may dispatch the orchestrator once per thing the person asks (each message
and each answer to a question). The orchestrator may dispatch workers `RunBudget.dispatches` times (6 by default); once
spent, its next turn has no tools and is told to report. A worker's question still reaches the person, and their
answer re-opens the allowance. A dispatch past the bound never runs.

**A reply that does nothing is asked for once, then the tier ends with what came back.** That covers a call to a tool
the model was not offered, the same call with the same result twice running, a reply with no text and no call, a tool
call written as text, and a call whose arguments did not parse. Such a call is dropped and never runs; the reply is
asked for once more, told that everything that came back stands, and a second ends the tier as a budget stop does. A
chat-manager that ends on any stop reads back through `outcome_of` as `PARTIAL` or `NOTHING_CAME_BACK`, never
`COMPLETE`. A tier stopped by its per-invocation cap ends the same way, at whichever tier the run opens.

**One worker's own caps** are `worker_spec(..., model_calls=, tool_calls=)`, for a worker that needs fewer calls than
the harness's caps allow.

**What each tier spent.** `run.state` holds the chat-manager's conversation only; the tally is `WhatTheRunSpent`,
keyed by run like the decision ledger. `spent.of(thread)` is the run's `RunSpend`, and `.of(tier)` that tier's
`TierSpend` (`invocations`, `model_calls`, `tool_calls`, `input_tokens`, `output_tokens`, `stopped_by_budget`,
`dispatched`, `refused`):

```python
from rag_wright.harness import RunBudget, WhatTheRunSpent, build_chat_agent, start_run, thread_for

spent = WhatTheRunSpent()
agent = build_chat_agent(context, resources, settings, definition=definition, spent=spent)
run = await start_run(agent, context, message="Which earlier development is closest to SDF 3146?")
worker = spent.of(thread_for(context, run.run_id)).of("precedent_worker")
assert worker.model_calls <= 6
```

A turn the router settled in code, or a repeat served from the run's record, costs nothing and is not counted.

**Resuming on a rebuilt agent.** A product that rebuilds its agent to resume (as it must with a durable checkpointer)
passes the same `WhatTheRunSpent` and the same `WhatTheRunCalled` (every tier's call record) to both halves, or the
resumed half re-makes calls the paused half made:

```python
from rag_wright.harness import WhatTheRunCalled, WhatTheRunSpent, build_chat_agent, resume_run, start_run

seen, spent = WhatTheRunCalled(), WhatTheRunSpent()
paused = await start_run(build_chat_agent(context, resources, settings, definition=definition,
                                          checkpointer=saver, spent=spent, seen=seen),
                         context, message="Which earlier development is closest to SDF 3146?")
resumed = await resume_run(build_chat_agent(context, resources, settings, definition=definition,
                                            checkpointer=saver, spent=spent, seen=seen),
                           context, answer="SS26", run_id=paused.run_id)
```

Like the ledger and the tally, it lives in the process that holds it: a resume in another process starts with none.

### Spend caps: money over a day, a week or a month

`RunBudget` bounds one question in calls. A spend cap bounds what model calls cost over time, for the whole deployment or
for each tenant, on one model or all of them:

```python
from rag_wright.api import SpendCap, SpendLimits, SqliteSpend

limits = SpendLimits(store=SqliteSpend("spend.db"), caps=(
    SpendCap(60, "month"),                                    # everything the deployment spends
    SpendCap(10, "month", model="qwen3.8-27b-or"),            # one expensive model
    SpendCap(2, "day", of="tenant")))                         # the same amount for each tenant
```

Give it to the door: `AgentDoor(..., spend=limits)`. It covers every model call of a run: its tiers, its tools' own calls
made through the engine, a program's sub-calls, and the decision model. For work outside a run, use
`with spend_scope(limits, scope):`.

- **A call holds its highest possible cost before it is sent**, then settles at what the provider charged, so calls made
  together cannot pass a cap between them. Near a cap a call may be refused while some money is left.
- **Each model needs a `price` in its profile.** Without one its cost has no bound, and under a cap the call raises
  `ValueError`. Make the price a ceiling: where a model is sold at many prices, limit the profile's routing to the same one.
- **A call with no output limit is given `max_output_tokens`** (32,000). A lower limit holds less and cuts longer replies.
- **When a cap is reached the tier ends**, naming the cap, with what came back, as it does on the run's budget. A tool that
  reaches one tells the model. A `RoutePolicy` passes over a model with no money left, and a `Cascade` does not move up to
  one. A route with a function of your own runs what it chose, which then stops.
- **What is left is never in the answer**, as it would tell one tenant of the others. Read it with `limits.status(scope)`,
  off the event loop; refusals are logged with their figures (`spend_cap_reached`).
- **A call that never came back** keeps its hold for `lease_s` (15 minutes) and is then freed. If the provider billed it,
  the record does not show it, so set a limit on the provider's key as well.
- **`SqliteSpend` is for the processes of one machine.** For several, implement `SpendStore` in the database they share and
  run `check_spend_store` on it in your tests. Days are UTC, and weeks begin on Monday.

### What a served call spent: usage records

Every call served over MCP is metered (ADR-0162), whether or not anything is charged for it. Each call -- or, for an
agent, each segment of a run (its start, or a resume after a pause) -- makes a `UsageRecord`: its scope, caller,
capability, `run_id`, model calls, tokens, the providers' cost (`cost_usd`, with `calls_without_cost` kept apart),
sandbox seconds and wall time. It is returned in the result's `_meta` under `USAGE_META`, and sent to your
`UsageSink` when you give one:

```python
from rag_wright.api import UsageRecord
from rag_wright.harness import AgentDoor


class Ledger:
    async def record(self, record: UsageRecord) -> None:
        ...  # your own store: a table, a queue


door = AgentDoor(definition=definition, resources_for=resources_for, usage=Ledger(), name="plate_inspection_desk")
```

An agent run is metered where the door runs it, so a run started with `wait: false` or as an MCP task is counted as
fully as one the caller waits on. `build_capability_mcp(..., usage=)` and `build_operations_mcp(..., usage=)` meter
each tool call. A record made inside another (a nested agent) is marked `nested`; sum the records that are not
nested to count each call once. The caller is the access token's subject, or your run context's `caller` attribute
when it has one. A sink that fails is logged and never fails the call.

**Credits.** A capability may carry a price in credits (`pricing=Pricing(...)` on its manifest, optional). Credits
are kept in a `CreditLedger`, per paying account (the tenant): `grant` on a purchase, `hold` the most a call can cost
before it runs (refused with `InsufficientCredits` when the account cannot cover it), `settle` what it cost, or
`release`. Every write is idempotent on its key, and no hold is granted past what is available, however many calls
ask at once. `SqliteLedger(path)` is the engine's durable one (several processes may share its file) and
`InMemoryLedger` the one for tests. **A product usually keeps credits in its own tenant database**: it implements the
protocol there and runs `await check_ledger(make_ledger)` in its tests. Its `hold` must check and reserve in one
transaction that locks the account (`SELECT ... FOR UPDATE` on the account row, or one conditional `UPDATE` of a
stored balance), and a unique constraint on each write's key makes every write idempotent.

**Charging calls.** A `Paywall` charges priced calls from the caller's credits:

```python
from rag_wright.api import Paywall, SqliteLedger, build_capability_mcp

paywall = Paywall(ledger=SqliteLedger("credits.db"), credits_per_usd=10_000,
                  top_up_url="https://portal.example.com/credits")
server = build_capability_mcp("plate_inspection_desk", auth=auth, scope_for=scope_for, resources_for=resources_for,
                              paywall=paywall)
```

Pass `ledger_for=lambda scope: ...` instead of `ledger=` when each tenant's credits are in its own database. Before a
priced call runs it is held for the most it can cost; when it ends it is charged `per_call` plus its metered cost in
credits (rounded up, between `minimum` and `maximum`), and the rest is freed. A call the account cannot cover is
refused before anything runs, as a tool error naming what is available, what was needed and the top-up link (also as
`payment_required` in its data). An agent run is charged where the door runs it (`AgentDoor(paywall=, pricing=)` for
the harness's own server): the start pays `per_call` and its metered cost, each resume its metered cost, so nothing
is held while a person takes days to answer. A run started with `wait: false` (or `door.start`) is held for before it
goes to the background, so one that cannot be paid for is refused at once. Work nested in a charged call is not charged again, a failed call pays what it spent
but not its `per_call` price, and unpriced capabilities are free. Each server with a paywall has a `credits` tool.
A cost the providers did not report (a self-hosted model) is not charged in dollars: price such capabilities by
their tokens, `Pricing(metered=True, input_per_1k=..., output_per_1k=..., maximum=...)`, or with `per_call`.

**Buying credits.** Credits are bought on the product's portal with Stripe Checkout (the `payments` extra): one Stripe
Price per package, each with metadata `credits` (what it buys), and the paying account in the Checkout Session's
`client_reference_id`. `StripePurchases` grants them from Stripe's webhook, once per session however often Stripe
delivers it; a payment that settles later is granted when it succeeds:

```python
purchases = StripePurchases(api_key=os.environ["STRIPE_SECRET_KEY"],
                            webhook_secret=os.environ["STRIPE_WEBHOOK_SECRET"], ledger=paywall.ledger)
mcp.custom_route("/stripe/webhook", methods=["POST"])(stripe_webhook(purchases))
```

The endpoint answers 400 to a payload Stripe did not sign and 500 (logged, so Stripe retries) to a session with no
account or a Price with no `credits`. Pass `ledger_for=lambda account: ...` when each tenant's credits are in its own
database.

**The worked example** is `examples/paid_desk.py`: the plate inspection desk (section 14) priced at 5 credits a call
plus its metered cost, served over HTTP with a `SqliteLedger`, the paywall, the `credits` tool, Stripe's webhook and
a `/buy` link that opens Checkout for the account (standing in for the product's portal). Run in a Stripe sandbox, a
purchase with the test card grants the package's credits and each call is charged from them.

---

## 11. Large results, passed by reference

Without it, a large tool result is copied by models from tool to report to brief to arguments, filling every later
context and risking a changed value (ADR-0148). **So a large result stays where it was produced, and models pass a
reference to it.** A product tool's result longer than `AgentDefinition.hold_over` (4,000 JSON characters by default)
is held where the tool runs, on every tier, and the model sees `{"$ref": "@h3f9a2c41d0", "holds": ...}`. `holds` is
the result's own summary (`result`, `detail`, `answer` or `note`) or else its shape, so fill one: it is the model's
only view. A worker's report is held on the orchestrator with each large field shown as a reference and small fields
(`status`, `need`) as they are.

A reference names a result or part of it: `@h3f9a2c41d0.lots` a field, `.lots[2]` one item, `.lots[].lot_id` that
field of every item. Passed as a tool's argument it is replaced with the exact value before your tool runs. Written
into a worker's report it is the value, validated against your `WorkerReport` subclass. Left in the chat-manager's
answer it becomes the value as plain lines. `read_result`, offered on every tier, shows a model the part it names.
Each model shown a reference is told it counts as given, so a rule like "use only identifiers you were given" holds.

Repeat suppression compares what a tool receives, so two references to the same values are one question. The
recording keeps a call's arguments as written and, as `received`, as the tool got them; `guessed_identifiers` counts an
id passed by reference as supplied.

**With no store given**, a run on an in-memory checkpointer holds its results in memory for as long as that checkpointer
lives, so they are there after a person's answer and on the next turn. A server that runs for long gives both a durable
store and a durable checkpointer.

**Where it is held:** the LangGraph store, one item per result, under the run's thread. A durable run needs a durable
store beside its durable checkpointer, or the build refuses. Held results outlive the turn and are not removed with the
thread, so remove them where you remove a thread:

```python
from langgraph.store.memory import InMemoryStore

from rag_wright.harness import build_chat_agent, forget_held

store = InMemoryStore()  # a durable product passes its PostgresStore
agent = build_chat_agent(context, resources, settings, definition=definition, checkpointer=saver, store=store)
forget_held(store, thread_id)  # when the thread is removed; `aforget_held` on an async store
```

A tool whose result a worker must reason over whole goes in `AgentDefinition.shown_in_full` (a smaller projection at
the source is usually better). `hold_over=None` turns holding off.

## 12. When two calls written differently ask the same question

A repeat is recognised byte for byte unless you say which differences do not change the answer, per `repeatable` tool,
in `AgentDefinition.same_question`:

```python
from rag_wright.harness import AgentDefinition, SameQuestion


def every_match_on_the_page(result: dict) -> bool:  # your result's shape, your test
    return len(result["trials"]) >= result["matched"]


definition = AgentDefinition(
    ...,
    repeatable=frozenset({"bulk_case_dossiers", "filter_trials"}),
    same_question={
        "bulk_case_dossiers": SameQuestion(unordered=frozenset({"sdf_numbers"})),
        "filter_trials": SameQuestion(page_size="per_page", complete=every_match_on_the_page),
    },
)
```

An `unordered` argument's list is compared as a set, including two such calls in one turn. A call differing only in
`page_size` is served from an earlier page when your `complete` says that page held every match; a cut page never
answers another, a `complete` that raises reads as "not complete", and two page sizes in one turn both run. Every
other argument must match as written, and resolved references compare by value. The served reply says what differed.
A tool in `same_question` must be in `repeatable`, or the definition is refused.

## 13. A worker that acts by writing code

Give a worker `code=CodeActing(mode=...)` in `worker_spec` (ADR-0161):

| mode | the worker has | use it when |
|---|---|---|
| `react` (the default) | its tools, one call a model turn | few calls, or calls a person should see one by one |
| `ptc` | its tools and `eval`, a program that may call them | a worker that sometimes loops over many reads |
| `codeact` | `eval` only; its tools are reachable from code alone | the work is a program: loop, filter, combine, return only the result |
| `rlm` | `codeact`, and a program may ask a model: `llm_query`, `llm_query_batch` | a long input whose pieces must be read, not just counted |

```python
from rag_wright.harness import CodeActing, worker_spec

worker_spec("swatch_checker", "Checks swatches against a buyer's standard.", prompt, tools, Findings,
            ledger=ledger, definition=DEFINITION,
            code=CodeActing(mode="codeact", calls_per_program=50, timeout_s=10, memory_mb=64))
```

- **The runtime is QuickJS**: JavaScript, in-process, with no filesystem, network, shell or clock. A program reaches
  only the worker's own tools, as `await tools.<camelCaseName>({...})`, so it cannot call another worker's operations.
- **A call made from code is the run's call.** Each one goes through the worker's tool middleware, as a call the model
  made does: it is on the run's call record, counted in its tally and held to its budget, and the product's error
  policy applies. Only holding a large result by reference is skipped, because the program needs the value. A program
  past `calls_per_program` is stopped inside the program and told why.
- **The mode is gated by the model.** `ModelProfile.code_modes` lists the modes a model is measured to use; any other
  falls back to `react`, with a warning. A model passed to the builders is trusted. Measured on
  `qwen3.8-27b-modal-or`: `codeact` answered in 7 calls (~$0.002); `ptc` answered too, in 23 calls ($0.028), switching
  between its tools and `eval`. Prefer `codeact` for a worker whose work is a program.
- **`rlm`: a program asks a model about the pieces it chooses.** `await tools.llmQuery({prompt})` and
  `await tools.llmQueryBatch({prompts})` (in Python, `from tools import llm_query, llm_query_batch`) ask a plain
  model -- no tools, depth 1 -- and return text; a batch runs `sub_concurrency` at a time and keeps its order. The
  input stays data in the program; only what the program returns enters the worker's context. Each sub-call is one of
  the tier's model calls, refused past its share of the run's budget, and a batch streams `progress` run events
  (`done` of `total`). `CodeActing(sub_model=...)` names the model asked (through the profile seam); without it, the
  worker's own. The engine's RLM capabilities use the same call (`rag_wright.api.SubQueries`).
  Measured on `qwen3.8-27b-modal-or`: on 240 reports whose results had to be read, `rlm` was right in 30 calls,
  about 21 of them sub-calls; `react` miscounted (41 for 42).
- **A program's call always runs.** A tool the product lists in `repeatable` has its repeats served from the run's
  record for the model; a call from code is kept on the record but never served from it, since each program is fresh
  code that needs the value (found live: a served reminder reached a program as text, which it parsed wrongly).
- **A QuickJS program can read a large result.** A tool's table or list crosses into the program as one JSON text and
  is a value again before the program sees it, so there is nothing to parse. Measured on 1,941 rows of 29 cells: five
  programs at once take 1 s (164 s before), and 23,292 rows fit in the default 64 MB. Reading the result counts against
  `timeout_s`; waiting for the tool does not.
- **Choose where large data is worked on.** The QuickJS interpreter has no files, no network and no Python, so it cannot
  open a CSV or use pandas; what it computes over is copied into it.

  | the data | do this |
  |---|---|
  | up to some 20,000 rows of 30 cells | return the rows from the tool, and let the program compute |
  | more, and a query can narrow it | filter or total in the tool's own database, and return the result |
  | more, and the work needs all of it | Python in a sandbox profile (below), with pandas or polars in its Dockerfile and the data in its image; a tool's result still crosses into a sandbox as text |
- **A program that ran out of time is told so**, with its limit (`<error type="Timeout">`), and the worker's next program
  runs. One that awaits a promise nothing resolves is told `Deadlock`.
- **Each dispatch has its own interpreter**, so one worker may be dispatched several times at once. It is closed when the
  dispatch ends, or when its run fails, is cancelled or pauses for a person. After a pause the program that paused runs
  again from its start, with its tools; what earlier programs left on `globalThis` is gone. A cancelled run ends when
  the program it was in does, at most its `timeout_s` later.
- In QuickJS a failed call reaches the program as `Host function failed`, without the reason (`langchain_quickjs`);
  the model is given the reason by the error policy. Python programs get the reason (`tools.ToolError`).

### Python in a sandbox profile

`CodeActing(mode="ptc" or "codeact", runtime="sandbox", sandbox="<profile>")` gives the worker `run_python`: each program runs
in a sandbox of the named profile, one sandbox per dispatch of the worker, shared by that dispatch's programs, tagged
with the run and closed when the dispatch ends, or when its run fails, is cancelled or pauses. A profile is registered once, by name:

```python
from rag_wright.harness import HostCopy, SandboxProfile, register_output_store, register_sandbox_profile

register_output_store("renders", MyBucketStore())          # yours: put(key, bytes) -> where they now are
register_sandbox_profile(SandboxProfile(
    name="blender-4.2", provider="modal", dockerfile="images/blender.Dockerfile",  # the libraries
    cpu=4, memory_mb=16384, gpu="L4", network="blocked", program_timeout_s=900,
    keep_across_pause=True, outputs=HostCopy(store="renders", prefix="turntables")))
```

- **Outputs**: what a program writes under `/outputs` goes to your store with your credentials (`HostCopy`, under
  `prefix/<run>/<worker>/`), and the worker is given where each file now is; no secret enters the sandbox. Mounting a
  bucket instead (`BucketMount`) puts a key in the sandbox: scope it to one prefix.
- **A provider's limits are checked when a profile is registered**: a GPU, a snapshot or a bucket mount it cannot give
  is refused then. The providers are Modal (`pip install rag-wright[modal]`) and Daytona (`pip install
  rag-wright[daytona]`, with `DAYTONA_API_KEY` set; GPU and snapshots, no bucket mounts). Switching is `provider=`
  alone: the same Dockerfile builds on either. The image is built from the Dockerfile and cached by content, so a
  changed Dockerfile is a new image.
- **The network is blocked** unless the profile names domains. Seconds in the sandbox are the run's
  (`TierSpend.sandbox_seconds`). `keep_across_pause` snapshots the sandbox when a dispatch ends or pauses and starts the
  worker's next programs in the run from it, so a person's answer between them loses no file. The snapshot is named in
  the run's store (`AgentDoor(store=)`), so any server may resume the run; with none, a worker that is the whole agent
  keeps it in this process until the run completes. A provider keeps a snapshot for a time (Modal, 30 days): after that
  the worker starts with no files, and its first program's result says so (`files_lost`). A provider of your own raises
  `SnapshotGone` for one it no longer has.
- **A program may call a tool that asks the person.** It ends at that call and the run pauses; after the answer it runs
  again from its start, and the call returns the answer. What it did before the call is done again, so ask first, or
  make the earlier calls safe to repeat.
- **A program calls the worker's tools** by importing them: `from tools import list_mills`, then
  `list_mills()` with keyword arguments. Each call is sent to the host over the program's standard output and input,
  run there through the worker's own tool middleware (so it is in the run's call record and budget, under the run's
  scope), and its value returned; a refused or failed call raises `tools.ToolError`, and a program may make at most
  `calls_per_program` of them. No network and no secret is needed in the sandbox for this. `mode="ptc"` keeps the
  worker's tools beside `run_python`; `mode="codeact"` leaves it only `run_python`.


## 14. Your agent as a capability, invoked by name

Register the agent as an `agent` capability (ADR-0161; the `authoring-a-capability` skill) and any caller invokes it
by name through the engine API, with typed input and typed output, as it invokes a subgraph or a model. The worked
example is `examples/agent_quickstart.py`: an inspection desk over public data (`examples/agent_data/`, 1,941 steel
plates), its worker acting by code, registered, invoked by name, asking back, and served over MCP; its tests run it
with a scripted model and its live eval is `tests/harness/test_agent_example_eval_live.py`: 48 questions (30 with a
computed answer, 18 open), each run twice. Measured 2026-12-07 on its first 24 with `qwen3.8-27b-modal-or`: the output contract held on
every run, 94% and 100% of the answerable runs were right (the one miss named the fault `K_Scratch`, where the data's
label has the typo `K_Scatch`), and 4 of 6, then 6 of 6, open questions were asked back. The
cause was routing (section 9), changed 2026-12-25; the first step then asked back on 33 of 36 open questions. The gate is
now 90%, and the 48 questions have not yet been run end to end.

```python
from rag_wright.harness import AgentCapability, AgentDoor


def ticket_agent(resources):  # the manifest's impl_ref: (resources) -> port
    door = AgentDoor(definition=DEFINITION, resources_for=lambda context: resources, settings=settings,
                     entry="worker", worker="ticket_worker")   # or "orchestrator"; one door per process for resumes
    return AgentCapability(door, context_from(resources), output=TicketFindings)
```

```python
from rag_wright.api import ainvoke_agent

result = await ainvoke_agent("ticket_triage", {"ticket": "Printer offline"}, resources=ws)
if result.status == "suspended":                              # it asked a person; may_pause=True
    result = await ainvoke_agent("ticket_triage", {}, resources=ws, run_id=result.run_id, answer="Floor 3")
result.output                                                 # a TicketFindings, or the degrade value
```

- **The boundary is the manifest's** (`AgentBoundary`): the input is checked against `input_contract`; the output is
  checked against `output_contract`, and an output that is missing or does not fit is `degraded`, with the manifest's
  `degrade` value, never an exception. A pause from an agent that declares it may not pause is degraded too.
- **`entry="worker"` runs one worker as the whole agent**: its typed report is the output. An `orchestrator` or
  `chat_manager` entry answers in words; `AgentCapability` puts its last answer into the output contract with one
  structured call through the model-profile seam (ADR-0045), or your own `read_output=`. `message_for=` turns the typed
  input into the run's opening message (its JSON by default).
- **The engine API never imports the harness**: `ainvoke_agent` reads any port with `ask(inputs, run_id=)` and
  `answer(run_id, answer)` returning an `AgentTurn` (and `read(run_id)` for `aread_agent`); `AgentCapability` is the
  harness's.
- **Discovered and served like any capability.** `publish(slug)` writes its ARD card (`application/agent-card+json`)
  with its contracts as JSON Schema beside their pointers, so a reader knows what it takes and returns without your
  code. `build_capability_mcp(slug, resources=ws)` serves it over MCP: `<slug>` takes the input contract as typed
  arguments, `<slug>_answer` answers a suspended run (an agent that may pause), `<slug>_status` reads a run back, and
  each returns `{status, run_id, output, question, needs, outcome}`. Served to many tenants, it takes
  `auth=`, `scope_for(access_token)` and `resources_for(scope)` as the harness's servers do: each call runs, is
  answered and is read back under the caller's scope, so one tenant cannot read another's run.
  `build_catalog_mcp(slugs, ...)` serves several capabilities from one server. A long run outlasts the call as on
  `build_agent_mcp`: a waiting call is sent MCP progress per run event, the agent's tools run as MCP tasks for a
  client that asks (`tasks=False` serves none), and `wait: false` returns `running` at once, the run going on in the
  background to be followed with `<slug>_status` (`failed` with its error if it raised). With a paywall such a run is
  held for before it leaves, so a caller who cannot pay is refused at once, and is charged once where it runs.
  Measured on `qwen3.8-27b-modal-or`: the planner served
  over MCP paused, was read back, and finished on the answer in 3 calls ($0.0014).
- Measured on `qwen3.8-27b-modal-or`: a worker entry returned its report as the output; an orchestrator entry paused,
  was resumed by name with the answer, and its answer was put into the contract: 5 to 7 calls, about $0.003.

### An agent that invokes another agent

A worker may invoke another agent capability by name: give it `agent_tool(slug, resources)`, a tool whose arguments
are that agent's input contract and whose result is its output contract (or, when degraded, `{"status": "degraded",
"outcome", "output"}`, with `needed` when the agent asked something it may not pause for). The agent it invokes may be
a whole harness, with its own orchestrator and workers.

```python
from rag_wright.harness import agent_tool, worker_spec

worker_spec("season_planner", "Plans a season's fabrics.", prompt,
            [agent_tool("swatch_finder", resources)], Findings, ledger=ledger, definition=DEFINITION)
```

- **Under the caller**: the nested agent runs under the caller's scope, on a thread keyed under the caller's run.
- **Limits down** (`rag_wright.api.AgentLimits`): one level deeper, past `MAX_AGENT_DEPTH` (3) degraded with outcome
  `too_deep` and not run, which is also what stops an agent that ends up invoking itself; the caller's deadline
  (`deadline` when passed); and no more model calls than the calling worker has left of its share of the run's
  budget (`budget` when that leaves it too few to run). Each is an outcome, never an exception.
- **Spend up**: its model calls and tokens are the calling worker's, counted in the run's tally. Each call is claimed
  from the worker's share before it is made (`AgentLimits.meter`), so agents running together cannot pass it between
  them. A port of your own that does not claim its calls is counted by its turn's `spent` when it ends. Seconds in a sandbox
  are recorded in the nested run's own tally; no run has a sandbox-seconds budget to pass down.
- **Its question is the caller's**: when an agent that may pause asks a person, the caller's run pauses with that
  question (`Pending.kind == "nested_agent"`), and the answer resumes it. A resume replays the tool, so each of the
  nested agent's steps is remembered by its run (in this process, as the door's run records are) and made once.
- **One door per process for the agent a factory returns**, so a resume finds the nested run.
- Measured on `qwen3.8-27b-modal-or`, an outer worker invoking an inner whole harness: right each time, 19 to 56
  model calls ($0.015 to $0.094). The spread is the inner orchestrator's (6 to 25 calls a run on the same brief) and,
  before the fix, an inner question the worker was not told about: it reworded its brief blind and called again. A
  degraded pause now carries the question back (`needed`).

## 15. How a worker's attempts are arranged: `Route`, `Cascade`, `Vote` and `BestOf`

Give a worker `pattern=` in `worker_spec` (ADR-0167) to run it on more than one model, or more than once:

| pattern | what it does | use it when |
|---|---|---|
| none (the default) | the worker runs once, on its own model | one model does the job at a cost you accept |
| `Route` | chooses one member for each task; only it runs | you can tell from the task which model it needs |
| `Cascade` | the first member tries; the second gets the task if that attempt is not accepted | a cheap model usually succeeds, and code can often tell when it did not |
| `Vote` | several attempts, none seeing another; the answer most of them give is returned | an occasional slip is costly, and two answers can be compared |
| `BestOf` | several attempts, each marked by a `Judge`; the one that meets the most criteria is returned | the work has many good answers, so no two would agree: a summary, a plan, a draft |

```python
from rag_wright.harness import Cascade, Checked, worker_spec

def cites_its_reports(answer: Checked) -> str | None:
    """Why this report is not good enough, or None."""
    return None if answer.report.sources else "it cites no report"

worker_spec("lab_report_reader", "Reads lab reports.", prompt, tools, Findings, ledger=ledger, definition=DEFINITION,
            pattern=Cascade({"small": "deepseek-flash", "strong": "qwen3.8-27b-or"}, check=cites_its_reports,
                            repeat_safe=True))
```

A runnable product with a `Route`, and a `Cascade` whose judge can be tried on known answers first, is
`examples/worker_patterns.py`. The engine's tests run it.

**Start with one model and one attempt.** Add a pattern when your own records show which tasks go wrong:

| what you see | use |
|---|---|
| the cheap model is right most of the time, and code or a judge can tell when it is not | `Cascade` |
| it is wrong now and then, never the same way twice, and the answer is a fact, a number or a label | `Vote` |
| both: cheap models slip, and some tasks are too hard for them | a `Vote` first in a `Cascade`, with a check |
| the task itself says which model it needs | `Route` |
| a piece of writing that is sometimes good and sometimes not | `BestOf` |
| it is wrong in the same way each time | none of these: look at the prompt, the tools and the data |

**A member** is a model id, meaning this worker on that model, or another `worker_spec`, a specialist with its own prompt
and tools that returns the same report. Each is a full worker, with its own caps, grading and code mode. The orchestrator
still sees one worker. The tally names each member (`lab_report_reader/small`), and all of them draw on the run's budget.

**`Route(members, default=, choose=, when=, threshold=)`.** `choose` is your function: it gets a `RouteTask` and returns a
member's name, or `Chosen(member, why)`. Without one, the decision model picks from `when`, one sentence per member saying
what it is for. The default runs when the decision model is unavailable or less sure than `threshold`, and when your
function fails, declines or names no member.

**`Cascade(members, check=, tries=, max_tries=, blocked_moves_up=, repeat_safe=)`.** Two members or more, in the order they
try. What moves a task up:

| an attempt | what happens |
|---|---|
| reports `done`, and `check` returns `None` (or there is no check) | accepted; no later member runs |
| reports `done`, and `check` returns a reason | the same member tries again while it has `tries` left, then it moves up |
| failed, reached its cap, or ended without a report | moves up |
| reports `blocked` | moves up; `blocked_moves_up=False` hands its question up instead |
| any of these, with fewer than three model calls left in the run's budget | stays, and the record says why |

- **The next member starts from a brief, not the history.** Code writes it: the task, why each attempt so far was not
  accepted, the last report, and every tool call with what it returned (up to 24,000 characters of results; past that a
  call is listed without its result). The attempts' files are passed on.
- **A report nobody accepted is not handed up as good.** The run reads `partial`, with the reason and the report in its last
  message, and `structured_response` is `None`. With a `Judge` it is the report that met the most criteria. A check that
  raises accepts nothing, so a broken check shows as `partial` runs.
- **When the last is blocked too the person is asked once**, with its question, and the next dispatch of that worker in the
  run starts at that member. After a restart it starts at the first again.
- **Write a check for what code can be sure of**: an id that exists, a total that adds up, a citation that is present. It
  runs on every `done` report. Read `resources` inside the check, as a tool does: the engine also builds each worker with
  none, to see which tools it holds. A wrong answer that looks right still passes; no pattern removes that risk.
- **A cascade can do a task twice.** Changes the first attempt made stand when the second begins, and two models may write
  different values. Say `repeat_safe=True` when that is acceptable; a worker with tools that does not is warned of once.
  A worker that must write once should report, and leave the write to a later step.
- **It saves money only if the first member usually succeeds**: every task that moves up pays for both. Read the records
  before you keep it.

**A judge as the check.** Where code cannot tell a good report from a bad one, give the cascade a `Judge`:

```python
from rag_wright.harness import Cascade, Judge

judge = Judge({"supported": "Every figure in the report is in a tool's result.",
               "answers": "The report answers what the task asks."}, model_id="qwen3.8-27b-or", check=cites_its_reports)
Cascade({"small": "deepseek-flash", "strong": "qwen/qwen3.7-plus"}, check=judge, repeat_safe=True)
```

- **It judges each criterion by what the tools returned**, an earlier attempt's calls included, and not by the worker's
  reasoning. Write a criterion as one plain statement that is true of a good report and that the evidence can settle.
- **Code first, then the decision model, then the judge's own model** (`model_id`), which is asked only for what the
  decision model is not at least `threshold` sure is met, and writes the reason the next member is given. Choose another
  model than the members': the engine warns when it is the same. Without one, the decision model judges alone and gives
  no reasons.
- **A judge that fails, runs out of budget or cannot tell accepts nothing.** Its calls count against the run's budget,
  under `worker/judge` in the tally, so leave room for them.
- **It reads at most 24,000 characters of results**, 8,000 of any one, and is told what was cut. A result held by reference
  (section 11), and what a program's own calls returned (section 13), it sees as the worker did.
- **The record keeps the findings**: `Attempt.judged` has each criterion's, with what judging cost, which the attempt's own
  figures leave out.
- **Try it on reports you know are right, and on ones you know are wrong, before you rely on it**:
  `await judge.judge(Checked(...))` judges one outside a run, and the example does it. A judge that rejects right answers
  does harm as well as cost money: when we measured one, 7 of the 16 answers it rejected were right, and most of those ended
  wrong after another try or the stronger model. When a model judges badly, try another one.
- **Leave form to code** (`Judge(check=)`): types, required fields, allowed values, totals. The mistaken rejections we saw
  were mostly of form, such as `5` where a decimal number was asked for.

**Trying again with the reason, then the next model: `tries`.**

```python
from rag_wright.harness import Cascade, Judge

judge = Judge({"supported": "Every figure in the report is in a tool's result."}, model_id="qwen3.8-27b-or")
Cascade({"small": "deepseek-flash", "middle": "qwen4-35b", "strong": "qwen/qwen3.7-plus"},
        check=judge, tries=2, max_tries=5, repeat_safe=True)
Cascade({"only": "deepseek-flash"}, check=judge, tries=3, repeat_safe=True)  # one agent, whose work is checked
```

- **A rejected member tries again in its own conversation**, with what the check said, so it reads nothing twice. One that
  reports the same again moves up at once. A failed, stopped or blocked one is not asked again.
- **`max_tries` holds all the attempts together.** Every member still to come keeps one, so a cheap model's retries never use
  up the strong one's.
- **You give the order.** Put the cheapest first by what a task costs on it, not by its price per token: models write very
  different amounts.
- **It ends early where another attempt would not help**: when the judge cannot be asked, and when two members in turn leave
  it unable to tell. The first may only not have looked, so one such report still moves up.
- **When every member misses the same criterion**, `settled` on the record says so: the criterion, or the judge, may be wrong.
- **`tries` is 1 unless you set it. Set 2 on a cheap member once you have tried the judge.** On 80 short tasks a second try
  corrected 5 of 7 real mistakes for $0.0007, with its judgement, where the strong model corrected 6 for $0.024. The tasks
  used no tools and seven is few, so read your own records: they have the cost of each attempt and why it was rejected.

**Several cheap models, then the strong one.** A cascade's first member may be a `Route`, which chooses who tries:

```python
from rag_wright.harness import Cascade, Route

Cascade({"cheap": Route({"lookup": "qwen3.8-27b-or", "reasoning": "deepseek-flash"}, default="reasoning",
                        when={"lookup": "One plain lookup.", "reasoning": "Several results compared, or a calculation."}),
         "strong": "qwen/qwen3.7-plus"}, check=cites_its_reports)
```

The members are then `lookup`, `reasoning` and `strong`; `cheap` only names the route. A task moves up to `strong`, never to
the other cheap member. One record holds the route's reason and both attempts. A question
handed up by a cheap member (`blocked_moves_up=False`) is answered to that member, whatever the route would choose by then.

**Several attempts and a majority: `Vote`.**

```python
from rag_wright.harness import Same, Vote

same = Same(exact=("composition", "weight_gsm"), meaning=("finding",))  # fields of the worker's report
Vote({"a": "deepseek-flash", "b": "qwen4-35b", "c": "qwen/qwen3.7-plus"}, same=same, repeat_safe=True)  # three models
Vote({"a": "deepseek-flash"}, times=3, temperature=0.7, same=same, repeat_safe=True)                    # one, three times
```

- **`Same` says what makes two reports one answer.** `exact` fields are compared in code, `meaning` fields by the decision
  model, and doubt counts as a difference. A field in neither is not compared, so name every one that matters.
- **More than half of all the attempts must agree**: two of three, three of five. One that failed or was stopped does not
  lower that. Just enough attempts start together for a majority, and more only while one is still possible.
- **The report returned is one of theirs, as written**: the first that agreed, never a blend.
- **No majority, no answer**: the run reads `partial`, and its last message holds the answers that competed. With
  `judge=Judge(...)`, the judge is asked then, and only then, to choose among them.
- **A blocked attempt does not vote.** Its question goes to the person only when nothing else settled the vote. The answer
  starts a new vote. A tool that stops to ask the person asks in each attempt that calls it.
- **A vote removes slips, not shared mistakes.** An error every attempt makes wins every vote, so different models are
  worth more than one model repeated.
- **It costs at least two attempts, and their changes all stand**, the losing ones' too: say `repeat_safe=True` only when
  that is acceptable. Attempts running together also share the run's budget (`RunBudget`), so leave room for them.
- **The record** has `settled`, how the vote ended, and `agreed`, the attempts that gave the answer. Each `Attempt` has its
  `number`, which the `member` event carries as `attempt`. Comparing is tallied under `worker/same`.

**Cheap models vote, then the strong one: a `Vote` first in a `Cascade`.**

```python
from rag_wright.harness import Cascade, Judge, Same, Vote

judge = Judge({"supported": "Every figure in the report is in a tool's result."}, model_id="qwen3.8-27b-or")
cheap = Vote({"a": "deepseek-flash", "b": "qwen4-35b"}, same=Same(exact=("composition", "weight_gsm")))
Cascade({"cheap": cheap, "strong": "qwen/qwen3.7-plus"}, check=judge, repeat_safe=True)
```

| the vote | what happens |
|---|---|
| most agree, and `check` accepts the answer (or there is no check) | that is the answer; the strong model never runs |
| most agree, and `check` rejects the answer | the strong model gets the task, with the reason |
| no majority, all blocked, or all failed | the strong model gets the task, with the competing answers |

- **Give it a check.** A mistake every attempt makes wins its vote, and only a check can catch it. That costs one judgement for
  each vote that is settled.
- **The strong model is told what every attempt's tools returned**, each result once. The judge reads the majority answer by
  the results of the attempt that gave it.
- **A vote is one try and is not held again**, whatever `tries` is; the later members have theirs.
- **It leaves two records.** The cascade's has the vote as one attempt, with its whole cost. The vote's own has each attempt,
  and its `within` names the cascade's step. Add up the records whose `within` is empty, or the vote is counted twice.
- **`repeat_safe` is the cascade's to say**, for its vote too.

**Several attempts and the best one: `BestOf`.**

```python
from rag_wright.harness import BestOf, Judge

judge = Judge({"supported": "Every figure in the summary is in a tool's result.",
               "complete": "Every test that failed is mentioned.",
               "brief": "The summary is at most five sentences."}, model_id="qwen3.8-27b-or")
BestOf({"a": "deepseek-flash", "b": "qwen4-35b"}, judge=judge, required=("supported",), repeat_safe=True)
```

- **Every attempt runs**, together, and the judge marks each answer by itself, by what that attempt's own tools returned.
  It never compares two, so their order cannot sway it. Code takes the one that meets the most criteria.
- **`required` names what an answer must meet**; the others only rank. Left out, all of them are required. An answer that
  misses one, that the judge's `check` rejects, or that nobody could judge is never returned as good.
- **Among equals the earlier attempt's is returned**: name the member you prefer first.
- **When none is good enough** the run reads `partial`, and its last message holds the one that came closest and why. A
  blocked attempt's question goes to the person instead.
- **It costs every attempt and a judgement of each**, all from the run's budget, so leave room for the judge
  (`RunBudget`). `times`, `temperature` and `repeat_safe` are as a `Vote`'s.
- **Vote or best of?** Vote when the answer is a fact, a number or a label. Take the best when it is a piece of writing.

**Temperature.** Every agent runs at 0, the most repeatable setting, though not a guarantee of the same words twice.
`worker_spec(temperature=)` sets a worker's own, and `Vote(temperature=)` or `BestOf(temperature=)` its members'. One model voting with itself at 0
mostly repeats itself, so its agreement says little, and the engine warns of it. The decision model and a judge stay at 0.

- **Leave it at 0** for one attempt, for different models voting, and wherever a figure or a label must come out the same.
- **Raise it when one model makes several attempts** (`times=`), so that they differ. The 0.7 above is a common
  starting point and not one we measured: lower it if attempts begin to fail or to report nonsense.
- **It does not make a model more accurate.** Different models differ more usefully than one model at a higher setting.

**Choosing by policy.** `RoutePolicy` is a route's `choose`, declared by kind of task and checked in code:

```python
from rag_wright.harness import Route, RoutePolicy, TaskKind

policy = RoutePolicy(floor=0.8, kinds={
    "lookup": TaskKind(when="One plain lookup.", prefer=("small",), quality={"small": 0.92, "large": 0.95}),
    "photo": TaskKind(when="Reading a photo of a report.", prefer=("large",), input_kinds=frozenset({"image"}),
                      quality={"large": 0.88})})
Route({"small": "deepseek-flash", "large": "qwen3.8-27b-or"}, default="small", choose=policy)
```

- **The kind** comes from your `kind_of` function, or from the decision model reading each kind's `when`. A task it cannot
  place has no kind and starts at the default.
- **The member** is the first that qualifies: those the kind prefers, then the default, then the others.
- **It qualifies when its model's profile says it can**: it reads what the task carries and what the kind needs
  (`input_kinds`), and holds it (`context_tokens`). With a `floor`, its measured `quality` on this kind must reach it.
  **What is not known does not qualify**: a profile that does not state its input kinds is not given images, and with a
  floor a member you have not measured is not used. Fill in `ModelProfile.input_kinds` and `context_tokens`.
- **When none qualifies the task is refused**: no model runs, the worker says why, and the record's `refused` holds it.
  `when_none_fits="default"` runs the default instead. A function of your own may return `Refused(why)` too.
- **As a cascade's first member**, a policy sends a task no cheap member qualifies for straight to the stronger one, and
  never moves a task up to a stronger one that does not qualify. With a `floor`, give the stronger member's `quality` for
  each kind too, or nothing moves up to it.
- **A conversation that stays with one member** leaves it when a later message brings what it cannot take.

It does not learn: the preferences and qualities are yours, from your own tasks.

**A person's answer goes to the member that asked**, in a `Route` as in a `Cascade`, and not through the choice again.

**The record.** Each dispatch leaves a `PatternRun`: the members, and an `Attempt` for each try, with its `outcome`, `why` it
ran, `not_accepted`, calls, tokens and cost. It is told as `dispatch` run events (section 5), and in Langfuse each attempt is
a span. `not_accepted` can quote the report, so treat the record as the tenant's data; the span carries only `why`.

**Not supported:** a pattern inside another, except a `Route` or a `Vote` as a cascade's first member.
