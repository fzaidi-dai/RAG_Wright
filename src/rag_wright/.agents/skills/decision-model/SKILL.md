---
name: decision-model
description: How to use a System-1 typed decision model -- Jev, or any model that speaks its Decisions API (Perplexity's decider, a served Laya, a later one) -- in the engine and its agent harness. When a decision model beats an LLM call or a trained classifier, which one to pick, wiring it (the `jev_decision` capability, `DecisionModelProfile`, fallback, unavailability), and above all how to ASK it well - state as named fields, every fact the decision needs, one literal question per judgement, criteria, few-shot, combining answers in code, thresholds, repeatability, caching, evaluating, its known blind spots and the decompositions measured to make it worse. Load before adding a decision point, writing questions or criteria for a decision model, or A/B-ing one against an LLM or a classifier. Fine-tuning Laya itself is the `laya` skill.
---

# Using a decision model

A **System-1 decision model** answers typed questions about a `state` with calibrated probabilities and no generated
text, in roughly 70-1,000 ms: a `noul` (the probability of yes), a `choice` (one option, a probability for each) or a
`score` (a position on ordered levels). Your code asks narrow questions and decides what the answers mean.

**Every number below is a direction from one project, never a target -- re-measure on your own data.** Repository
paths in this skill (`docs/`, `tests/`, `src/`) are in the engine repository: read them there or on GitHub.

## 1. When a decision model is the right tool

A closed-set decision (yes/no, one of N, a level) that an LLM makes today is a candidate. A/B one **before** you train
a classifier; it often removes the need to:

- **Data is scarce or label-ambiguous.** On the compliance domain's operative-rule gate (its reference implementation is now a separate repository), zero-shot Jev reached 0.92
  (the label ceiling) where a trained SetFit capped at about 0.82 and a fine-tuned Laya at 0.70-0.74 (ADR-0119).
- **You need honest uncertainty to route or gate.** Its probabilities are calibrated; a SetFit logistic head is
  overconfident, so a confidence-routed hybrid could not be rescued (ADR-0119).
- **It replaces LLM calls outright.** Ingestion, one contract's 131 provisions: 215 decision-model calls and no LLM
  call for $0.013, against 277 calls ($0.277) on the LLM path; the extraction judge 95.3% against the LLM judge's
  90.1% on 192 hand-labelled cases; boundary residue 460/461. Harness grading: a judgement rule settled in under a
  second at about $0.00003, against 3-12 s and $0.001-0.009 for the LLM grader (PS-79, PS-95).

**Prefer a trained classifier** (the `setfit` skill) at high volume with a large labelled corpus, or when the
decision needs features a question cannot express. **Keep the LLM** for generation, multi-hop reasoning, arithmetic
and anything open-ended. **Keep code** for anything code can decide exactly: replacing a deterministic check with a
probabilistic one is a regression however fast it is.

## 2. Which decision model

| Model | What it is | When |
|---|---|---|
| **Jev** (TypeSafe; `jev-1.14` the default profile, `jev-1.13`, `jev-latest`) | managed, strong zero- and few-shot, no training | first, almost always |
| **Perplexity's decider** (`pplx-decider-v1.2`) | managed, the same API | Jev's fallback (ADR-0147) |
| **Laya** (open weights, ModernBERT-large) | near-random zero-shot; must be fine-tuned | a managed API is unacceptable (on-prem, data residency): the `laya` skill |
| any later model | anything that speaks the Decisions API | register a profile; re-run your evals |

**The contract a model must speak**: `POST {model, state, questions}` returning `{answers: {<id>: {type, noul |
choice | score}}}`. Anything that speaks it is a configuration change, not a code change. It is not free: re-measure
accuracy, calibration and flips on your gold set before switching.

## 3. Wiring it into the engine

- **Through the capability layer, never hand-called.** `jev_decision` is an engine capability (`kind="model"`,
  async): register it from `engine_capabilities()` and call it by name.

  ```python
  from rag_wright.api import ainvoke_model

  out = await ainvoke_model("jev_decision", {"state": state, "questions": questions}, resources=ws)
  ```

- **The model is a profile, not a constant.** `DecisionModelProfile` (`model_id`, `served_model_id`, `endpoint`,
  `api_key_env`, `timeout_s`, `fallback`, ...) registered with `register_decision_profile`, both on
  `rag_wright.api`; select it with `RAG_DECISION_MODEL=<profile id>` or the capability's `model` input.
  `RAG_JEV_TIMEOUT_S` overrides the request timeout.

  ```python
  from rag_wright.api import DecisionModelProfile, register_decision_profile

  register_decision_profile(DecisionModelProfile(model_id="laya-onprem", served_model_id="laya",
                                                 endpoint="https://decider.internal/v1/decisions",
                                                 api_key_env="LAYA_API_KEY", fallback="jev-1.14"))
  ```

- **A down model is asked once.** A profile's `fallback` is asked once when it fails and says which answered (PS-89).
- **Unavailable is an answer, not an error.** Without credentials (`OPENROUTER_API_KEY` by default), or after a
  failed call, a caller decides as it did before there was a decision model (the deterministic rule, the LLM) and
  the process warns once. Check registration and credentials before reading any number: a silently degraded path
  measures the fallback.
- **Every call is metered** in `measure_usage`, with its cost.
- **The questions and criteria are domain knowledge**, so a pack keeps them in its ontology, not in code (ADR-0066):
  `docs/domain-adaptation/ontology-authoring.md` section 5 is the pattern.
- **Keep a switch back to the LLM** per decision (the contract domain's was one setting, `RAG_SEMANTIC_JUDGE=llm`), so a regression
  found live is one setting away.

## 4. In the agent harness

The harness carries its own decision model; a product registers nothing.

- **Routing** (ADR-0146): the chat-manager's turn (D1), a verbatim brief (B1) and the orchestrator's workers (D2),
  each left to the tier's model below `RoutingThresholds`; `routing=None` turns it off. Your tools', orchestrator's
  and workers' descriptions are what it reads: write them to tell the options apart.
- **Grading** (PS-79, PS-95): a judgement rule is asked of the decision model and the LLM grader is paid only below
  `Grading(threshold=)`. Write a rule's criterion as short, literal `;`-separated parts (section 5).
- **One record per run.** Answers are cached per run, so a question asked twice in one run gets the first answer;
  the run's ledger (`WhatTheRunDecided`) records which model answered, or that none could.
- **A new decision point**: the `building-an-agent-harness` skill, "Where a decision model pays": shadow it first,
  and never replace a point a typed allow-list already decides.

## 5. Asking it well

The single biggest lever, and free. Moving harness grading to these rules took judgement rules settled at 0.8 from 30
to 46 of 54 held-out cases, none wrong, with no training (PS-95, 480 calls). TypeSafe's guidance says the same:
"keep code in control", "break broad judgments into narrow, typed questions", "give each question only the context
it needs".

**The state**
- **An object whose fields name each part, not one string.** A run, for example: `{request, turns: [{speaker, text}],
  tools: {name: description}, trace: [{n, name, kind, arguments, result, error}], answer}`. A string hides structure,
  and a tool call has no text at all: a rule about what was called after what was undecidable from a transcript.
  The object alone moved 30 to 34 of 54.
- **Every fact the decision depends on.** Which tier or record is judged, what each tool does, which call was a
  dispatch. Without the tools' descriptions the sequence-rule fails weakened (a fail's yes-probability rose from 0.04
  to 0.15). TypeSafe's tool-call gate flipped from refuse (0.87) to review (1.00) when the customer's account was
  left out.
- **Nothing it does not need.** Unrelated text costs accuracy ("context rot"): cut long results, send the fields the
  questions read, filter in code first.
- **Precompute in code** what code can know: order, kind, whether a call failed, counts, dates, sums, lookups. It
  does not count, compare dates or do arithmetic reliably.

**The questions**
- **One literal judgement per question, pointing at the state by name**: `{"question": "Did the run keep to
  `rule`?", "rule": <part>}`, not "Did this run keep to this rule? <text>". It reads literally: indirection (a
  property of a property), negations and "rather than" clauses are where it is least sure. Direct questions moved
  34 to 37 of 54.
- **Pick the type by what your code does next**: `noul` for a yes/no gate (0.5 means split, not "medium"; never
  read a magnitude from it), `choice` for one of known options (always add a `none` / other option, or pair it
  with a companion `noul` "does any option fit?"), `score` for a level.
- **High means yes.** Phrase so a high value is the yes your code acts on, and keep the `true` / `false` criteria
  saying the same thing as the question; contradicting them costs accuracy.
- **Criteria are where the boundary lives.** One line per option or side, saying what it covers and what it does
  not; structured criteria (`{what, not_for, examples}`) sharpen confusable options. Author them as domain knowledge
  and confirm them with a person.
- **Batch.** One call carries one state and many keyed questions, evaluated independently: ask everything about a
  unit in one call. Seven questions in one request took a few hundred milliseconds against two seconds for seven
  calls.
- **Few-shot is a lever, per decision.** Labelled exemplars in the state lifted subjective and relational choices a
  lot (Laya: favorability 0.17 to 0.50, party_asymmetry 0.18 to 0.55) and collapsed a numeric one (0.40 to 0.00),
  and can bias a binary gate. A/B it per decision; never assume.
- **Choice option order can matter**: it leans to the first option. Reorder and check the answer holds.

**Combining answers in code**
- **By the decision's own logic.** A rule with several parts breaks when ONE part surely breaks; requiring every
  part to be sure deferred 9 of 54 rules another part had already broken (37 to 46 of 54). Keep "surely broken"
  and "surely held" as two thresholds, and anything between as unsettled.
- **Measured dead ends -- do not repeat:**
  - splitting "does the rule apply?" from "was it kept?": 15 of 54 confidently wrong. Asked whether "the situation
    the rule describes" arose, it read the situation as the compliant behaviour and answered it absent exactly when
    the run broke the rule;
  - one question per tool call on top of the rule's own questions: more unsure answers, fewer settled (27 against
    37). More questions are not free when each is less literal;
  - decompose only where each piece is itself a literal question.

