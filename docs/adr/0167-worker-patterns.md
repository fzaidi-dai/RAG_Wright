# ADR-0167: A worker declares how its attempts are arranged

**Status:** accepted (built task by task, `docs/specs/worker-patterns/plan.md`) · **Date:** 2026-12-24 · **Builds on:**
ADR-0146, ADR-0160, ADR-0161, ADR-0165

## Context

Cheap models finish most worker tasks, at a small part of what a frontier model costs, and sometimes fail. A product
could give a worker one model, and nothing else: it could not choose per task, or try a cheap model and fall back.
DeepAgents has no such arrangement, and routing between models inside one conversation makes the new model read the
whole history again at full price.

## Decision

1. **`worker_spec(pattern=...)` arranges a worker's attempts**, and the engine builds the graph. A worker without a
   pattern compiles as before. The tier above sees one worker, with one name and one report.
2. **A member is a whole engine worker**: this worker on another model, or a specialist returning the same report. It
   has its own middleware, caps, grading and code mode, and is tallied as `worker/member`.
3. **`Route` runs one member per task.** The product's function chooses, or the decision model does. Whenever there is
   no usable choice, the default runs.
4. **`Cascade` tries the first of two members and moves up at most once**, when the attempt failed, was stopped, is
   blocked, or its report does not pass the product's `check`.
5. **The second member gets a brief written by code, not the history**: the task, why the attempt was not accepted, its
   report, and its tool calls with their results up to a size limit. Measured (MR-2): without the results, the second
   member reads everything again and costs more than starting afresh. A short history was cheaper still, but it has no
   bound.
6. **A rejected answer is never handed up as good.** When the last member's report fails the check, or the check itself
   fails, the run reads `partial`, with the reason and the report.
7. **A blocked first attempt moves up before a person is asked**, because cheap models are sometimes wrongly blocked.
   If both are, the person is asked once and the answer goes to the second member.
8. **Whether a task may be done twice is the product's to say** (`repeat_safe`). Undeclared is one warning and never a
   refusal: only the product knows whether its writes tolerate it.
9. **Every dispatch leaves a record** (`PatternRun`), told as a run event and seen as spans in Langfuse. Learned
   routing will be built from these.

10. **A route's choice can be declared by kind of task** (`RoutePolicy`, MR-6, 2026-12-24): preferred members, what the
    kind needs, and measured quality with a floor. Code checks each member's profile, and what is unknown does not
    qualify. When none qualifies the task is refused, unless the product runs the default; in a cascade it goes to the
    stronger member first. The policy learns nothing.

## Consequences

- A product cuts cost with one argument, and its orchestrator, budgets, questions and resumes work as before.
- Budget calls had to be counted when they start, not when they finish, or members could pass a limit together (WP-1).
- A cascade is only as good as what tells it an attempt failed. A wrong answer that looks right passes a check that
  does not look for it; learning from later verdicts is the model-routing plan's.
- **A cascade's first member may be a `Route`** (WP-4b, 2026-12-24), so one of several cheap models tries before the move
  up. It is the only nesting: the members are one flat list with one record, so the move up stays single, and a person's
  answer goes to the member that asked rather than through the route again.
- The answer to a person's question is matched to the member that asked by count, in this process. After a restart the
  next attempt starts at the first member, which costs one cheap attempt.

## Alternatives not taken

- **Subagents the model arranges itself:** a tool's question to a person is lost there, and starts bypass the bounds.
- **A graph language for products:** named patterns cover the need, and each can be tested once in the engine.
- **Passing the whole history on:** see decision 5.

## Addendum: judging and comparing answers (WP-6, 2026-12-25)

- **Two questions, two parts.** `Same` says whether two reports give the same answer and never which is right; `Judge` says
  whether one meets the product's criteria. Votes will be counted with the first, and answers accepted by the second.
- **Code, then the decision model, then a model that writes.** The last is asked only for what the decision model is not
  sure is met. That costs a second call exactly when an answer is about to be sent back, which costs far more, and gives
  the reason the next attempt needs.
