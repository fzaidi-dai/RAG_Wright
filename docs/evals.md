# Evals

The engine's eval toolkit, on `rag_wright.api`. The method (what a good gold set is, which metric gates which kind
of capability, gate versus diagnostic) is the `creating-evals` skill; this page is the reference for the pieces. A product's guide to building its evals from its experts' files is
[Evals from your experts' files](domain-adaptation/evals-from-expert-files.md).

## The pieces

| piece | what it does |
|---|---|
| `GoldItem`, `GoldSet` | a gold set: items (input, expected, the grouping key that keeps a split leakage-safe, provenance), a name and a version; `local_only` (default True) keeps it off any hosted backend |
| `load_gold_set`, `aload_gold_set`, `GoldMapping`, `GoldImportError` | a gold set from an expert's CSV / XLSX / JSONL (a path or an upload's bytes), through a column mapping; anything that would make the gold wrong is refused with where it is |
| `score_classification`, `score_retrieval`, `score_extraction`, `score_judgment`, `score_generation`, `score_relational`, `score_ingestion`, `score_candidate_choice` | one scorer per capability kind: the gated measures against thresholds, and diagnostics that are never gated; a missing prediction is an error, counted wrong |
| `arun_eval`, `run_eval` | run your capability over the gold set: concurrently, `[eval] i/N` progress, repeats (a scorer passes only if it passes on every repeat), a failed call kept as an error |
| `EvalReport`, `ItemResult`, `ScorerResult` | the JSON-ready result: `passed`, each scorer's gate and diagnostics, `errors`, `flips`, every item's outputs, what was measured |
| `score_answers`, `checked_by` | a scorer for free answers, judged by your own function, or by the check each case names |
| `compare_evals`, `EvalComparison`, `CaseChange` | two reports, before and after a change: which cases it fixed, broke, or cannot be told |
| `hold_back` | a gold set in two: the cases to work with, and some to keep unseen until the change is finished |
| `rescore_eval` | score a saved report again (new thresholds, a corrected gold) without calling anything |

## Run an eval

```python
import functools

from rag_wright.api import GoldMapping, arun_eval, load_gold_set, score_judgment

gold = load_gold_set("gold/labels.xlsx", GoldMapping(id="ID", input="Text", expected="Verdict", group="Document"),
                     name="verdicts", version="2026-10-12")


async def task(item):
    return await my_capability(item.input)  # your capability, through the capability layer


async def main():
    gate = functools.partial(score_judgment, actionable="violation", precision=0.8, recall=0.8)
    return await arun_eval(gold, task, [gate], repeats=2, progress=print)
```

In a web backend, start `arun_eval` as a background job (keep a reference to the task), return a job id, let the UI
poll the `progress` lines, and return `report.model_dump(mode="json")`. The `creating-evals` skill has a complete,
tested example.

## From an agent's failed runs

An agent's own runs give the best cases: what people really asked, and got wrong. The harness keeps each run and its
verdict, and turns them into a gold set:

| step | |
|---|---|
| 1. Judge the runs | `record_verdict`, by a person or by a check in code |
| 2. Collect the judged answers | `judged_turns`, the wrong ones and some right ones |
| 3. Let a reviewer say what is right | `write_cases`, then `load_cases` |
| 4. Run the agent on them | `agent_task` under `arun_eval` |
| 5. Fix, run again, compare | `compare_evals`, below |

Each is described in [the harness guide](harness.md), under "Collect the answers that were judged wrong".
`tests/harness/test_harness_agent_eval_live.py` goes the whole way on a real model.

## Compare before and after a change

```python
import functools

from rag_wright.api import arun_eval, checked_by, compare_evals, hold_back, lenient_match, score_answers

right = checked_by({"names_the_weight": lambda case, answer: "gsm" in answer},
                   otherwise=lambda case, answer: lenient_match(case.expected, answer))
scorer = functools.partial(score_answers, right=right)
work, unseen = hold_back(gold)  # look only at `work` while you fix

before = await arun_eval(gold, task, [scorer], repeats=3)
# ... change the prompt, the tool or the model ...
after = await arun_eval(gold, task, [scorer], repeats=3)
print(compare_evals(work, before, after, right).by_change)
print(compare_evals(unseen, before, after, right).by_change)  # once, when the change is finished
```

Each case is one of these, and `right_before` and `right_after` say in how many repeats it was right:

| | |
|---|---|
| `fixed`, `broke` | every repeat was wrong and is now right, or the reverse |
| `unstable` | the repeats disagree, before or after, so the difference may be chance |
| `still_right`, `still_wrong` | no change |
| `no_answer` | a call failed before or after; `error_before` and `error_after` say why |

`EvalReport.flips` compares the outputs themselves, so an agent that words a right answer in two ways is listed there and is
not unstable here. With one repeat nothing can be unstable, and chance reads as `fixed` or `broke`: use three or more. A check says `True` or
`False` and nothing else. `hold_back` keeps the cases of one `group` together and never moves a case to the other side when
you add more. If the change does well on `work` and not on `unseen`, it fits the cases and not the fault.

## Langfuse (optional)

Secrets are taken out of what Langfuse is given ([Observability](observability.md)); the scorers and the report have the
values as they are.

`arun_eval(..., langfuse=True)`, or `RAG_EVAL_BACKEND=langfuse` (see [Configuration](configuration.md)), runs the same
eval on Langfuse: the gold set becomes a dataset (items upserted, dropped items archived, the version recorded as
`report.dataset_version`), each repeat a dataset run (`report.run_urls`), each scorer's gates pushed as run scores.
With engine tracing on, every model call nests under its eval item. A `local_only` gold set is refused before
anything is sent. Scoring always runs in your process.