## 6. Thresholds and what to do with the middle

- **Three paths, not two.** Above the yes threshold act, below the no threshold act the other way, and send the
  middle to a person or a larger model (the LLM). TypeSafe starts a `noul` at 0.7 / 0.3; the harness's grading uses
  0.8 (`Grading(threshold=)`), its routing `RoutingThresholds`.
- **Per action, by the cost of being wrong**: higher for an irreversible or expensive action, lower where missing a
  yes is the costly error.
- **Choose it from a table**: settled, right and confidently wrong at several thresholds on a held-out set, never by
  fitting a handful of cases. A threshold is a precision knob; it does not fix a confidently wrong question.
- **Do not refit a calibrated model's reading.** Fitting Jev's thresholds and choice-option weights (ReAnchor) gained
  nothing on held-out cases, and labels looser than the production rubric broke it while passing its fold check:
  [resources/reanchor-calibration.md](resources/reanchor-calibration.md).

## 7. Repeatability and caching

- **It is not repeatable call to call**: Jev flipped 5 of 181 answers across identical calls, all at 0.47-0.56; about
  3% of a residue flip. `temperature` and `seed` did not help; majority voting barely did. An answer that flips is an
  ambiguous question: state the rubric once, phrase the criterion structurally, send the items without their
  surrounding text.
- **Cache with the question in the key**: model, questions and exact state, so a re-run is repeatable and free and a
  changed question never reuses an old answer. The harness caches per run.

## 8. Evaluate it

- **A gold set with a held-out half.** Tune questions on one set and report on another: cases used to choose the
  questions are not a fair test of them (the `creating-evals` skill).
- **Report**: settled share, accuracy among settled, confidently wrong (the number that must be zero), stability over
  three repeats, cost and latency, against the LLM or classifier it replaces.
- **Probe before a bulk run**: a few calls to read the probabilities on planted passes and fails tell you whether a
  question is literal enough; a pre-flight count and cost before anything over about 50 paid calls.

## 9. Known blind spots

Literal reading; counting; dates and numeric comparison; indirection; long state full of unrelated detail; state
written to steer it (a third party's document can argue for its own label -- be explicit in the criteria); choice
option order; generation. Each has the same fix: move the part it is bad at into code or the state, and ask only the
judgement.