- **Doubt never helps an answer**: unsure is "different" for `Same` and "not accepted" for `Judge`.
- **The judge sees the evidence, not the reasoning**, and its model is the product's to name. The engine warns when it is a
  member's own model, and has no default for it: with none, the decision model judges alone.
- **Measured** on a small gold set we wrote (`tests/harness/data/judging_gold.json`), once: 0 of 10 different pairs called
  the same, 9 of 10 same pairs recognised; 0 of 7 wrong reports accepted, 5 of 5 good ones accepted; 39 calls, $0.001.
  Too few to give an error rate: a product measures its own criteria.
- **Not taken:** `RubricMiddleware`, whose failed grader leaves the unchecked answer standing.

## Addendum: votes, and a worker's temperature (WP-7, 2026-12-25)

- **One agent N times and N agents once are one pattern**, `Vote(members, times=)`. A majority is more than half of the
  attempts asked for, so failures cannot lower it, and everyone in it agrees with everyone else in it.
- **Each attempt is its own step of the graph** (LangGraph's `Send`), so a restart or a pause keeps those that finished.
  Reports are held in the graph's state as JSON: a product's type does not come back from an orchestrator's checkpoint.
- **What a run shares is kept apart per attempt**: the record of tool calls, which would serve one attempt another's
  answers, the decision ledger and a sandbox's kept files. A judged turn read back has the answer the vote returned.
- **0 stays the default temperature.** The engine never raises it, and warns when one model votes with itself at 0.
- **A judge chooses only when asked to and only without a majority.** If it accepts two answers that differ and got as
  many votes, it has not chosen.

## Addendum: the best of several attempts (WP-8, 2026-12-25)

- **The judge marks each answer by itself and code compares the marks.** A judge shown several answers tends to favour one
  by its place among them.
- **Some criteria are required and the rest rank.** All are required unless the product names them, so nothing is let
  through because a setting was forgotten.
- **Among equals the earlier attempt wins**, by the product's order of members and not by which finished first.
- **`BestOf` and `Vote` are one graph** (`harness/voting.py`), which differ in how many attempts start and how they settle.

## Addendum: longer cascades and trying again (WP-9, 2026-12-25)

- **A rejected member tries again in its own conversation; the next member gets a brief.** The first has read everything
  already; the second would pay for a long history that led to a wrong answer.
- **`max_tries` keeps one attempt for every member still to come**, not only for the last, so none is skipped.
- **A judge that cannot tell of one member's report moves the task up, and of a second's in turn ends it.** The plan had it
  end at the first. But a judge cannot tell either when the member did not look anything up, which another member would.
- **A judge that cannot be asked ends it at once** (`Finding.by == "nobody"`): no other answer could be judged either.
- **A cascade of two members that each try once is as it was**, except that it no longer moves up when a `Judge` cannot be
  asked. `Judge` had not been released.

## Addendum: a cascade that begins with a vote (WP-10, 2026-12-25)

- **The cascade's check reads the majority answer too.** Agreement is not correctness, and a shared mistake would otherwise
  never reach the stronger model.
- **The vote runs as one attempt of the cascade**, a graph inside its step, and keeps a record of its own marked `within`.
  Its cost is that attempt's, so the two records must not be added together.
- **The next member is told what every attempt called, failed ones included**, since what those calls changed still stands.
- **Only a `Vote`, not a `BestOf`**: a `BestOf` has a judge already, and nothing has asked for one here.

## Addendum: what a second try is told (WP-10b and WP-10c, 2026-12-25)

- **A model that tries again is told its new report replaces the last one and must be whole.** Asked only to correct it,
  3 of 13 sent back the corrected part alone. The report is the answer: nothing merges it with an earlier one.
- **`tries` stays 1 by default.** A second try cost $0.0007 against $0.024 for a strong model and corrected 5 of 7 real
  mistakes, but the judge rejected 7 right answers as well (`docs/specs/worker-patterns/second-try.md`): it pays once the
  judge has been tested, which only the product can do.
