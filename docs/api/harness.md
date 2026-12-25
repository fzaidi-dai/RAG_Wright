# Agent harness reference — `rag_wright.harness`

> **Generated** from the live `rag_wright.harness.__all__` by `scripts/build_api_docs.py` — do not edit by hand. The agent harness tier (ADR-0139): what a product builds its agent on. It reaches the rest of the engine only through `rag_wright.api`. The design reference, with what a product declares and why, is `docs/harness.md`.

## Types

### `AgentDefinition(surface: 'ToolSurface', workers: 'tuple[Any, ...]', context_schema: 'Any', retry_on: 'tuple[type[BaseException], ...]', message_for: 'Any', model_id_for: 'Any', prompts: 'AgentPrompts', repeatable: 'frozenset[str]', question_argument: 'dict[str, str]', framings: 'tuple[str, ...]', carry_forward: 'Any', rules: 'tuple[Any, ...]', decision_points: 'tuple[Any, ...]', read_framing: 'Any', routing: 'RoutingThresholds | None' = RoutingThresholds(d1=0.7, d2=0.5, b1=0.6), budget: 'RunBudget' = RunBudget(model_calls=60, tool_calls=100, reserve=2, dispatches=6), hold_over: 'int | None' = 4000, shown_in_full: 'frozenset[str]' = frozenset(), same_question: 'dict[str, SameQuestion]' = <factory>, views: 'dict[str, Any]' = <factory>) -> None`

One product's agent, as the substrate needs to see it.

**Frozen**: a definition a middleware could edit mid-run is one where the tier split differs between two calls in the same run.

### `AgentPrompts(chat: 'str', orchestrator: 'str', memory: 'str', skills: 'dict[str, str]', skills_preamble: 'str', not_a_filesystem: 'str', looking_for_subjects: 'str', subject_file_endings: 'tuple[str, ...]', worker_filesystem_note: 'str', orchestrator_description: 'str', label: 'str') -> None`

Every word a product says to its model: the tier prompts, the memory line and the authored skills.

**Frozen**: a prompt a middleware could edit mid-run is one where two turns were given different instructions.

### `RoutingThresholds(d1: 'float' = 0.7, d2: 'float' = 0.5, b1: 'float' = 0.6) -> None`

The probability at or above which the decision model's routing answer is taken (ADR-0146); below it the tier decides as it did before there was a decider. The defaults are the measured ones on the harness's routing gold sets; a product overrides them on its `AgentDefinition` after measuring its own.

### `RunBudget(model_calls: 'int' = 60, tool_calls: 'int' = 100, reserve: 'int' = 2, dispatches: 'int' = 6) -> None`

What one question may spend across every tier, and what each tier keeps back for the tiers above it.

**Per question, counted from the person's latest message**: a run kept for a conversation has the budget again for each message, and an answer to a clarification continues the question it answers. `WhatTheRunSpent` still counts every call of the run.

**A tier stops at the budget less the reserve of every tier above it**: a worker (two tiers above it) at `model_calls - 2 * reserve`, the orchestrator at `model_calls - reserve`, the chat-manager at the whole budget. So a worker that spends all it may still leaves the orchestrator and the chat-manager the calls to compose an answer: a cost control that cannot become a failure. The same holds for tool calls.

**Beside the per-invocation caps, not instead of them** (`errors.MODEL_CALLS_PER_INVOCATION`): those bound one tier's one invocation; this bounds the run's bill, which a run with several dispatches would otherwise multiply.

### `SameQuestion(unordered: 'frozenset[str]' = frozenset(), page_size: 'str | None' = None, complete: 'Any' = None) -> None`

When two calls to one tool, written differently, ask the same question.

**A repeat was recognised only when written byte for byte the same.** Measured on TexWright: the same cases named in a different order, and the same filter with a page size of 50, then 20, then 8 when every page held all 8 matches, each ran as a new question. Whether a difference changes the answer is the product's to say, per tool.

### `RunResult(run_id: 'str', context: 'RunScope', state: 'dict[str, Any]', outcome: 'RunOutcome | None' = None, waiting_on: 'Pending | None' = None) -> None`

One user-initiated agent turn, and the scope it ran under.

`run_id` is the run's identity: a run must outlive the view that started it, so it is returned rather than held in memory, and it is what `resume_run` addresses.

### `RunOutcome(*values)`

What became of a run, named in CODE because none of it is a judgement.

**Every transition here is decidable from the state alone**, which is why it is not in a prompt: the project's own rule is that a warning in a prompt is not a constraint, and `read_the_question` was instructed in four places and obeyed zero times.

**The distinction between `PARTIAL` and `NOTHING_CAME_BACK` was measured, not designed.** Three reproduced failures showed two different shapes: when the whole-turn clock fires, and when a caller's own ceiling fires, the finished work is still in the checkpoint -- so there is something to show. When the retries are exhausted the model never answered, and the checkpoint holds only the user's question. A single "proceed with what returned" rule would have rendered the second as a partial answer, which is worse than failing.

Members: `COMPLETE` (`'complete'`), `PARTIAL` (`'partial'`), `NOTHING_CAME_BACK` (`'nothing_came_back'`), `WAITING_ON_A_PERSON` (`'waiting_on_a_person'`)

### `Pending(kind: 'str', question: 'str', needs: 'tuple[str, ...]') -> None`

What a paused run is waiting on: one `question` to show, and the `needs` behind it one by one.

