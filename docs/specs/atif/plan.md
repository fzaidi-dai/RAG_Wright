# ATIF trajectories: plan and ledger

**Status:** approved 2026-12-24; AT-1 done, AT-2 in progress. Decision: ADR-0169. Each later task is approved on its own.

## Goal

Every agent run can leave a complete, standard record of what it did, in ATIF v2.0 (Agent Trajectory Interchange
Format, <https://atif.harborframework.com/spec/v2.0.md>). Langfuse stays the live view: dashboards, latency, cost as it
happens. ATIF is the lasting record that later work reads.

**What reads it** (each is work of its own, not part of this plan):

1. finding bottlenecks and faults across many runs;
2. improving the harness from its failed runs, each fix tested on unseen tasks and approved by a person;
3. GEPA over prompts, tool descriptions and skills;
4. evidence for model routing (Part D of `docs/specs/model-routing/plan.md`);
5. new evals: a failed or corrected run becomes a candidate case. A person or a check in code supplies the expected
   answer, never the model's own output;
6. later: training small decision models, fine-tuning a worker's model, reinforcement learning.

## Rules

- **A tenant's runs serve that tenant only.** Anything that improves the product across tenants, including a prompt or
  a fix learned from one tenant's runs, needs that tenant's consent. In a deployment with one customer (on-premises or
  a private cloud) the default tenant is the whole deployment, and its files stay there.
- **Off until the deployment names a place to keep the files**: they hold the full text of prompts, results and answers.
- **Recording never breaks or changes a run.** A failure is logged and the run goes on.
- **What the model was shown is what is recorded.** A tool result the harness shortened or held by reference is recorded
  as the model saw it, since that is what explains the next step.

## How it is recorded

One callback handler beside `GenerationRecorder`, attached in `harness/runs.py`, the one place every run passes. Each
call names its agent by its checkpoint namespace, so each agent of a run is its own trajectory, in one events file for
each segment (`.atif-e.jsonl`, written as the run goes, so a crash keeps what came before it).

The callbacks alone are not enough: a refused call, or one answered from the run's record, never reaches a tool. So
a tool's result is read from the next model call's messages, and only its times and errors from the callbacks.

## Tasks

| Id | What | Accepted when | Status |
|---|---|---|---|
| AT-1 | The recorder: messages, tools, results, errors, times, tokens and cost, one trajectory per agent, a file per segment. `atif` and Pydantic 2.14 added. A nested agent has its own trajectory in its caller's file. `stream_run` closes a call cancelled at the very end, as the other doors do | a scripted run and a live run each give a file the official validator passes with no error, holding every model call, tool call, refusal and the final answer, in full; off by default; a recorder that fails does not fail the run | done |
| AT-2 | The whole story: sub-agents and nested agents linked to the call that started them, retries and moves to a stronger model, questions to a person and their answers, resumed runs and later turns without repeats, context trimming | a paused, resumed, two-worker cascade run consolidates into one linked session with nothing twice | todo |
| AT-3 | Tenancy and storage: consent status and tenant on each record, secrets redacted, a storage hook a product can supply, images and large results kept as separate files | one tenant's files cannot be reached through another's; a planted key never reaches a file | todo |
| AT-4 | Verdicts, late ones included, in the engine's extension; the Harbor benchmark agent saves its trajectories, with a v1.8 copy for Harbor 0.31.0 | a graded run and a Harbor trial each carry their verdict | todo |

Token ids and log probabilities are left out: only reinforcement learning needs them, on a model we serve ourselves.
