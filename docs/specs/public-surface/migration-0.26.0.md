# Migrating to 0.26.0: votes, judged answers and longer cascades

For a product building on the engine (TexWright, RuleWright). **Nothing has to change in your code**, and the
dependencies are the same. A product that installs the engine editable from a checkout has this as soon as it is on
`main`. Up to date with `main` on 2026-12-26.

## 1. What can change with no code change of yours

Only a product that already gives a worker a `pattern` (`Route` or `Cascade`) sees any of this.

| Change | Who is affected | What to do |
|---|---|---|
| **The run events have more fields.** Each attempt in a `dispatch` event, and in the run's record, has `number` (its place, from 1) and `judged` (what a `Judge` found, or `None`). The dispatch itself has `settled`, `agreed` and `within`. A `member` event has `attempt`, the same number. | Code that reads these events with a model that refuses unknown fields, or that passes them on to a browser as they are. | Accept the new fields. `judged` holds the judge's reasons, which can quote your tenant's data: decide what your browser is sent. |
| **One dispatch can leave two records**, when a cascade begins with a `Vote`. | Code that adds up cost from the records, once you use that arrangement. | Add up only the records whose `within` is empty. The others are already counted in them. |

A `Cascade` of two members with your own `check` accepts, rejects and moves up as it did in 0.25.0.

## 2. What is new

See [the harness guide](../../harness.md), section 15, for when to use which, and `examples/worker_patterns.py` for one
that runs.

- **`Vote`**: several attempts at one task, none seeing another. The answer more than half of them give is returned. It
  can be one model several times, or several models. `Same` says how two reports are compared.
- **`BestOf`**: several attempts, each marked by a `Judge`; the one that meets the most criteria is returned. For work with
  many good answers, such as a summary, where no two would agree.
- **`Judge`**: says whether a report meets the criteria you write, by what the worker's tools returned. Give it to a
  `Cascade` as its `check`. Try it on reports you know are right and wrong before you rely on it.
- **Longer cascades.** A `Cascade` takes any number of members. With `tries`, a member whose report is rejected tries again
  with the reasons before the task moves up; `max_tries` limits the attempts in all. `tries` is 1 unless you set it.
- **A cascade can begin with a `Vote`**, and its check reads the majority's answer too.
- **`Checked.evidence`**: your own `check` function is now given what the worker's tools returned.
- **`worker_spec(temperature=...)`** sets one worker's temperature. It stays 0 unless you set it.

```python
from rag_wright.harness import Cascade, Judge

pattern = Cascade(
    {"cheap": CHEAP, "strong": STRONG},  # ids of your registered model profiles
    check=Judge({"supported": "Every ticket in the report was returned by a tool."}, model_id=JUDGE),
    tries=2,
    repeat_safe=True,  # only when doing the task more than once is safe
)
```

Give the judge a model that none of the members runs on, since a model tends to miss its own mistakes. With no
`model_id` the decision model judges alone and gives no reasons, so a member that tries again is told only what it missed.

Every attempt can change things through its tools, and the changes of an attempt whose answer is not used still stand.
Say `repeat_safe=True` only when that is safe.

## 3. Fixed in the examples

The examples are in the repository, not in the installed package, so a product that copied one takes these by hand.

- **`examples/harness_quickstart.py`**: a question about similar faults could stop to ask which sites the tickets were
  from, and the script then printed an empty line. `find_similar_faults` now returns the tickets under their site, the
  report keeps them that way, and `said(run)` prints the question when a run stops on one.
- **`examples/chat_with_views_data/faults.html`** reads the new shape and shows each ticket's site.

## 4. Upgrading

1. Bump `rag-wright` to `0.26.0` (or pull `main` for an editable install), then `uv lock` and `uv sync`.
2. If you read `dispatch` or `member` events, check them against section 1.