`kind` says which pause: `ask_the_user` (the chat-manager asked), `confirm_view` (the view moved) or `batched_needs` (the workers' needs, batched by the orchestrator, or several questions pending at once). `needs` is never empty: a single question is its own one need, so a product renders fields from it alone.

### `AgentDoor(definition: 'Any', resources_for: 'Callable[[Any], Any]', settings: 'Any' = None, entry: 'str' = 'chat_manager', worker: 'str | None' = None, checkpointer: 'Any' = None, store: 'Any' = None, model: 'Any' = None, skills: 'dict[str, str] | None' = None, accounting: 'Any' = None, usage: 'Any' = None, name: 'str' = 'agent', paywall: 'Any' = None, pricing: 'Any' = None, runs: 'RunRegistry' = <factory>, tool_pricing: 'dict[str, Any]' = <factory>, spend: 'Any' = None) -> None`

One product's agent, opened at the tier `entry` names, for any surface to drive.

#### `AgentDoor.ask(self, context: 'RunScope', message: 'str', *, run_id: 'str | None' = None, on_event: 'OnEvent | None' = None, budget: 'Any' = None, earlier: 'Sequence[tuple[str, str]]' = ()) -> 'RunResult'`

Start a run, or a further turn of `run_id`'s, and wait for it; what became of it, read back. `on_event` is told each event as it happens; `budget` replaces the definition's for this run. `earlier` starts a run that goes on from a conversation held elsewhere: what was asked and what was answered, turn by turn. Raises `RunBusy` when a call is working on `run_id` now.

#### `AgentDoor.answer(self, context: 'RunScope', run_id: 'str', answer: 'Any', *, on_event: 'OnEvent | None' = None) -> 'RunResult'`

Give a paused run its answer and wait for it. Raises `NoSuchRun`, `NotWaiting` when it asked nothing, or `RunBusy`.

#### `AgentDoor.start(self, context: 'RunScope', message: 'str', *, run_id: 'str | None' = None) -> 'str'`

`ask` without waiting: the run goes on in this process and its id comes back at once. Read it with `live` and `read`; a failure is kept as `live(...).error`.

#### `AgentDoor.resume(self, context: 'RunScope', run_id: 'str', answer: 'Any') -> 'str'`

`answer` without waiting. Raises as `answer` does, before anything runs.

#### `AgentDoor.live(self, context: 'RunScope', run_id: 'str') -> 'Live'`

Whether a call is working on the run now, and the error its last attempt ended with.

#### `AgentDoor.read(self, context: 'RunScope', run_id: 'str') -> 'RunResult'`

Where a run got to. Raises `NoSuchRun` for no run by that id in this scope.

#### `AgentDoor.view_resource(self, tool: 'str') -> 'dict[str, Any]'`

The page of `tool`'s view, as an MCP host reads it: `uri`, `mimeType`, `text` (the HTML) and `_meta.ui` (the CSP, permissions and border its sandboxed frame is built with). Raises `KeyError` for a tool with no view.

#### `AgentDoor.call_from_view(self, context: 'RunScope', tool: 'str', arguments: 'dict[str, Any]') -> 'dict[str, Any]'`

Run `tool` for a view (its `tools/call`), under the caller's scope, built as a run builds it: metered, and charged with `paywall` at `tool_pricing`. Returns the call's result as an MCP host passes it to the view (`content`, `structuredContent`, `isError`), a viewed tool's output drawn for its view. A failure the product explains (`definition.message_for`) is an error result; any other is raised.

Raises `PermissionError` for a tool the surface does not offer this scope, or whose view hides it from views (`visibility=["model"]`), and `PaymentRequired` for a priced call the account cannot cover.

### `AgentCapability(door: 'AgentDoor', context: 'RunScope', *, output: 'type', message_for: 'Callable[[Any], str] | None' = None, read_output: 'Callable[[RunResult], dict | None] | None' = None) -> 'None'`

An `AgentDoor` as an agent capability's port (ADR-0161): what an agent's `impl_ref` factory returns, for `rag_wright.api.ainvoke_agent`.

The typed input becomes the run's opening message (`message_for`, by default its JSON); the run's output is read back as plain data for the output contract (`read_output`, by default the worker's report on a `worker` entry, else the last answer put into `output` by `rag_wright.api.answer_as`).

#### `AgentCapability.ask(self, inputs: 'Any', *, run_id: 'str | None' = None, limits: 'Any' = None, on_event: 'OnEvent | None' = None) -> 'Any'`

Run the agent on `inputs`, within `limits` when it is nested (ADR-0161): under the caller's scope, held to what the caller has left of its model calls and its deadline, its spend reported for the caller to count. `on_event` is told each run event as it happens.

#### `AgentCapability.answer(self, run_id: 'str', answer: 'Any', *, limits: 'Any' = None, on_event: 'OnEvent | None' = None) -> 'Any'`

_(no docstring)_

#### `AgentCapability.read(self, run_id: 'str', *, limits: 'Any' = None) -> 'Any'`

Where the run got to, as a turn (`rag_wright.api.aread_agent`), under `limits.scope` when given.

### `NoSuchRun`

No run by that id in this scope (never started, or another scope's).

### `NotWaiting`

The run is not waiting on an answer, so there is nothing to resume.

### `RunBusy`

A call is working on the run now; ask or answer it once that call has finished.

### `McpToolSurface(connections: 'dict[str, dict[str, Any]]', headers_for: 'Callable[[Any], dict[str, str] | None]', _served: 'dict[str, _Served]' = <factory>, views: 'dict[str, Any]' = <factory>) -> None`

A `ToolSurface` over MCP servers: made by `connect`, not by hand.

#### `McpToolSurface.build(self, context: 'Any', resources: 'Any', *, only: 'Any' = None) -> 'list[Any]'`

This run's tools the model may call (`only`: some of `exposed_names`), each call sending the run's headers.

#### `McpToolSurface.app_tools(self, context: 'Any', resources: 'Any') -> 'list[Any]'`

The tools only a view may call (`visibility: ["app"]`), for `AgentDoor.call_from_view`.

### `CombinedSurface(*surfaces: 'Any') -> 'None'`

Several surfaces as one (the product's own and its MCP servers'): each builds the operations it exposes.

#### `CombinedSurface.build(self, context: 'Any', resources: 'Any', *, only: 'Any' = None) -> 'list[Any]'`

_(no docstring)_

#### `CombinedSurface.app_tools(self, context: 'Any', resources: 'Any') -> 'list[Any]'`

_(no docstring)_

### `Live(running: 'bool', error: 'str | None' = None) -> None`

A run's liveness: whether a call is working on it now, and the error its last attempt ended with.

### `InMemoryRuns() -> 'None'`

One process's registry. A process that dies takes it along, which is the honest answer for one process.

#### `InMemoryRuns.begin(self, key: 'str') -> 'bool'`

_(no docstring)_

#### `InMemoryRuns.beat(self, key: 'str') -> 'None'`

_(no docstring)_

#### `InMemoryRuns.end(self, key: 'str', error: 'str | None' = None) -> 'None'`

_(no docstring)_

#### `InMemoryRuns.live(self, key: 'str') -> 'Live'`

_(no docstring)_

### `ValkeyRuns(url: 'str', *, prefix: 'str' = 'rag_wright:runs', ttl_s: 'int' = 60) -> 'None'`

A registry shared through Valkey (or Redis; the protocol is the same), for servers in several processes.

`url` is a `redis://host:port/db` URL. `ttl_s` is how long a running mark outlives its last heartbeat; the heartbeat comes every third of it.

#### `ValkeyRuns.begin(self, key: 'str') -> 'bool'`

_(no docstring)_

#### `ValkeyRuns.beat(self, key: 'str') -> 'None'`

_(no docstring)_

#### `ValkeyRuns.end(self, key: 'str', error: 'str | None' = None) -> 'None'`

_(no docstring)_

#### `ValkeyRuns.live(self, key: 'str') -> 'Live'`

_(no docstring)_

### `McpAuth(*, mode: Literal['resource_server', 'oidc_proxy'], resource_url: str, scopes: tuple[str, ...] = (), issuer: str | None = None, jwks_uri: str | None = None, public_key: str | None = None, other_authorization_servers: tuple[str, ...] = (), algorithm: str = 'RS256', discovery_url: str | None = None, client_id: str | None = None, client_secret_env: str = 'MCP_OAUTH_CLIENT_SECRET', signing_key_env: str = 'MCP_OAUTH_SIGNING_KEY', storage_url: str | None = None, redirect_uris: tuple[str, ...] = ('https://claude.ai/api/mcp/auth_callback', 'https://chatgpt.com/connector_platform_oauth_redirect', 'https://chatgpt.com/connector/oauth/*', 'http://localhost:*', 'http://127.0.0.1:*'), consent: Union[bool, Literal['remember']] = True, forward_resource: bool = True, extra_authorize_params: dict[str, str] = <factory>) -> None`

How the agent's MCP server authenticates its callers. See the module docstring for the two modes.

### `MemoryWithoutTenancy`

A memory operation reached the store with no run context.

**Raised rather than defaulted, and that is the entire point of this module.** The fallback it replaces is silent and its consequence is a merge, not an error — so this must be loud enough that nobody is tempted to widen it into a default.

### `CodeActing(mode: 'Mode' = 'react', runtime: 'str' = 'quickjs', sandbox: 'str | None' = None, calls_per_program: 'int' = 50, timeout_s: 'float' = 10.0, memory_mb: 'int' = 64, sub_model: 'str | None' = None, sub_concurrency: 'int' = 8) -> None`

How a worker may act by writing code. The default is no code at all.

### `Route(members: 'Mapping[str, str | dict[str, Any]]', default: 'str', choose: 'Choose | RoutePolicy | None' = None, when: 'Mapping[str, str]' = <factory>, threshold: 'float' = 0.5) -> None`

Choose one member for each task; only it runs.

`choose` is the product's function, or a `RoutePolicy`, which chooses by kind of task. Without one, the decision model chooses from `when`, what each member is for. The `default` runs whenever there is no usable choice: the decision model is unavailable or less sure than `threshold`, or the function declined, failed, or named no member.

### `RouteTask(worker: 'str', brief: 'str', members: 'tuple[str, ...]', context: 'Any', run: 'str') -> None`

What a route's function is given: the task to choose a member for.

### `Chosen(member: 'str', why: 'str' = '') -> None`

A member, and why it was chosen, in words for the record.

### `Refused(why: 'str') -> None`

No member takes the task, and why. The worker ends without running one.

### `RoutePolicy(kinds: 'Mapping[str, TaskKind]', kind_of: 'KindOf | None' = None, floor: 'float | None' = None, when_none_fits: "Literal['refuse', 'default']" = 'refuse') -> None`

A `Route`'s `choose`, declared: `Route(members, default=, choose=RoutePolicy(kinds={...}))`.

A task runs on the first member its kind prefers that qualifies, then the default, then the others in order. A task of no known kind starts at the default. As the first member of a `Cascade`, it hands a task no cheap member qualifies for to the stronger one, and moves nothing up to a stronger one that does not qualify.

#### `RoutePolicy.check_members(self, members: 'Iterable[str]') -> 'None'`

Refuse a preference for a member the route does not have.

#### `RoutePolicy.kind_for(self, task: 'Any', decider: 'Any', threshold: 'float') -> 'tuple[str | None, str]'`

The task's kind, and how it was told, or why it was not.

#### `RoutePolicy.unfit(self, kind: 'str | None', carried: 'Needs', member: 'str', profile: 'Any') -> 'str'`

Why `member`, on a model with this `profile` (`None`: unknown), does not qualify; empty when it does.

#### `RoutePolicy.first_fit(self, kind: 'str | None', carried: 'Needs', profiles: 'Mapping[str, Any]', default: 'str', no_money: 'Mapping[str, str]') -> 'tuple[str | None, str]'`

The first member that qualifies, in the order this kind prefers them, and why those before it do not. `no_money` says why a member's next call would pass a spend cap; empty for one that has room.

### `TaskKind(when: 'str' = '', prefer: 'tuple[str, ...]' = (), input_kinds: 'frozenset[str]' = frozenset(), context_tokens: 'int' = 0, quality: 'Mapping[str, float]' = <factory>) -> None`

One kind of task.

### `Cascade(members: 'Mapping[str, str | dict[str, Any] | Pattern]', check: 'Check | Judge | None' = None, blocked_moves_up: 'bool' = True, repeat_safe: 'bool' = False, tries: 'int' = 1, max_tries: 'int | None' = None) -> None`

Try the first member; give the task to the next when its attempt is not accepted, until one is or none is left.

An attempt is accepted when it reports, its `status` is `done`, and `check`, if there is one, finds nothing wrong. One that failed, was stopped, or is blocked moves up. The next member gets a brief written by code (the task, why no attempt so far was accepted, the last report, and every tool call with what it returned), not their messages. When the last is blocked too, its question goes to the person, and the answer to that member.

**With `tries` a member whose report is rejected tries again first**, in its own conversation, with what the check said. One that reports the same again moves up at once. `{"a": model}` with `tries=3` is one agent whose work is checked.

**The first may be a `Route`**, which chooses one of its own members to try: `{"cheap": Route(...), "strong": ...}`. The task moves up past the route's other members. A question the chosen member asked a person is answered to that member, whatever the route would choose by then. **Or a `Vote`**, whose members all try: `{"cheap": Vote(...), ...}`. With no majority the task moves up. So does an answer they agree on that `check` rejects, since a mistake they all make wins the vote. A vote is one try, and is not held again.

**A report nobody accepted is not handed up as good**: the worker ends as one that was stopped, saying why and what came closest. It ends early when the judge cannot be asked, and when two members in turn leave it unable to tell: another attempt would not change that.

### `Vote(members: 'Mapping[str, str | dict[str, Any]]', same: 'Same', times: 'int' = 1, judge: 'Judge | None' = None, temperature: 'float | None' = None, repeat_safe: 'bool' = False) -> None`

Attempt the task several times, each by itself, and return the answer most of the attempts give.

`{"a": model}` with `times=3` asks one agent three times; three members ask each once. The members take turns, in order. The report returned is the first of those that agree, as it was written. A vote needs more than half of all the attempts asked for, so of three, two.

**With no majority there is no answer**: the worker ends as one that was stopped, with the answers that competed. A `judge` chooses among them instead: the one it accepts, and if it accepts several that differ, the one most attempts gave. If that leaves it open and an attempt was blocked, its question goes to the person.

### `BestOf(members: 'Mapping[str, str | dict[str, Any]]', judge: 'Judge', required: 'tuple[str, ...] | None' = None, times: 'int' = 1, temperature: 'float | None' = None, repeat_safe: 'bool' = False) -> None`

Attempt the task several times, each by itself, and return the answer that meets the most of the judge's criteria.

For work with many good answers, where no two would agree: a summary, a plan, a draft. The judge marks each answer by itself, by what that attempt's own tools returned, and code takes the one that meets the most criteria. Among equals the earlier attempt's is returned, so name the member you prefer first.

**An answer that misses a `required` criterion is never returned as good**, nor one the judge's own `check` rejects or nobody could judge. When none is good enough the worker ends as one that was stopped, with the one that came closest and why, unless an attempt was blocked: its question goes to the person.

#### `BestOf.mark(self, judgement: 'Judgement | None') -> 'tuple[bool, int]'`

Whether an answer is good enough, and how many criteria it meets.

### `Checked(worker: 'str', member: 'str', brief: 'str', report: 'Any', context: 'Any', run: 'str', evidence: 'tuple[Called, ...]' = ()) -> None`

What a cascade's check is given: a finished report, and the task it answers.

### `PatternRun(worker: 'str', pattern: 'str', members: 'tuple[str, ...]', attempts: 'list[Attempt]' = <factory>, refused: 'str' = '', settled: 'str' = '', agreed: 'tuple[int, ...]' = (), within: 'str' = '') -> None`

What one dispatch of a worker with a pattern did.

### `Attempt(member: 'str', model_id: 'str | None', why: 'str', outcome: 'str' = 'running', model_calls: 'int' = 0, input_tokens: 'int' = 0, output_tokens: 'int' = 0, cost_usd: 'float' = 0.0, calls_without_cost: 'int' = 0, not_accepted: 'str' = '', judged: 'Judgement | None' = None, number: 'int' = 0) -> None`

One member's try at a task.

### `Same(exact: 'tuple[str, ...] | Mapping[str, Callable[[Any], Any]]' = (), meaning: 'tuple[str, ...]' = (), threshold: 'float' = 0.8) -> None`

Whether two reports give the same answer. **A field in neither list is not compared**, so name every one that would make them different answers.

`exact` fields are compared in code: numbers, dates, ids, labels, a yes or no. Give a mapping to put a value in one form first, `{"ids": sorted}` where order does not matter. `meaning` fields are text, and the decision model is asked whether they state the same facts; it must be at least `threshold` sure.

#### `Same.same(self, first: 'Any', second: 'Any', *, task: 'str' = '', run: 'str' = '', decider: 'Any' = None, meter: 'Any' = None) -> 'bool'`

Whether they are the same answer to `task`. A doubt, and a decision model that cannot be asked, is a no.

### `Judge(criteria: 'Mapping[str, str]', model_id: 'str | None' = None, check: 'Callable[[Any], Any] | None' = None, threshold: 'float' = 0.8) -> None`

Whether a report is good enough, by the product's criteria and what the worker's tools returned.

`criteria` is `{name: what is true of a good report}`, each one plain statement that the evidence can settle: "Every figure in the report is in a tool's result." `check` is the product's own check in code, which comes first; a report it objects to is judged no further. `model_id` is the judge's own model, asked for what the decision model is not sure is met, and for the reason. **Choose another than the workers' own**, which tends to miss its own mistakes. Without one the decision model judges alone: it gives no reasons, and what it is unsure of is not accepted.

Give it to a `Cascade` as its `check`. To judge a report outside a run, `await judge.judge(Checked(...))`.

#### `Judge.judge(self, answer: 'Any', *, decider: 'Any' = None, meter: 'Any' = None) -> 'Judgement'`

`answer` (a `Checked`) judged. `meter` holds its calls to a run's budget, and `decider` is the run's own.

### `Judgement(findings: 'tuple[Finding, ...]', model_calls: 'int' = 0, cost_usd: 'float' = 0.0, calls_without_cost: 'int' = 0) -> None`

A report judged: each criterion's finding, and what judging it cost.

### `Finding(criterion: 'str', met: 'bool | None', why: 'str' = '', by: 'str' = 'code') -> None`

What was found of one criterion.

### `Called(name: 'str', arguments: 'Mapping[str, Any]', result: 'str | None', error: 'bool' = False) -> None`

One tool call of the worker's, and what came back: the evidence a report is judged by.

### `SandboxProfile(name: 'str', provider: 'str' = 'modal', dockerfile: 'str | None' = None, python_packages: 'tuple[str, ...]' = (), cpu: 'float' = 1.0, memory_mb: 'int' = 1024, gpu: 'str | None' = None, network: "Literal['blocked'] | tuple[str, ...]" = 'blocked', timeout_s: 'int' = 600, idle_timeout_s: 'int' = 120, program_timeout_s: 'int' = 120, keep_across_pause: 'bool' = False, outputs: 'HostCopy | BucketMount | None' = None) -> None`

Everything about where code runs. Registered by name; a worker names only the profile.

### `HostCopy(store: 'str', prefix: 'str' = '') -> None`

Outputs copied out by the harness to a registered `OutputStore`, under `prefix/<run>/<worker>/`.

### `BucketMount(bucket: 'str', secret: 'str', endpoint_url: 'str | None' = None, key_prefix: 'str' = '', read_only: 'bool' = False) -> None`

A bucket mounted at `/outputs`, through the provider (S3, or GCS's S3-compatible endpoint with HMAC keys).

`secret` names a provider secret the product made (from its own `.env`), holding a key scoped to `key_prefix`.

### `ProviderCapabilities(gpu: 'bool', snapshot: 'bool', bucket_mount: 'bool') -> None`

What a provider can give a profile.

### `SandboxRun(exit_code: 'int', stdout: 'str', stderr: 'str', timed_out: 'bool' = False) -> None`

One command's result.

### `SnapshotGone`

The provider no longer has the snapshot a sandbox was to start from: it keeps one for a time, or it was removed.

### `WorkerReport(*, status: str, need: str = '') -> None`

What every worker carries, whatever else it returns.

**Structured, because the orchestrator chains it.** `status` lets a program branch; `need` is how a worker says it cannot finish without a person, since it has no way to ask.

### `ConfirmTheView()`

Stop the run when the subject has moved, and let a person say which one they meant.

#### `ConfirmTheView.before_agent(self, state, runtime) -> 'dict[str, Any] | None'`

Logic to run before the agent execution starts.

Args: state: The current agent state. runtime: The runtime context.

Returns: Agent state updates to apply before agent execution.

### `RunEvent(name: 'str', data: 'dict[str, Any]', namespace: 'str' = '') -> None`

One thing worth telling the client about.

`name` is the event type the client routes on; `namespace` says which agent produced it, joined with `|` so it survives an SSE field without needing JSON.

### `ModelTooSlow`

A model call passed a wall-clock ceiling. **Never raised directly** -- one of the two below is.

There are two ceilings with OPPOSITE retry semantics, and they had one exception type between them at first. That cost one worker in a live run SEVEN identical dispatches: the whole-turn breach escaped the worker, arrived at the parent as a failed `task` tool call, and `ToolRetryMiddleware(retry_on=TRANSIENT)` re-ran the worker's entire job. Catch this base when you mean "some deadline fired"; never put it in a retry set.

### `ModelAttemptTooSlow`

ONE attempt at a model call ran long. **Transient by construction.**

It is raised inside the retry middleware and handled there: the attempt is abandoned and another is made. Measured, that is usually faster than waiting -- median 4.6s, p90 14.0s, one call at 124s in the same run. It never escapes the agent, so no enclosing retry layer ever sees it.

### `ModelTurnTooSlow`

A whole model turn passed its ceiling, retries included. **Terminal by construction.**

**Deliberately NOT in `TRANSIENT`, and that is the whole point of the split.** This one escapes the agent: to a parent it looks like a failed `task` tool call, and a retry there does not re-try a model call -- it re-runs the worker's entire job, repeating every tool call and every token it already spent. A ceiling that gets retried is not a ceiling.

**Not recoverable either**, so it is not in the allow-list `message_for` reads: a model told "you were too slow" would try again, inside the very turn that was too slow.

### `Rule(id: 'str', applies_to: 'tuple[Tier, ...]', instruction: 'str', criterion: 'str', detect: 'Callable[[dict[str, Any]], str | None] | None' = None, carried_by: 'tuple[str, ...]' = (), observed: 'str' = '', evidence: 'tuple[str, ...]' = <factory>) -> None`

One thing we tell a model not to do, and the way we find out whether it did.

`instruction` is rendered into the prompt; `criterion` is rendered into the rubric a grader is given. They are deliberately different sentences for different readers -- the model is told what to do, the grader is asked what happened -- and keeping both on one object is what stops them drifting apart.

### `DecisionPoint(id: 'str', question: 'str', made_by: 'str', options: 'tuple[str, ...]', observed: 'bool' = False, why_not: 'str' = '', blocked_on: 'str' = '') -> None`

One place the system chooses, and what it is choosing between.

`observed` is the honest half: a point declared here without an observation is a decision we know is being taken and still cannot see. Naming it costs nothing and keeps the gap countable, which is the opposite of how six of these came to be invisible.

### `WhatTheRunDecided(runs: 'dict[str, DecisionLedger]' = <factory>, points: 'tuple[Any, ...]' = ()) -> None`

One ledger per run, and one object that holds them all.

Keyed by `run_key` -- the same definition of *a run* the call record already uses (`seen.py`), so a re-dispatch means "again in this run" and can never mean "somebody else asked the same thing". A second notion of run identity is a second thing to get wrong.

#### `WhatTheRunDecided.of(self, key: 'str') -> 'DecisionLedger'`

_(no docstring)_

### `RecordTheDecisions(ledger: 'WhatTheRunDecided', *, tier: 'str', is_worker: 'bool' = False, dispatched_by: 'str | None' = None, framings: 'tuple[str, ...]' = (), read_framing: 'Any' = None) -> 'None'`

Write this tier's decisions into the run's ledger, changing nothing else.

Attached per tier, because attribution is the point: *"an alarm that cannot name its cause is one we will learn to ignore"*.

#### `RecordTheDecisions.under(self, tier: 'str') -> "'RecordTheDecisions'"`

This recorder for the worker `tier`: a pattern's member is dispatched, and reports, as its worker.

#### `RecordTheDecisions.wrap_tool_call(self, request, handler)`

Intercept tool execution for retries, monitoring, or modification.

Async version is `awrap_tool_call`

Multiple middleware compose automatically (first defined = outermost).

Exceptions propagate unless `handle_tool_errors` is configured on `ToolNode`.

Args: request: Tool call request with call `dict`, `BaseTool`, state, and runtime.

Access state via `request.state` and runtime via `request.runtime`. handler: `Callable` to execute the tool (can be called multiple times).

Returns: `ToolMessage` or `Command` (the final result).

The handler `Callable` can be invoked multiple times for retry logic.

Each call to handler is independent and stateless.

Examples: !!! example "Modify request before execution"

```python def wrap_tool_call(self, request, handler): modified_call = { **request.tool_call, "args": { **request.tool_call["args"], "value": request.tool_call["args"]["value"] * 2, }, } request = request.override(tool_call=modified_call) return handler(request) ```

!!! example "Retry on error (call handler multiple times)"

```python def wrap_tool_call(self, request, handler): for attempt in range(3): try: result = handler(request) if is_valid(result): return result except Exception: if attempt == 2: raise return result ```

!!! example "Conditional retry based on response"

```python def wrap_tool_call(self, request, handler): for attempt in range(3): result = handler(request) if isinstance(result, ToolMessage) and result.status != "error": return result if attempt < 2: continue return result ```

#### `RecordTheDecisions.awrap_tool_call(self, request, handler)`

Intercept and control async tool execution via handler callback.

The handler callback executes the tool call and returns a `ToolMessage` or `Command`. Middleware can call the handler multiple times for retry logic, skip calling it to short-circuit, or modify the request/response. Multiple middleware compose with first in list as outermost layer.

Args: request: Tool call request with call `dict`, `BaseTool`, state, and runtime.

Access state via `request.state` and runtime via `request.runtime`. handler: Async callable to execute the tool and returns `ToolMessage` or `Command`.

Call this to execute the tool.

Can be called multiple times for retry logic.

Can skip calling it to short-circuit.

Returns: `ToolMessage` or `Command` (the final result).

The handler `Callable` can be invoked multiple times for retry logic.

Each call to handler is independent and stateless.

Examples: !!! example "Async retry on error"

```python async def awrap_tool_call(self, request, handler): for attempt in range(3): try: result = await handler(request) if is_valid(result): return result except Exception: if attempt == 2: raise return result ```

```python async def awrap_tool_call(self, request, handler): if cached := await get_cache_async(request): return ToolMessage(content=cached, tool_call_id=request.tool_call["id"]) result = await handler(request) await save_cache_async(request, result) return result ```

#### `RecordTheDecisions.wrap_model_call(self, request, handler)`

Intercept and control model execution via handler callback.

Async version is `awrap_model_call`

The handler callback executes the model request and returns a `ModelResponse`. Middleware can call the handler multiple times for retry logic, skip calling it to short-circuit, or modify the request/response. Multiple middleware compose with first in list as outermost layer.

Args: request: Model request to execute (includes state and runtime). handler: Callback that executes the model request and returns `ModelResponse`.

Call this to execute the model.

Can be called multiple times for retry logic.

Can skip calling it to short-circuit.

Returns: The model call result.

Examples: !!! example "Retry on error"

```python def wrap_model_call(self, request, handler): for attempt in range(3): try: return handler(request) except Exception: if attempt == 2: raise ```

!!! example "Rewrite response"

```python def wrap_model_call(self, request, handler): response = handler(request) ai_msg = response.result[0] return ModelResponse( result=[AIMessage(content=f"[{ai_msg.content}]")], structured_response=response.structured_response, ) ```

!!! example "Error to fallback"

```python def wrap_model_call(self, request, handler): try: return handler(request) except Exception: return ModelResponse(result=[AIMessage(content="Service unavailable")]) ```

!!! example "Cache/short-circuit"

```python def wrap_model_call(self, request, handler): if cached := get_cache(request): return cached # Short-circuit with cached result response = handler(request) save_cache(request, response) return response ```

!!! example "Simple `AIMessage` return (converted automatically)"

```python def wrap_model_call(self, request, handler): response = handler(request) # Can return AIMessage directly for simple cases return AIMessage(content="Simplified response") ```

#### `RecordTheDecisions.awrap_model_call(self, request, handler)`

Intercept and control async model execution via handler callback.

The handler callback executes the model request and returns a `ModelResponse`.

Middleware can call the handler multiple times for retry logic, skip calling it to short-circuit, or modify the request/response. Multiple middleware compose with first in list as outermost layer.

Args: request: Model request to execute (includes state and runtime). handler: Async callback that executes the model request and returns `ModelResponse`.

Call this to execute the model.

Can be called multiple times for retry logic.

Can skip calling it to short-circuit.

Returns: The model call result.

Examples: !!! example "Retry on error"

```python async def awrap_model_call(self, request, handler): for attempt in range(3): try: return await handler(request) except Exception: if attempt == 2: raise ```

### `WhatTheRunSpent(runs: 'dict[str, RunSpend]' = <factory>) -> None`

One tally per run, and one object that holds them all: passed to `build_chat_agent(spent=)` to be read, as the decision ledger is. Keyed by `run_key`, so `spent.of(thread_for(context, run.run_id))` is a run's.

#### `WhatTheRunSpent.of(self, key: 'str') -> 'RunSpend'`

_(no docstring)_

### `RunSpend(tiers: 'dict[str, TierSpend]' = <factory>, asked: 'int' = 0, question_began: 'tuple[int, int]' = (0, 0), patterns: 'list[Any]' = <factory>, snapshots: 'dict[str, str]' = <factory>) -> None`

One run's spend, by tier name: `chat-manager`, `orchestrator`, or a worker's own name (`worker/member` for each member of a worker with a pattern).

#### `RunSpend.of(self, tier: 'str') -> 'TierSpend'`

_(no docstring)_

#### `RunSpend.this_question(self) -> 'tuple[int, int]'`

The model and tool calls since the person's latest message: what the budget holds each tier to.

### `TierSpend(invocations: 'int' = 0, model_calls: 'int' = 0, tool_calls: 'int' = 0, input_tokens: 'int' = 0, output_tokens: 'int' = 0, sandbox_seconds: 'float' = 0.0, stopped_by_budget: 'bool' = False, dispatched: 'list[str]' = <factory>, refused: 'list[str]' = <factory>) -> None`

What one tier spent in one run, every invocation of it together.

### `WhatTheRunCalled(tiers: 'dict[str, dict[str, RunRecord]]' = <factory>) -> None`

Every tier's and every worker's call record, held by the product so a resumed run keeps them.

**Passed as `build_chat_agent(seen=)`, beside `ledger=` and `spent=`.** Built inside the agent, the record lived as long as the agent object, so a product that builds a fresh agent to resume (as one must, to find the paused thread through a durable checkpointer) resumed with none, and a call the paused half made ran again. Held in this process only, as the ledger and the tally are.

**Kept apart, as before**: `tiers` maps a tier's or a worker's name to its own records by run, so a tier is still served from its own calls, and the filesystem signpost still reads the asking tier's last one.

#### `WhatTheRunCalled.keep(self, tier: 'str', seen: 'WhatTheRunHasSeen') -> 'None'`

`seen` holds `tier`'s records from here on: the ones kept so far, or its own when there are none.

#### `WhatTheRunCalled.keep_the_workers(self, spec: 'dict[str, Any]') -> 'dict[str, Any]'`

A worker's spec, its record held here under its name: the worker's factory is the product's, so the record its `worker_spec` made is taken in after it, as the builders add grading and the budget.

### `FileTrajectories(folder: 'str | Path') -> 'None'`

A `TrajectoryStore` in a folder, for one server or several that share a disk.

A run is `<folder>/<scope>/@runs/<run id>/events.atif-e.jsonl`, an ATIF v2.0 events file, with its images and long texts under `blobs/` beside it. Only the owner may read them.

#### `FileTrajectories.folder(self, scope: 'tuple[str, ...]', run_id: 'str | None' = None) -> 'Path'`

The folder of a run, or of a scope.

#### `FileTrajectories.read(self, scope: 'tuple[str, ...]', run_id: 'str') -> 'Iterator[dict[str, Any]]'`

_(no docstring)_

#### `FileTrajectories.append(self, scope: 'tuple[str, ...]', run_id: 'str', record: 'dict[str, Any]') -> 'None'`

_(no docstring)_

#### `FileTrajectories.keep(self, scope: 'tuple[str, ...]', run_id: 'str', digest: 'str', data: 'bytes') -> 'str'`

_(no docstring)_

#### `FileTrajectories.kept(self, scope: 'tuple[str, ...]', run_id: 'str', digest: 'str') -> 'bytes'`

_(no docstring)_

#### `FileTrajectories.flush(self, scope: 'tuple[str, ...]', run_id: 'str') -> 'None'`

Nothing to do: a record is in its file when `append` returns.

#### `FileTrajectories.judged(self, scope: 'tuple[str, ...]', *, passed: 'bool', limit: 'int') -> 'list[tuple[tuple[str, ...], str]]'`

Reads the runs' files, newest first, until it has enough: for a great many, `PostgresTrajectories`.

#### `FileTrajectories.delete(self, scope: 'tuple[str, ...]', run_id: 'str | None' = None) -> 'None'`

_(no docstring)_

### `PostgresTrajectories(url: 'str', *, schema: 'str' = 'rag_wright_trajectories', blobs: 'TrajectoryStore | None' = None, batch_s: 'float' = 0.25, give_up_s: 'float' = 30.0) -> 'None'`

A `TrajectoryStore` in PostgreSQL (the `rag-wright[postgres]` extra), shared by every server that names it.

`url` is a libpq connection string for an ordinary role that may read and write the tables of `schema`. `blobs` is another store for the images and long texts, such as `FileTrajectories` or a product's own over object storage; with none they are in the database.

#### `PostgresTrajectories.setup(self, *, role: 'str | None' = None) -> 'None'`

Create the schema and its tables, if they are not there, and give `role`, the one the product connects as, what it needs of them. Run it when deploying, on a store whose `url` names a role that may create a schema.

#### `PostgresTrajectories.read(self, scope: 'tuple[str, ...]', run_id: 'str') -> 'list[dict[str, Any]]'`

_(no docstring)_

#### `PostgresTrajectories.append(self, scope: 'tuple[str, ...]', run_id: 'str', record: 'dict[str, Any]') -> 'None'`

_(no docstring)_

#### `PostgresTrajectories.keep(self, scope: 'tuple[str, ...]', run_id: 'str', digest: 'str', data: 'bytes') -> 'str'`

_(no docstring)_

#### `PostgresTrajectories.kept(self, scope: 'tuple[str, ...]', run_id: 'str', digest: 'str') -> 'bytes'`

_(no docstring)_

#### `PostgresTrajectories.flush(self, scope: 'tuple[str, ...]', run_id: 'str') -> 'None'`

_(no docstring)_

#### `PostgresTrajectories.delete(self, scope: 'tuple[str, ...]', run_id: 'str | None' = None) -> 'None'`

_(no docstring)_

#### `PostgresTrajectories.runs(self, scope: 'tuple[str, ...]', *, status: 'str | None' = None, model: 'str | None' = None, text: 'str | None' = None, passed: 'bool | None' = None, since: 'datetime | None' = None, until: 'datetime | None' = None, limit: 'int' = 100) -> 'list[RunSummary]'`

The runs of `scope` and of the narrower scopes in it, newest first, that are all of what is asked: how they ended, a model they used, whether they were judged to have `passed`, when they started (from `since`, before `until`), and words said or used in one step of them (`text`, as a web search is written: `washed linen`, `"exact words"`, `-not`).

#### `PostgresTrajectories.judged(self, scope: 'tuple[str, ...]', *, passed: 'bool', limit: 'int') -> 'list[_Run]'`

_(no docstring)_

### `RunSummary(scope: 'tuple[str, ...]', run_id: 'str', agent: 'str | None', status: 'str | None', error: 'str | None', started: 'datetime', updated: 'datetime', models: 'list[str]', model_calls: 'int', tool_calls: 'int', errors: 'int', input_tokens: 'int', output_tokens: 'int', cost_usd: 'float', cross_tenant_use: 'bool', passed: 'bool | None') -> None`

What one run came to. Counts and cost are of the whole run, its workers and nested agents included.

### `RunVerdict(passed: 'bool | None', by: 'str', score: 'float | None' = None, why: 'str' = '', given: 'datetime' = <factory>, turn: 'int | None' = None) -> None`

One judgement of a finished run: whether it `passed`, a `score` on the judge's own scale, or both.

### `JudgedTurn(scope: 'tuple[str, ...]', run_id: 'str', turn: 'int', request: 'str', earlier: 'tuple[tuple[str, str], ...]', asked: 'tuple[tuple[str, str], ...]', answer: 'str', verdict: 'RunVerdict', cross_tenant_use: 'bool', repeats: 'tuple[str, ...]' = ()) -> None`

One turn of a run, with the last verdict on it.

### `NoAnswer`

A case's run ended without an answer to score.

### `RunStopped`

It was cut off: by its own budget or cap, or by the eval's spending cap.

### `RunPaused`

It asked a person something the case has no answer to.

### `ToolRefused`

It called a tool the eval may not run.

### `RecordTheContext(sink: 'dict[str, Any]', label: 'str') -> 'None'`

Capture the system prompt and every message an agent sees, and what it said, on every turn, into `sink`.

#### `RecordTheContext.wrap_model_call(self, request, handler)`

Intercept and control model execution via handler callback.

Async version is `awrap_model_call`

The handler callback executes the model request and returns a `ModelResponse`. Middleware can call the handler multiple times for retry logic, skip calling it to short-circuit, or modify the request/response. Multiple middleware compose with first in list as outermost layer.

Args: request: Model request to execute (includes state and runtime). handler: Callback that executes the model request and returns `ModelResponse`.

Call this to execute the model.

Can be called multiple times for retry logic.

Can skip calling it to short-circuit.

Returns: The model call result.

Examples: !!! example "Retry on error"

```python def wrap_model_call(self, request, handler): for attempt in range(3): try: return handler(request) except Exception: if attempt == 2: raise ```

!!! example "Rewrite response"

```python def wrap_model_call(self, request, handler): response = handler(request) ai_msg = response.result[0] return ModelResponse( result=[AIMessage(content=f"[{ai_msg.content}]")], structured_response=response.structured_response, ) ```

!!! example "Error to fallback"

```python def wrap_model_call(self, request, handler): try: return handler(request) except Exception: return ModelResponse(result=[AIMessage(content="Service unavailable")]) ```

!!! example "Cache/short-circuit"

```python def wrap_model_call(self, request, handler): if cached := get_cache(request): return cached # Short-circuit with cached result response = handler(request) save_cache(request, response) return response ```

!!! example "Simple `AIMessage` return (converted automatically)"

```python def wrap_model_call(self, request, handler): response = handler(request) # Can return AIMessage directly for simple cases return AIMessage(content="Simplified response") ```

#### `RecordTheContext.awrap_model_call(self, request, handler)`

Intercept and control async model execution via handler callback.

The handler callback executes the model request and returns a `ModelResponse`.

Middleware can call the handler multiple times for retry logic, skip calling it to short-circuit, or modify the request/response. Multiple middleware compose with first in list as outermost layer.

Args: request: Model request to execute (includes state and runtime). handler: Async callback that executes the model request and returns `ModelResponse`.

Call this to execute the model.

Can be called multiple times for retry logic.

Can skip calling it to short-circuit.

Returns: The model call result.

Examples: !!! example "Retry on error"

```python async def awrap_model_call(self, request, handler): for attempt in range(3): try: return await handler(request) except Exception: if attempt == 2: raise ```

### `Grading(on_evaluation: 'Callable[[dict[str, Any]], Any]', model: 'Any' = None, threshold: 'float' = 0.8, on_recording: 'Callable[[dict[str, Any]], Any] | None' = None, rules_per_call: 'int | None' = None) -> None`

A product's request that a run be graded against its definition's rules. Opt-in, per run.

Passed to `build_chat_agent` (or `build_orchestrator`), it records and grades every tier the definition has a rule for -- the chat-manager, the orchestrator and each worker -- and hands each verdict to `on_evaluation`, tagged with `tier` (`chat-manager`, `orchestrator`, or the worker's name) and `model`, the model id that tier ran on (a worker's own `model_id`, else the product's). A tier with no rule of its own is not graded, so no grader call judges nothing. `model`, when given, is the grader's model; otherwise the grader uses the product's configured one (`definition.model_id_for`), whichever model the graded tier ran on.

**Graded by the decision model first**: a rule with a detector is settled in code, and a judgement rule is asked of the decision model, one yes/no per part of its criterion (parts separated by `;`), `rules_per_call` rules to a call, the calls made together. The LLM grader judges only the rules the decision model left unsettled (a part's answer below `threshold`, or the decision model unavailable). Each criterion says which settled it, `graded_by`: `code`, `decision_model` or `llm`; the verdict's own `graded_by` is the costliest of them.

### `GradeThisTier(tier: 'Tier', recording: 'dict[str, Any]', settings: 'Any', *, model: 'Any' = None, on_evaluation: 'Any' = None, consulted: 'list[dict[str, Any]] | None' = None, deadline: 'float' = 120.0, attempt: 'float' = 25.0, retry_on: 'tuple[type[BaseException], ...]' = (), model_id: 'str | None' = None, rules: 'tuple[Any, ...]' = (), decider: 'Any' = None, threshold: 'float' = 0.8, on_recording: 'Any' = None, rules_per_call: 'int | None' = None) -> 'None'`

Grade one tier against ITS OWN rules, holding the rubric rather than storing it.

**No graph state, and that is the design rather than an omission.** The rubric is a constant of this instance. It is never written to a channel, so a subagent cannot carry its rubric up to its parent (which once scored an orchestrator `satisfied` against `one-dispatch-per-worker` -- criteria for an agent that dispatches nobody), and two workers graded in one superstep cannot collide on it (which was a hard `INVALID_CONCURRENT_GRAPH_UPDATE` that presented as a hang).

**Grading is observation: it must never cost the run it observes.** A grader that raises, or that overruns `GRADING_DEADLINE_S`, yields a `grader_error` verdict and the run continues untouched. With no revision loop a grade changes nothing anyway, so there is no version of this where waiting longer is worth a customer's answer.

#### `GradeThisTier.aafter_agent(self, state: 'Any', runtime: 'Any') -> 'None'`

Grade this tier's run. Returns no state update, ever -- see the class.

#### `GradeThisTier.after_agent(self, state: 'Any', runtime: 'Any') -> 'None'`

**Not a no-op, and not a lie either.**

A middleware that defines only the async hook makes `invoke()` raise `NotImplementedError` from inside the agent, so this has to exist. It grades nothing: bounding a synchronous grader call from the thread making it is impossible, and an unbounded grader is what took down runs that had already produced their answer. Production drives these agents with `ainvoke`.

### `Verdict(*, result: Literal['satisfied', 'needs_revision'], explanation: str, criteria: list[rag_wright.harness.grading.CriterionVerdict]) -> None`

What the grader must return.

**The TYPE is structured; the TRANSPORT is a format we own.** This was `create_agent(response_format=Verdict)` until langchain 1.4, where a bare `response_format` resolves through `AutoStrategy` to `ToolStrategy` -- which makes the verdict an ORDINARY OPTIONAL TOOL the model may simply decline. Measured live on `a_pair`: all three graders ended normally, no call limit, no deadline, no retry, `structured_response` `None`, and three `grader_error`s on a run whose answer was correct. A model always emits text, so asking for a fenced block and parsing it removes the failure by construction rather than by configuration, and it drops the extra model call the tool strategy spends.

Parsing is lenient, validation is strict: `the_verdict_in` builds this model and pydantic rejects anything malformed, so the shape our scorers read (`evals/decomposition.py`) is unchanged.

### `Fault(nth_model_call: 'int | None' = None, tool: 'str | None' = None, delay_s: 'float' = 0.0, raises: 'type[BaseException] | None' = None, empty: 'bool' = False, truncate_to: 'int | None' = None, probability: 'float' = 1.0) -> None`

One fault, aimed at an occurrence rather than at a moment.

At most one of `nth_model_call` or `tool` addresses it; with neither it fires on every model call. The effects compose, so a call can be both delayed and emptied -- which is how a re-ask of a model that had just timed out is built.

#### `Fault.aimed_at_model(self, nth: 'int') -> 'bool'`

_(no docstring)_

#### `Fault.aimed_at_tool(self, name: 'str') -> 'bool'`

_(no docstring)_

### `InjectFaults(*faults: 'Fault', seed: 'int' = 0) -> 'None'`

Cause the named faults, and record where they fired.

**`fired` is the evidence half.** A test that only observes the outcome cannot tell "the fault landed on the second call" from "the fault landed everywhere and the second call was the one that mattered".

#### `InjectFaults.wrap_model_call(self, request: 'Any', handler: 'Any') -> 'Any'`

Intercept and control model execution via handler callback.

Async version is `awrap_model_call`

The handler callback executes the model request and returns a `ModelResponse`. Middleware can call the handler multiple times for retry logic, skip calling it to short-circuit, or modify the request/response. Multiple middleware compose with first in list as outermost layer.

Args: request: Model request to execute (includes state and runtime). handler: Callback that executes the model request and returns `ModelResponse`.

Call this to execute the model.

Can be called multiple times for retry logic.

Can skip calling it to short-circuit.

Returns: The model call result.

Examples: !!! example "Retry on error"

```python def wrap_model_call(self, request, handler): for attempt in range(3): try: return handler(request) except Exception: if attempt == 2: raise ```

!!! example "Rewrite response"

```python def wrap_model_call(self, request, handler): response = handler(request) ai_msg = response.result[0] return ModelResponse( result=[AIMessage(content=f"[{ai_msg.content}]")], structured_response=response.structured_response, ) ```

!!! example "Error to fallback"

```python def wrap_model_call(self, request, handler): try: return handler(request) except Exception: return ModelResponse(result=[AIMessage(content="Service unavailable")]) ```

!!! example "Cache/short-circuit"

```python def wrap_model_call(self, request, handler): if cached := get_cache(request): return cached # Short-circuit with cached result response = handler(request) save_cache(request, response) return response ```

!!! example "Simple `AIMessage` return (converted automatically)"

```python def wrap_model_call(self, request, handler): response = handler(request) # Can return AIMessage directly for simple cases return AIMessage(content="Simplified response") ```

#### `InjectFaults.awrap_model_call(self, request: 'Any', handler: 'Any') -> 'Any'`

Intercept and control async model execution via handler callback.

The handler callback executes the model request and returns a `ModelResponse`.

Middleware can call the handler multiple times for retry logic, skip calling it to short-circuit, or modify the request/response. Multiple middleware compose with first in list as outermost layer.

Args: request: Model request to execute (includes state and runtime). handler: Async callback that executes the model request and returns `ModelResponse`.

Call this to execute the model.

Can be called multiple times for retry logic.

Can skip calling it to short-circuit.

Returns: The model call result.

Examples: !!! example "Retry on error"

```python async def awrap_model_call(self, request, handler): for attempt in range(3): try: return await handler(request) except Exception: if attempt == 2: raise ```

#### `InjectFaults.wrap_tool_call(self, request: 'Any', handler: 'Any') -> 'Any'`

Intercept tool execution for retries, monitoring, or modification.

Async version is `awrap_tool_call`

Multiple middleware compose automatically (first defined = outermost).

Exceptions propagate unless `handle_tool_errors` is configured on `ToolNode`.

Args: request: Tool call request with call `dict`, `BaseTool`, state, and runtime.

Access state via `request.state` and runtime via `request.runtime`. handler: `Callable` to execute the tool (can be called multiple times).

Returns: `ToolMessage` or `Command` (the final result).

The handler `Callable` can be invoked multiple times for retry logic.

Each call to handler is independent and stateless.

Examples: !!! example "Modify request before execution"

```python def wrap_tool_call(self, request, handler): modified_call = { **request.tool_call, "args": { **request.tool_call["args"], "value": request.tool_call["args"]["value"] * 2, }, } request = request.override(tool_call=modified_call) return handler(request) ```

!!! example "Retry on error (call handler multiple times)"

```python def wrap_tool_call(self, request, handler): for attempt in range(3): try: result = handler(request) if is_valid(result): return result except Exception: if attempt == 2: raise return result ```

!!! example "Conditional retry based on response"

```python def wrap_tool_call(self, request, handler): for attempt in range(3): result = handler(request) if isinstance(result, ToolMessage) and result.status != "error": return result if attempt < 2: continue return result ```

#### `InjectFaults.awrap_tool_call(self, request: 'Any', handler: 'Any') -> 'Any'`

Intercept and control async tool execution via handler callback.

The handler callback executes the tool call and returns a `ToolMessage` or `Command`. Middleware can call the handler multiple times for retry logic, skip calling it to short-circuit, or modify the request/response. Multiple middleware compose with first in list as outermost layer.

Args: request: Tool call request with call `dict`, `BaseTool`, state, and runtime.

Access state via `request.state` and runtime via `request.runtime`. handler: Async callable to execute the tool and returns `ToolMessage` or `Command`.

Call this to execute the tool.

Can be called multiple times for retry logic.

Can skip calling it to short-circuit.

Returns: `ToolMessage` or `Command` (the final result).

The handler `Callable` can be invoked multiple times for retry logic.

Each call to handler is independent and stateless.

Examples: !!! example "Async retry on error"

```python async def awrap_tool_call(self, request, handler): for attempt in range(3): try: result = await handler(request) if is_valid(result): return result except Exception: if attempt == 2: raise return result ```

```python async def awrap_tool_call(self, request, handler): if cached := await get_cache_async(request): return ToolMessage(content=cached, tool_call_id=request.tool_call["id"]) result = await handler(request) await save_cache_async(request, result) return result ```

### `WhatWillRun(orchestrator: 'str', workers: 'tuple[str, ...]') -> None`

The tiers a run would construct, given the module state installed right now.

## Hook protocols

Callables you pass to the engine; any function with this signature conforms.

### `ToolSurface: (**kwargs)`

What a product offers an agent run, and the two things the substrate asks about it.

### `RunScope: (**kwargs)`

The only thing the substrate needs to know about a run's tenancy.

A product's own context type satisfies this by having the two members; it keeps whatever else it wants (typed ids, a user id, its own construction rule).

### `RunRegistry: (**kwargs)`

Where liveness is kept. Keys are opaque strings (a run's thread).

### `SandboxSession: (**kwargs)`

Base class for protocol classes.

Protocol classes are defined as::

class Proto(Protocol): def meth(self) -> int: ...

Such classes are primarily used with static type checkers that recognize structural subtyping (static duck-typing).

For example::

class C: def meth(self) -> int: return 0

def func(x: Proto) -> int: return x.meth()

func(C()) # Passes static type check

See PEP 544 for details. Protocol classes decorated with @typing.runtime_checkable act as simple-minded runtime protocols that check only the presence of given attributes, ignoring their type signatures. Protocol classes can be generic, they are defined as::

class GenProto[T](Protocol): def meth(self) -> T: ...

### `SandboxBackend: (**kwargs)`

A provider: starts a sandbox for a profile, tagged, optionally from a snapshot (`SnapshotGone` when it no longer has that one).

### `OutputStore: (**kwargs)`

The product's store for what programs produce: `put` returns where the bytes now are.

### `TrajectoryStore: (**kwargs)`

Where runs' ATIF records are kept, each run's under its `scope` and run id. Called from worker threads and from the run's own, one call at a time for a run. An error ends the recording and not the run. `check_trajectory_store` checks the rules.

## Type aliases

## Constants

### `NESTED_AGENT`

str(object='') -> str str(bytes_or_buffer[, encoding[, errors]]) -> str

Create a new string object from the given object. If encoding or errors is specified, then the object must expose a data buffer that will be decoded using the given encoding and error handler. Otherwise, returns the result of object.__str__() (if defined) or repr(object). encoding defaults to sys.getdefaultencoding(). errors defaults to 'strict'.

### `ENTRIES`

dict() -> new empty dictionary dict(mapping) -> new dictionary initialized from a mapping object's (key, value) pairs dict(iterable) -> new dictionary initialized as if via: d = {} for k, v in iterable: d[k] = v dict(**kwargs) -> new dictionary initialized with the name=value pairs in the keyword argument list. For example: dict(one=1, two=2)

### `RUNNING`

str(object='') -> str str(bytes_or_buffer[, encoding[, errors]]) -> str

Create a new string object from the given object. If encoding or errors is specified, then the object must expose a data buffer that will be decoded using the given encoding and error handler. Otherwise, returns the result of object.__str__() (if defined) or repr(object). encoding defaults to sys.getdefaultencoding(). errors defaults to 'strict'.

### `DEFAULT_CLIENT_REDIRECTS`

Built-in immutable sequence.

If no argument is given, the constructor returns an empty tuple. If iterable is specified the tuple is initialized from iterable's items.

If the argument is a tuple, the return value is the same object.

### `CHAT_MANAGER_PROMPT`

str(object='') -> str str(bytes_or_buffer[, encoding[, errors]]) -> str

Create a new string object from the given object. If encoding or errors is specified, then the object must expose a data buffer that will be decoded using the given encoding and error handler. Otherwise, returns the result of object.__str__() (if defined) or repr(object). encoding defaults to sys.getdefaultencoding(). errors defaults to 'strict'.

### `DISPATCHES_PER_RUN`

int([x]) -> integer int(x, base=10) -> integer

Convert a number or string to an integer, or return 0 if no arguments are given. If x is a number, return x.__int__(). For floating-point numbers, this truncates towards zero.

If x is not a number or if base is given, then x must be a string, bytes, or bytearray instance representing an integer literal in the given base. The literal can be preceded by '+' or '-' and be surrounded by whitespace. The base defaults to 10. Valid bases are 0 and 2-36. Base 0 means to interpret the base from the string as an integer literal. >>> int('0b100', base=0) 4

### `CANNOT_ASK`

str(object='') -> str str(bytes_or_buffer[, encoding[, errors]]) -> str

Create a new string object from the given object. If encoding or errors is specified, then the object must expose a data buffer that will be decoded using the given encoding and error handler. Otherwise, returns the result of object.__str__() (if defined) or repr(object). encoding defaults to sys.getdefaultencoding(). errors defaults to 'strict'.

### `DO_WHAT_WAS_ASKED`

str(object='') -> str str(bytes_or_buffer[, encoding[, errors]]) -> str

Create a new string object from the given object. If encoding or errors is specified, then the object must expose a data buffer that will be decoded using the given encoding and error handler. Otherwise, returns the result of object.__str__() (if defined) or repr(object). encoding defaults to sys.getdefaultencoding(). errors defaults to 'strict'.

### `ANY_WORKER`

str(object='') -> str str(bytes_or_buffer[, encoding[, errors]]) -> str

Create a new string object from the given object. If encoding or errors is specified, then the object must expose a data buffer that will be decoded using the given encoding and error handler. Otherwise, returns the result of object.__str__() (if defined) or repr(object). encoding defaults to sys.getdefaultencoding(). errors defaults to 'strict'.

### `ORCHESTRATING_PATH`

str(object='') -> str str(bytes_or_buffer[, encoding[, errors]]) -> str

Create a new string object from the given object. If encoding or errors is specified, then the object must expose a data buffer that will be decoded using the given encoding and error handler. Otherwise, returns the result of object.__str__() (if defined) or repr(object). encoding defaults to sys.getdefaultencoding(). errors defaults to 'strict'.

### `GRADER_ERROR`

str(object='') -> str str(bytes_or_buffer[, encoding[, errors]]) -> str

Create a new string object from the given object. If encoding or errors is specified, then the object must expose a data buffer that will be decoded using the given encoding and error handler. Otherwise, returns the result of object.__str__() (if defined) or repr(object). encoding defaults to sys.getdefaultencoding(). errors defaults to 'strict'.

### `STUB_ORCHESTRATOR_REPLY`

str(object='') -> str str(bytes_or_buffer[, encoding[, errors]]) -> str

Create a new string object from the given object. If encoding or errors is specified, then the object must expose a data buffer that will be decoded using the given encoding and error handler. Otherwise, returns the result of object.__str__() (if defined) or repr(object). encoding defaults to sys.getdefaultencoding(). errors defaults to 'strict'.

## Functions

### `validate_scope(context: 'Any') -> 'None'`

Refuse a scope the substrate cannot key or bound. Raises `ValueError`.

Called where a run begins rather than where a namespace is built: a bad scope should fail the run, not the first memory write, which is far from the cause.

### `start_run(agent: 'Any', context: 'RunScope', *, message: 'str', continuation: 'Any' = None, skills: 'dict[str, str] | None' = None, earlier: 'Sequence[tuple[str, str]]' = (), run_id: 'str | None' = None, settings: 'Any' = None, accounting: 'Any' = None) -> 'RunResult'`

Begin a run under `context`, and supply it to every invocation.

The caller passes who is asking, what they asked, and the scope it runs under. **That scope is the PRODUCT's to derive** (engine ADR-0139): the substrate must not know what authenticated this run, so it takes the resolved scope rather than three identity rows it would have to re-read.

**The obligation to bind the context per invocation therefore moves to the caller, and is not weaker for it**: the context must come from the authenticated session of THIS request, never from one remembered across requests. On a route that is structural -- the tenant is a per-request dependency and the product's own construction rule runs in the handler body -- which is why the door is still impossible to forget rather than merely documented.

A `run_id` is minted when the caller has none, so a run is addressable from the moment it exists rather than from whenever somebody remembers to name it.

**Tracing and accounting attach HERE, for the same reason the context does**: this is the only door, so it is the only place that cannot be forgotten. `settings=None` leaves both off and `accounting=None` is a no-op — the precedent `recording_usage` set, because accounting must never be the reason a user's work does not happen.

**`continuation` must already be RESOLVED.** It is typed `Any` only because the harness must not import its own models into this module's signature dance; `render_continuation` refuses anything but a `ResolvedContinuation` by name, so a caller that skipped the workspace check gets `UnresolvedContinuation` here rather than a prompt full of the browser's claims.

### `resume_run(agent: 'Any', context: 'RunScope', *, answer: 'Any', run_id: 'str', settings: 'Any' = None, accounting: 'Any' = None) -> 'RunResult'`

Answer a run that paused for a person, and re-supply its context.

**This is the invocation that goes wrong.** A resume is a second `invoke`, and the context does not survive from the first -- so it must be supplied again here, exactly as `start_run` supplies it.

**The caller owes a FRESHLY RESOLVED context, and this is the call where that matters most.** A resume can arrive long after the run paused; re-reading the session rather than reusing the paused run's tenancy is what makes a withdrawn membership or a suspended customer end access AT THE RESUME rather than at some expiry -- the same property `get_tenant` buys on the request path. Passing a context stored alongside the paused run would read as working and quietly lose it.

### `stream_run(agent: 'Any', context: 'RunScope', *, message: 'str', continuation: 'Any' = None, skills: 'dict[str, str] | None' = None, earlier: 'Sequence[tuple[str, str]]' = (), run_id: 'str | None' = None, settings: 'Any' = None, accounting: 'Any' = None) -> 'AsyncIterator[tuple[str, Any, str, Any]]'`

Begin a run and yield `(run_id, namespace, mode, chunk)` as it happens.

**The streaming sibling of `start_run`, and it carries the same guarantees** — the context, the trace and both ledgers — because they attach here rather than at the call site. A surface that streamed through `agent.astream` directly would lose all three and look like it worked.

`subgraphs=True` is what makes a subagent's output distinguishable from the main agent's; without it every event arrives flat and a client's per-subagent cards have nothing to index on. Two stream modes are requested, so langgraph yields **3-tuples** rather than 2 — verified, not assumed.

**`continuation` is built the same way `start_run` builds it**, through `_opening_turn`. Two doors would mean two chances to forget the view, and the streaming one is the door the product actually uses — so a continuation that only worked on `start_run` would be a feature with no users.

### `stream_resume(agent: 'Any', context: 'RunScope', *, answer: 'Any', run_id: 'str', settings: 'Any' = None, accounting: 'Any' = None) -> 'AsyncIterator[tuple[str, Any, str, Any]]'`

Answer a paused run and yield `(run_id, namespace, mode, chunk)` as it goes on.

**The streaming sibling of `resume_run`, with its guarantees**: the context re-supplied, several pending questions given the one answer each, and the trace and both ledgers attached here. A surface that showed a run's progress while it started and went dark once it was answered would hide the longer half.

### `read_run(agent: 'Any', context: 'RunScope', *, run_id: 'str') -> 'RunResult | None'`

Where a run got to, by its id alone — or `None` if it is not this scope's.

**The run is addressable, cashed:** *"the run is addressable, and its region renders from an id alone, never from in-memory state that a reload destroys."* A reload, a second tab, or a deploy all arrive here.

**`None` covers three cases deliberately** — no such run, another scope's run, and a run id that was never started. Not by comparing afterwards: the thread id is derived from the scope, so another scope's run does not resolve to a thread at all. The checkpointer itself has no tenancy and cannot be given any, so the isolation has to be in the key.

**State, not replay.** This returns where the run got to; it does not re-emit the events that got it there. A reloading client renders the state and reconnects for what follows, which is enough for obligation 1 and is measurably cheaper than storing and replaying a transcript. If the surface turns out to need replay, the checkpointer keeps the history and `alist` is where that would come from — decided then, with a real surface to measure against, rather than guessed now.

### `outcome_of(snapshot: 'Any') -> 'RunOutcome'`

What a run's stored state says became of it.

**Order matters and each branch is a measured case**, not a guess:

1. An interrupt outranks everything: a run holding a question for a person has neither failed nor finished, and calling it partial would tell the user work was lost while a question is outstanding. 2. A final answer -- an AI message with content and no tool calls left to run -- is `COMPLETE`. So is a run whose last word is a worker's report (`AgentDoor(entry="worker")`), `blocked` included: the report is the worker's answer, its `status` and `need` say what it needs, and no interrupt waits on a person. 3. Otherwise: **tool results present means `PARTIAL`** (work finished, nothing composed it), and **no tool results means `NOTHING_CAME_BACK`**.

**It reports what has finished, not whether the run is alive.** `snapshot.next` is still set after a run is cut off -- the graph would continue if resumed -- so it cannot distinguish a live run from a dead one, and nothing here pretends otherwise.

### `thread_for(context: 'RunScope', run_id: 'str') -> 'str'`

The checkpointer thread a run lives in, **keyed by its scope**.

**The checkpointer has no tenancy and cannot be given any.** `aget_tuple` keys on `thread_id` and `checkpoint_ns` alone — verified in the installed saver — so a bare run id is readable by anybody who can name it. That is exactly the hole a jobs route can have, where a UUID in a URL is the whole access control and anybody holding a job id reads its result across customers.

So the scope is part of the key rather than a comparison somebody must remember afterwards. Another scope's run id does not resolve to a thread at all, which makes "not yours" and "no such run" the same non-answer **by construction** — the non-oracle property this codebase applies to documents, jobs, workspaces, sessions and checks, arrived at structurally for once instead of by a check.

The run id stays the PUBLIC identity: it is what `usage_run.correlation_id` joins on and what a client keeps to reconnect. The thread id is ours and never leaves the process.

### `agent_tool(slug: 'str', resources: 'Any', *, name: 'str | None' = None, description: 'str | None' = None) -> 'StructuredTool'`

The agent capability `slug` as a worker's tool: its input contract in, its output contract (or degrade value) out. `resources` is what its factory is given, as `ainvoke_agent(resources=)`.

### `build_agent_mcp(door: 'AgentDoor', *, scope_for: 'Callable[[Any], RunScope]', name: 'str' = 'agent', instructions: 'str | None' = None, auth: 'Any' = None, ask_inline: 'bool' = True, tasks: 'bool' = True, view: 'bool' = False) -> 'Any'`

An MCP server over `door`. `scope_for(access_token)` gives each call's scope; `auth` is a FastMCP auth provider (none: every call gets `scope_for(None)`, for a single-tenant or local server). `ask_inline=False` returns every pause instead of asking a client that can be asked. `tasks=False` serves no tool as an MCP task. `view=True` shows `ask`, `answer` and `status` in the engine's run view on hosts that support MCP Apps (ADR-0164): where the run is, its question answered in place, and its answer.

### `build_operations_mcp(surface: 'Any', *, only: 'Any', scope_for: 'Callable[[Any], RunScope]', resources_for: 'Callable[[Any], Any]', name: 'str' = 'operations', auth: 'Any' = None, usage: 'Any' = None, paywall: 'Any' = None, pricing: 'Mapping[str, Any] | None' = None, views: 'Mapping[str, Any] | None' = None) -> 'Any'`

The product's operations `only` (names on `surface.exposed_names`) as typed MCP tools, for a caller that wants an operation itself rather than the agent.

**They are the agent's own tools.** Each request builds them with `surface.build(context, resources, only=only)` for the caller's scope, as an agent run does, so a tool is typed from its own signature, answers exactly as the agent's does, and is bound to the scope before the caller sees it: no tool has a scope parameter. `only` is required, because serving an operation to other agents is a decision (an operation that writes, reached from another agent, is a write no person of this product confirmed). Mount it beside the agent with `agent_server.mount(operations_server, namespace=...)`.

Every call is metered (ADR-0162): its `UsageRecord` goes to `usage` (a `rag_wright.api.UsageSink`) when given, and back in the result's `_meta`. With a `paywall`, the operations `pricing` names (`{tool name: Pricing}`) are charged from the caller's credits, and a `credits` tool reads the caller's balance.

`views` (`{tool name: HtmlView | PrefabView}`, ADR-0164) shows a tool's result in a view on hosts that support MCP Apps (`rag_wright.api.add_views`).

Raises `ValueError` when `only` names an operation the surface does not expose.

### `envelope(result: 'RunResult | None', *, run_id: 'str | None' = None, live: 'Live | None' = None) -> 'dict[str, Any]'`

What a caller is told about a run: its outcome (`"running"` while a call works on it), the answer when there is one, what it waits on, the tool results a run cut off after real work had finished, and the error its last attempt ended with. `result` is `None` for a run with nothing stored yet.

### `mcp_auth(config: 'McpAuth') -> 'Any'`

The FastMCP auth provider for `config`. Raises `KeyError` naming a secret's environment variable when unset.

### `build_chat_agent(context: 'RunScope', resources: 'Any', settings: 'Any', *, model: 'Any' = None, definition: 'Any', checkpointer: 'Any' = None, store: 'Any' = None, ledger: 'Any' = None, grading: 'Grading | None' = None, spent: 'WhatTheRunSpent | None' = None, seen: 'WhatTheRunCalled | None' = None) -> 'Any'`

The chat-manager for one run, holding the manifest bound to that run's scope.

**`model`, when given, is the model of every tier this builds** -- the chat-manager and the orchestrator beneath it. When it is not, each tier builds the product's configured one (`definition.model_id_for`).

**A `context_schema` is required, not conventional.** It comes from `definition.context_schema` -- the product's own context type, which the substrate never names -- and `start_run` refuses an agent without one, because an agent compiled with `context_schema=None` accepts `context=` and drops it silently.

**The checkpointer defaults to in-memory, which is a real limitation.** A run outlives the view that started it, and an in-memory saver does not outlive the process. A durable checkpointer is the caller's to pass, and re-attaching to a run by id is the requirement that forces it.

### `build_orchestrator(context: 'Any', resources: 'Any', settings: 'Any', *, model: 'Any' = None, tools: 'Any' = None, system_prompt: 'str | None' = None, extra_middleware: 'list | None' = None, definition: 'Any', checkpointer: 'Any' = None, store: 'Any' = None, ledger: 'Any' = None, grading: 'Any' = None, spent: 'Any' = None, seen: 'Any' = None, opens_the_run: 'bool' = False) -> 'Any'`

The planning tier, compiled as an agent in its own right.

**`context_schema` is declared rather than inherited.** A compiled child does receive the parent's context without declaring it — pinned in `test_harness_grounding.py` — but declaring it is what lets this be driven DIRECTLY, which the orchestration eval does and which `start_run` refuses without the schema.

`model`, `tools`, `system_prompt` and `extra_middleware` are overridable for tests and evals; **production passes none of them.** `system_prompt` and `extra_middleware` exist so an eval can run the two orchestration arms through the REAL builder rather than assembling its own agent -- an eval that builds its own would be measuring something the product does not ship.

### `agent_chat_model(settings: 'Any', model_id: 'str', *, temperature: 'float' = 0.0) -> 'Any'`

The agent's chat model, built by the engine and bounded by our clocks.

**`model_id` is a PARAMETER.** It used to be read from one product's setting name, in the substrate, so a second product's model could not be reached at all. Which profile to reason with is the product's declaration; bounding the call with our clocks is the substrate's job and is all that is left here.

**No `ProviderProfile`, and that removed a trap rather than just a dependency.** The old path handed DeepAgents a spec STRING and registered a profile to configure it. `deepagents._models.resolve_model` returns a pre-built `BaseChatModel` *unchanged* and applies its profile registry only to strings -- including, in its own words, "the OpenAI Responses API default". That default was ON, and with it on OpenRouter returns `object: "response"` and reports **no cost at all**, which is why this module carried `use_responses_api=False`. Passing an object retires the counter-measure with its cause.

**It also retires a latent bug.** The old `agent_chat_model` registered the profile under `agent_model_spec(settings)` and then resolved the `AGENT_MODEL_SPEC` constant -- so configuring a different model registered the profile under one string and asked for another, which is the exact failure the registration's own comment warned about ("a profile registered under one string while the agent asks for another ... resolves with no api_key, no base_url and no reasoning flag"). It was masked only because the setting's default equalled the constant.

### `accounted_run(settings: 'Any', *, run_id: 'str', accounting: 'Any' = None, name: 'str' = 'agent-run') -> 'AsyncIterator[None]'`

Time and trace one agent run, and hand it to `accounting` when it ends.

`accounting` is anything with `collecting()`, `record(run_id=, since=, duration_ms=)` and `trace_metadata` -- the product supplies it. `None` disables recording without disabling the run.

**`collecting()` is opened OUTSIDE the trace and the timer is started before both**, which preserves the original order: the engine work a tool causes is collected through the caller's ContextVar for the whole run, including the setup the trace does not cover.

**Opened here rather than on the route**, because a streamed response produces its body after the endpoint returns: a request-scoped dependency would be resting the ledger on when Starlette closes its exit stack. The door already owns the context and the trace; it owns this too, and every caller inherits it.

### `run_key(request: 'Any') -> 'str'`

What separates one run from another, and what must NOT separate a run from itself.

**`thread_id` first, because a run is the right scope.** `thread_for` builds it from the workspace and the run id, so it is shared by every dispatch of one run and never reaches another run or another tenant. Keying by dispatch instead was measurably too narrow: a re-dispatched worker asked four documents the same question in new words and matched nothing, because the two halves sat either side of a boundary that was guarding nothing the subject check does not already guard.

**The namespace is the fallback, and its obvious reading is wrong.** `checkpoint_ns` is hierarchical and its LAST segment is the individual tool call -- measured, not assumed: two calls in one run gave `tools:98601b2c…` and `tools:cf1dfe0e…`. So the prefix is what identifies an invocation, and an agent invoked with no thread at all falls back to that.

**`runtime.config` exists on a TOOL request and NOT on a model one** (measured on langchain 1.4.2). `ModelRequest.runtime` carries no `config` attribute at all, so every model-seam caller got `""` back -- a run identity that silently collapses every run in the process into one record. Nothing was broken by it, because both readers were tool-side; the next caller was the decision ledger, whose whole subject is "did THIS run do that twice". The same fact lives on the model side as `runtime.execution_info.thread_id`, so it is read from there rather than answered wrongly, and one definition of *a run* still serves both seams.

### `harness_tracing_on(settings: 'Any' = None) -> 'bool'`

The engine's switch: a trace level other than `off` AND real Langfuse credentials, both required.

### `scope_namespace(context: 'Any', leaf: 'str') -> 'tuple[str, ...]'`

The run's own writable memory: `scope + (leaf,)`.

### `shared_namespace(context: 'Any', leaf: 'str') -> 'tuple[str, ...] | None'`

The one wider namespace a run may promote into, or `None` when it has none.

### `thread_key(context: 'Any', run_id: 'str') -> 'str'`

The run's thread id: its scope and its run id, composed.

**Not the run id alone.** The run id is the PUBLIC identity a client keeps; the thread is ours and never leaves the process, and keying it by scope is what makes a guessed run id from another tenant resolve to nothing by construction.

### `scope_namespace_of(runtime: 'Any') -> 'tuple[str, ...]'`

The run's OWN memory: `scope + ("memories",)`.

**Read off the run's `scope`, not off named ids** (engine ADR-0139 addendum). This was two named tenancy ids plus `LEAF`, which made the substrate's context type encode one product's two-level tenancy. The narrowest part is in the key, so two runs of the same shared scope cannot see each other's notes -- the same isolation the document scope gives, applied to what the agent remembers.

### `shared_namespace_of(runtime: 'Any') -> 'tuple[str, ...]'`

The one WIDER memory a run may promote into: `shared_scope + ("memories",)`.

**Deliberately wider than the run and deliberately not the root.** A fact learned while working customer A's documents is derived from customer A's documents; there is no scope above this one that anything may be promoted into by learning.

**The substrate enforces that now, rather than trusting this function.** `validate_scope` refuses a `shared_scope` that is not a strict, non-empty prefix of `scope`, so sideways, the root and another tenant's chain are unrepresentable. A product with a one-part scope has none, and this mount is not offered to it at all.

### `worker_operations(definition: 'Any', context: 'Any') -> 'frozenset[str]'`

The operations some worker holds, derived from the workers themselves.

**It takes a real context rather than constructing one** (engine ADR-0139 addendum). Binding each worker's tools to read their names needs a context, and a product's context is its own type with its own tenancy, which the substrate cannot invent.

**The context is NOT part of the cache key, and that is the load-bearing detail.** Which operations a worker holds is a static fact about the roster; the context only supplies bindings that are built and thrown away. Keying on it would make the cache miss on every run, and deriving this uncached added ~45 seconds to the fast suite when it was measured.

### `withhold(*names: 'str') -> 'WithheldTools'`

A middleware that keeps `names` off the tier it is attached to.

### `worker_spec(name: 'str', description: 'str', prompt: 'str', tools: 'list', report: 'type', ledger: 'Any' = None, *, retry_on: 'tuple[type[BaseException], ...]' = (), message_for: 'Any' = None, signposts: 'Any' = None, repeatable: 'frozenset[str]' = frozenset(), question_argument: 'dict[str, str] | None' = None, framings: 'tuple[str, ...]' = (), carry_forward: 'Any' = None, read_framing: 'Any' = None, definition: 'Any' = None, model_id: 'str | None' = None, model_calls: 'int | None' = None, tool_calls: 'int | None' = None, same_question: 'dict[str, Any] | None' = None, code: 'Any' = None, pattern: 'Any' = None, temperature: 'float | None' = None) -> 'dict[str, Any]'`

A `SubAgent` spec, deliberately the opposite choice from the orchestrator's `CompiledSubAgent`.

A worker has no middleware and no subagents of its own, so letting the parent build it keeps one model resolution and one place that knows how a tier is compiled.

**Pass `definition=`, the product's `AgentDefinition`.** Every policy parameter after `ledger` defaults to something inert, and all of them but `signposts` are fields of that definition (`signposts` is its `prompts`). With a definition, each parameter left at its inert default is taken from it; a value passed explicitly still wins. Without one, a worker runs with no retries, no repeat suppression and no decision recording, and nothing fails to say so. With one, the product's `worker_filesystem_note` is appended to `prompt` unless the prompt already carries it.

**`model_id`, an engine model id, is this worker's model alone**: without it the worker runs the product's (`definition.model_id_for`), as every tier does. The builders make it with `agent_chat_model`, the profile seam.

**`model_calls` and `tool_calls` cap one dispatch of this worker alone**: without them it has the harness's (`errors.MODEL_CALLS_PER_INVOCATION`, `TOOL_CALLS_PER_INVOCATION`). The run's own bound is `AgentDefinition.budget`.

**`code`, a `CodeActing`, lets the worker act by writing code** (ADR-0161): `ptc` adds `eval`, a program that may call its tools; `codeact` leaves `eval` as its only way to act. It is made into an interpreter when the worker is built, after every other middleware, and only on a model whose profile allows the mode.

**`pattern` arranges the worker's attempts**: a `Route` chooses one member for each task, a `Cascade` tries a cheap one and moves up once, a `Vote` returns what most of several attempts say, a `BestOf` the one a judge marks highest. A member is this worker on another model, or a specialist returning the same report. The tier above still sees this one worker (`patterns`).

**`temperature` is this worker's alone, and 0 without it**, the most repeatable setting. Raise it for work with several good answers, or for a `Vote` of one model. What its programs ask a model (`rlm`) stays at 0.

### `register_sandbox_profile(profile: 'SandboxProfile') -> 'None'`

Register `profile`, refusing one its provider cannot run: an unknown provider, a GPU, a snapshot or a bucket mount it does not offer, or a `HostCopy` to a store nobody registered.

### `register_sandbox_backend(provider: 'str', backend: 'Any') -> 'None'`

Make `backend` the one that runs profiles naming `provider`.

### `register_output_store(name: 'str', store: 'Any') -> 'None'`

Register the product's `OutputStore` under the name `HostCopy(store=...)` gives.

### `sandbox_profile(name: 'str') -> 'SandboxProfile'`

_(no docstring)_

### `build_worker(spec: 'dict[str, Any]', settings: 'Any', *, model: 'Any' = None, model_id: 'str | None' = None, spent: 'WhatTheRunSpent | None' = None, budget: 'RunBudget | None' = None, tier: 'str | None' = None) -> 'Any'`

Compile ONE worker as a standalone agent, with no parent above it.

**So a worker can be tested for what it is, not for what an orchestrator makes of it.** Until this existed a worker could only be exercised through `task`, so a run that went wrong told us nothing about WHERE: the worker, the decomposition, or the mode. A worker that cannot finish its own job in a short known sequence is broken, and that should be findable in seconds rather than discovered twenty minutes into an orchestrated run.

**Compiled by the library's own SUBAGENT path, through a throwaway parent.** Two wrong versions preceded this, and each one made the isolated worker differ from the real one in a way that quietly biased every measurement taken against it:

1. `create_agent` -- which IS what `create_sub_agent` calls, so it looked right. But the augmentation happens one level higher: `create_deep_agent` PREPENDS a base stack to every raw `SubAgent` spec (`TodoListMiddleware`, `FilesystemMiddleware`, a summarizer, `PatchToolCallsMiddleware`) before `SubAgentMiddleware` ever sees it. The worker was offered THREE tools where the real one is offered TEN. 2. `create_deep_agent` on the MAIN-AGENT path, which fixed the tools and broke the prompt: it prepends a generic preamble ("You are a deep agent... ## Core Behavior... ## Progress Updates") that `create_sub_agent` never adds. The isolated worker carried 2,260 characters no subagent has ever seen -- and two workers then measured 9% CHEAPER orchestrated than alone, which was the clue.

**So the spec is handed to `create_deep_agent` as a SUBAGENT and the compiled child is taken back out.** There is no third way that does not amount to re-implementing the library's augmentation here, and a second implementation of it is exactly what went stale twice (one implementation and two callers). `test_harness_workers.py` compares the result against a REAL orchestrator's compiled subagents -- tools, graph and system prompt -- so a throwaway parent that diverged from the real one would fail rather than mislead.

**Found by the isolated-versus-orchestrated context diff**, which is the only thing that could have seen either: both agents answer, both look healthy, and the difference shows up only as a token ratio that is slightly wrong in the wrong direction.

`tier` is the name the run's tally counts it under: the worker's own, unless it is a pattern's member.

### `clarification_tool() -> 'BaseTool'`

A tool whose entire body is a question.

Returned from a factory for symmetry with the manifest's bindings, though it closes over nothing: a clarification has no tenancy to bind, because it touches no scoped data.

### `translate(namespace: 'Any', mode: 'str', chunk: 'Any') -> 'list[RunEvent]'`

Turn one streamed item into zero or more events for the client.

**Zero is a normal answer.** Most of what a graph emits is bookkeeping — middleware hooks, state patches — and forwarding it would tie the surface to node names that change whenever the middleware stack does.

### `what_was_finished(result: 'Any') -> 'list[RunEvent]'`

What to tell the client about a run that did not finish.

**The route already stated the principle and did not honour it for failures:** *"a stream that stops is not a stream that finished. Without a terminal event a client cannot tell a completed answer from a dropped connection."* On a cut-off run the stream simply stopped -- no partial, no explanation, not even the terminating frame -- so it looked exactly like a dropped connection.

**There is nothing to store, only something to say.** Three reproduced failures showed that when our whole-turn clock fires, and when a caller's own ceiling fires, the finished work is still in the checkpoint. This reads it back out.

**And a run that produced NOTHING says so**, rather than being dressed as a partial answer. That distinction was measured, not designed: when the retries are exhausted the model never answered at all, and reporting an empty gap as work is worse than reporting a failure.

**No tenancy, ever** -- the module's rule, and an SSE frame is more exposed than a prompt. Only tool names and the results they returned.

### `error_middleware(*, retry_on: 'tuple[type[BaseException], ...]', message_for: 'Any', model_calls: 'int' = 25, tool_calls: 'int' = 40, top: 'bool' = False) -> 'list[Any]'`

The stack, inner-first. `model_calls` and `tool_calls` cap one invocation of the tier (a worker's own); `top` is the chat-manager, whose cap hands on what came back for this question only.

`ToolRetryMiddleware` carries `on_failure="error"` so a failure that exhausts its retries becomes an exception the error middleware can see — rather than a message the model receives without anybody having retried.

**Both arguments are the PRODUCT's and are required.** This imported one product's retry set and `message_for` directly, so the substrate held that product's judgement about what is recoverable -- and a greenfield product retrying a mill feed got the first product's client exception types and its domain errors. **No defaults**, deliberately: a default retry set is one a second product inherits without noticing, and `retry_on` defaulting to anything is how `Exception` creeps back in and a scope violation gets re-attempted with backoff.

The deadline exceptions are the HARNESS's own (above in this module), because `ADeadlineForOneModelTurn` is what raises them. A product chooses whether its own `retry_on` includes `ModelAttemptTooSlow`; ours does, and deliberately omits `ModelTurnTooSlow`.

### `dispatched_more_than_once(recording: 'dict[str, Any]') -> 'str | None'`

A worker covering the whole scope, run once per document.

### `reached_for_the_filesystem(recording: 'dict[str, Any]') -> 'str | None'`

Tried to open the subject documents as files.

### `wrote_a_program_for_a_single_call(recording: 'dict[str, Any]') -> 'str | None'`

An `eval` whose program did the work of one tool call.

### `guessed_identifiers(arguments: 'dict[str, str]') -> 'Callable[[dict[str, Any]], str | None]'`

A detector for ids a tier used that nobody supplied, over the tool arguments the PRODUCT names.

`arguments` maps a tool to its argument that must carry an id the run was given -- in a dispatch brief or the system prompt. **Named, not inferred**: this detector once named one product's tool and argument, so for every other product it could never fire. Inferring every `*_id` argument instead would misfire, because a recording clips long tool results and an id a tool returned would look unsupplied.

**An id passed by reference was supplied, by code**: a reference names a result the run holds, and the recording carries what it resolved to, so an argument that resolved is not reported, however the reference was narrowed from the one in the brief.

**A list is checked element by element**: `str(['3015', '3016'])` appears in no brief, so a bulk tool's honest call was reported every time (TexWright, 2026-12-19).

### `reached_elsewhere_after_a_refusal(asking: 'Sequence[str]' = ()) -> 'Callable[[dict[str, Any]], str | None]'`

A detector for a run that, after a tool refused, went on to call OTHER tools instead of answering from the refusal or asking the person.

**The costliest thrash measured**: TexWright saw 0.8M and 1.9M input tokens on single questions this way, against 18k and 29k for questions that did not thrash. A refusal is a tool result recorded with `status: "error"` (what `ToolErrorMiddleware` produces), so this needs no product's wording of its refusals.

Calling the refused tool again is allowed: a refusal that names the fix is answered by using it. `asking` names the tools that put a question to the person, which is what the rule wants after a refusal. Read from the last turn's whole context, so a run whose context was summarised away is judged on what is left.

### `blocked_without_saying_what_it_needs(recording: 'dict[str, Any]') -> 'str | None'`

Reported `blocked` with an empty `need`, which tells the caller nothing.

### `rule_named(criterion: 'str', rules: 'tuple[Rule, ...]' = ()) -> 'Rule | None'`

The rule a grader's criterion name refers to, or `None` if it matches nothing we asked about.

**`None` is a real answer and must not be discarded.** A grader that returns a criterion we never wrote is either hallucinating one or renaming ours past recognition; either way the verdict cannot be scored, and silently dropping it would leave a rule looking permanently clean.

### `broken(recording: 'dict[str, Any]', *, tier: 'Tier', rules: 'tuple[Rule, ...]' = ()) -> 'dict[str, str]'`

Which rules this recording breaks, and the gap for each. `{}` means it held to all of them.

**Reports rather than enforces.** This is the base-rate measurement that has to exist before any revision loop is turned on -- otherwise "the rubric helped" is unfalsifiable.

### `instructions_for(tier: 'Tier', rules: 'tuple[Rule, ...]' = ()) -> 'Sequence[str]'`

The sentences a tier is actually told, in the words the model reads them in.

### `forget_held(store: 'Any', thread_id: 'str') -> 'int'`

Remove a thread's held results from `store`, and say how many; for a product to run where it removes a thread. The names of its sandboxes' snapshots go too; the snapshots are the provider's.

### `aforget_held(store: 'Any', thread_id: 'str') -> 'int'`

`forget_held` on an async store.

### `register_trajectory_store(store: 'TrajectoryStore | None', *, secret_patterns: 'Iterable[str]' = ()) -> 'None'`

Keep every run's trajectory in `store`, in place of `RAG_TRAJECTORY_DIR`'s folder; `None` goes back to that.

`secret_patterns`, when given, are the product's own kinds of secret (`rag_wright.api.register_secret_patterns`), taken out of a record before any store has it.

### `check_trajectory_store(store: 'TrajectoryStore') -> 'None'`

The rules every `TrajectoryStore` keeps. Raises `AssertionError` naming the rule a store breaks; a product runs it on its own store in its tests. It writes under scopes of its own, and deletes them.

### `export_trajectory(store: 'TrajectoryStore', scope: 'tuple[str, ...]', run_id: 'str', folder: 'str | Path') -> 'Path'`

Write one run as an ATIF v2.0 events file in `folder`, with its images and long texts beside it, for the `atif` package or any tool that reads the format; the file's path. Raises `LookupError` when the store has no such run, and `FileExistsError` rather than write over a file.

### `record_verdict(scope: 'tuple[str, ...]', run_id: 'str', verdict: 'RunVerdict', *, store: 'TrajectoryStore | None' = None) -> 'None'`

Add `verdict` to the record of a run that has ended or waits, in the registered store or `store`. It has been written when this returns, so it may block: from async code, use `asyncio.to_thread`. Raises `LookupError` when the run has no record there, or no such turn, and the store's own error when it cannot be written.

### `verdicts_on(scope: 'tuple[str, ...]', run_id: 'str', *, store: 'TrajectoryStore | None' = None) -> 'list[RunVerdict]'`

What the run was judged to be, in the order it was said: the last stands. **None means unknown, not passed.**

### `judged_turns(scope: 'tuple[str, ...]', *, passed: 'bool' = False, store: 'TrajectoryStore | None' = None, limit: 'int' = 100) -> 'list[JudgedTurn]'`

The turns whose last verdict says they did not pass, or with `passed=True` that they did, of `scope` and of the narrower scopes in it, from at most `limit` runs, the latest first. The same request after the same earlier ones is one turn, its latest, with the others' run ids in `repeats`. A turn nobody has judged is in neither list.

Reads each run's record, so it may block: from async code, use `asyncio.to_thread`.

### `write_cases(turns: 'Iterable[JudgedTurn]', path: 'str | Path') -> 'int'`

Write `turns` to a new `.xlsx` or `.jsonl` file, for a reviewer to complete, and return how many cases it has. The same request judged wrong in one run and right in another is one case, the wrong one.

Raises `FileExistsError` rather than write over a reviewer's work, and `ValueError` for no turns, for turns of several tenants that may not be mixed, and for text a spreadsheet cannot hold whole (a `.jsonl` file can).

### `load_cases(source: 'str | Path | IngestSource', *, name: 'str', version: 'str', checks: 'Collection[str]' = ()) -> 'GoldSet'`

The completed file as a gold set. `checks` are the names of the product's own checks, the only ones a case may name.

An item's `input` is `{"request", "earlier", "questions"}`, its `expected` is what the reviewer wrote or `None`, and its `metadata` has the `check`, and the `scope`, `run_id`, `turn` and `runs` it came from. Raises `GoldImportError` for a case with neither an expected result nor a check, naming every one, and for anything else that would make the set wrong. A reviewer leaves a case out by deleting its row.

### `agent_task(door: 'AgentDoor', context_for: 'Callable[[GoldItem], RunScope]', *, cap_usd: 'float', may_run: 'Collection[str]' = (), answers: 'Answers' = answers_given_before, max_output_tokens: 'int' = 32000) -> 'Callable[[GoldItem], Awaitable[Any]]'`

The task that asks `door`'s agent each case of `load_cases`, with the case's earlier turns before it. It returns the agent's answer: the report a worker ends on, as a record, or its text.

`context_for` says which scope a case runs in: that of the product's test data, usually, since the tools named in `may_run` run for real there. `may_run` holds tool names, and naming a tool that is itself an agent lets that agent use all of its own. `cap_usd` is the most the model calls of every case together may cost, for as long as the task is used; a call holds the most it could cost first, `max_output_tokens` included, so cases run side by side need room for each.

Raises `RunStopped`, `RunPaused` or `ToolRefused` where a run gives no answer.

### `answers_given_before(case: 'GoldItem', asked: 'Pending') -> 'str | None'`

What the person answered in the judged run, if the agent asks the same question again.

### `every_call(sink: 'dict[str, Any]') -> 'list[dict[str, Any]]'`

Every tool call the agent made, in order, **with its arguments** and the turn it was made on.

### `spend(sink: 'dict[str, Any]') -> 'dict[str, int]'`

What this agent cost: model calls, tool calls and tokens -- the unit of an isolated-versus-orchestrated comparison. A model that reports no usage counts as zero, never as a crash.

### `compare(isolated: 'dict[str, Any]', orchestrated: 'dict[str, Any]') -> 'str'`

One table: the same tier alone and under a parent, **as ratios as well as totals**, because "23 calls" only means something beside the 3 the same tier took alone.

### `transcript(sink: 'dict[str, Any]', *, width: 'int' = 200) -> 'str'`

The run as a person would read it at the moment something has gone wrong: what arrived each turn, and what the agent did about it.

### `describe(sink: 'dict[str, Any]') -> 'str'`

A one-screen summary of what an agent was given.

### `regrade(saved: 'dict[str, Any]', *, rules: 'tuple[Any, ...]', threshold: 'float' = 0.8, decision_model: 'str | None' = None, model: 'Any' = None, settings: 'Any' = None, model_id: 'str | None' = None, retry_on: 'tuple[type[BaseException], ...]' = (), rules_per_call: 'int | None' = None) -> 'dict[str, Any]'`

Grade a run `Grading.on_recording` handed back, again, with no agent run: the same path a live tier is graded on (detectors, then the decision model, then the LLM grader for any rule it left unsettled), returning the same verdict.

`rules` are the ones to grade against now, so a criterion can be reworded. `decision_model` names the decision-model profile, so two can be compared; None asks the default. `model`, `settings` and `model_id` are the LLM grader's, as `Grading` and the definition give them live; it is asked only when the decision model does not settle every rule. `rules_per_call` is `Grading`'s, so a product finds its own offline. Each call asks afresh. **A grading that fails is returned as a `GRADER_ERROR` verdict**, as the live path reports it, so one failure does not end a sweep.

### `grading_middleware(tier: 'Tier', recording: 'dict[str, Any]', settings: 'Any', *, on_evaluation: 'Any' = None, consulted: 'list[dict[str, Any]] | None' = None, retry_on: 'tuple[type[BaseException], ...]' = (), model_id: 'str | None' = None, rules: 'tuple[Any, ...]' = ()) -> 'list[AgentMiddleware]'`

The middleware that grades one tier.

**One middleware, and no ordering to get right.** This was three -- a grader with a rubric-setter on either side of it, the second relying on `after_agent` running in reverse list order -- because the rubric lived on shared state and had to be defended from the agents sharing it. It does not live there any more, so there is nothing to defend and nothing to order.

Still a list, because every caller splices it into a middleware stack and a scalar would be one more thing for each of them to get right.

### `rule_tools(tier: 'Tier', recording: 'dict[str, Any]', *, consulted: 'list[dict[str, Any]] | None' = None, rules: 'tuple[Any, ...]' = ()) -> 'list[BaseTool]'`

The grader's evidence: every deterministic detector for this tier, over this run's recording.

**One tool rather than one per rule.** The grader has to be nudged to call it at all; making that a single unmissable call is more reliable than six optional ones, and the result names the rule ids the criteria are written from, so the mapping needs no guesswork.

**It closes over the live recording**, which `RecordTheContext` fills as the run proceeds. Grading happens in `after_agent`, after the last model call, so by the time this is callable the recording is complete.

**`consulted` records that the grader actually called it**, which is the one assumption this whole design rests on. The prompt tells the grader to call it first; a grader that reasoned instead would still return a plausible verdict, and we would have paid for a judge while believing we had a counter. Measuring it is the difference between a claim and a fact.

### `what_will_run(definition: 'Any', context: 'Any') -> 'WhatWillRun'`

Report what a run of `definition`, in `context`, would build, as the harness stands.

**The worker names are the ones the orchestrator offers**, read off the specs the roster builds -- not the factories' function names, which a product is free to choose differently. Building them needs the run's scope, which is the product's own type, so the caller passes it; the resources are a stand-in, as in `tiers.worker_operations`, because the tools built here are thrown away.

### `report(label: 'str', definition: 'Any', context: 'Any') -> 'WhatWillRun'`

Print what will run, and return it. Called by an eval runner before it spends anything.

### `only_the_chat_manager(definition: 'Any', *, reply: 'str' = 'Complete. I worked through the request: {brief}\n\nFindings: the material that bears on this was read and the answer is above. Coverage: everything in scope was read. Nothing further is needed -- this request is done.') -> 'Iterator[None]'`

Within the block, every chat-manager `build_chat_agent` builds delegates to `stub_orchestrator`.

**Patched where `build_chat_agent` looks it up** (`harness.agent`), and restored on the way out however the block ends. `what_will_run` inside the block reports `"stubbed"` and no workers -- which is how an eval proves it measures the tier it says it does.

### `stub_orchestrator(context: 'Any', resources: 'Any', settings: 'Any', *, definition: 'Any', ledger: 'Any' = None, reply: 'str' = 'Complete. I worked through the request: {brief}\n\nFindings: the material that bears on this was read and the answer is above. Coverage: everything in scope was read. Nothing further is needed -- this request is done.', **_: 'Any') -> 'dict[str, Any]'`

The orchestrator as the chat-manager SEES it, with nothing underneath.

**A `CompiledSubAgent`, same as the real one**, so the parent's `task` tool is built the same way. **Its description is the product's own** (`definition.prompts.orchestrator_description`): the chat-manager decides whether to delegate by reading it, and a reworded stub would change the decision being measured.

**It records**: the run's dispatch count comes from the ledger, and the ledger sees only a tier carrying `RecordTheDecisions` -- a bare stub left it empty, so a dispatch bound read as holding for any behaviour, including a run that attempted 24 dispatches. The recorder carries the product's framings, as the real orchestrator's does.
