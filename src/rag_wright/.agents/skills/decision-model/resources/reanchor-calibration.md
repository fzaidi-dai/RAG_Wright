# Calibrating Jev's answers with ReAnchor: measured, no gain

Measured 2026-12-05 on two decision points of the contract and compliance reference implementation (then the
engine's reference pack; a separate repository since ADR-0150). Read it before fitting thresholds, score
cut points or choice-option weights to a decision model's answers.

## What was tried

ReAnchor (`dspy.experimental.ReAnchor`, DSPy 3.5) changes no weights. On labelled examples it fits how a program turns
the model's probabilities into answers: a threshold per `noul`, cut points per `score`, a multiplier per `choice`
option. It keeps a fitted setting only when it beats the original on the training set and again when each of 5 folds is
held out in turn. Its fitting code was ported unchanged to plain Python and run on Jev's answers, with no DSPy in the
engine. On open decision models it is reported to gain 1.5 to 13.7 points (dspy-wsp, Typed Decisions), least on the
strongest model.

## The data

- **Residual gate**: one `choice` per candidate span among 8 roles (seven value roles and `none`); production takes the
  most likely role. Roles labelled by hand before any scoring: a dev set of 51 provisions (152 candidates) to fit on,
  a held-out set of 50 provisions (147 candidates) to report on.
- **Semantic judge**: one `noul` per (clause, value), "does the clause genuinely support this value?"; production keeps
  a value at p >= 0.5. 192 cases labelled by hand to the judge's strict rubric, and labels derived from CUAD for the
  other values of the same clauses (CUAD counts partial support as support).

Jev 1.14 answered 276 requests (102 provisions, one with no unambiguous candidate; 174 clauses) through `jev_decision` with the production request
builders, $0.0137 in about 30 s. jev-1.13's answers, from runs of 2026-10-07 with that day's request builders, were
scored the same way.

## Results

Residual gate, the held-out set:

| | jev-1.13 plain | jev-1.14 plain | jev-1.14 + ReAnchor |
|---|---|---|---|
| accuracy | 0.918 | **0.959** | 0.939 |
| precision of the roles it picks | 0.871 | 0.982 | 0.981 |
| share of real roles it finds | 0.900 | 0.917 | 0.867 |

ReAnchor kept one change on both versions, `commitment_quantum` weighted x0.1. It helped on the dev set it was fitted
on (0.855 to 0.868) and lost on the held-out set.

Semantic judge, the 192 hand-labelled cases:

| the threshold | jev-1.13 | jev-1.14 |
|---|---|---|
| 0.5 (production) | 0.953 | **0.948** |
| fitted on the hand labels, 5-fold cross-validated | 0.948 | 0.953 |
| fitted on the CUAD-derived labels | 0.198 | 0.672 |

## What it means

- **A calibrated model gains nothing.** Jev's own reading (the most likely option, `noul` at 0.5) was at or above
  every fitted setting on held-out cases. The version upgrade (1.13 to 1.14, 0.918 to 0.959) moved more than any fit.
- **Fit only on labels written to production's rubric.** Labels with a looser definition pulled the judge's threshold
  to 0.005 and 0.04, keeping unsupported values. The fold check passed it both times: it guards against luck in a
  small sample, not against labels that mean something else.
- **Where it can pay**: a model whose probabilities are biased rather than wrong, such as a fine-tuned open model with
  a lean toward some options or badly placed score levels. Measure it there on hand labels with a held-out split.
