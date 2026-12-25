# Does a second try on a cheap model pay? (WP-10b)

2026-12-25. When a judge rejects a cheap model's answer, should the same model try again, or should the task go straight to
a strong model? Measured with `eval/model_routing/second_try.py`: 80 single requests from BFCL (choose the functions, fill
in the arguments), on Qwen4 35B and DeepSeek V4.1 Flash. Each one's judge was the decision model, then the other cheap
model. A rejected answer went both ways: back to the same model, and to Gemini 4 Neon, with the engine's own wording.
459 model calls, $0.46.

## In short

- **A second try is almost free**: $0.0007 with its judgement, against $0.024 for Gemini, 37 times more.
- **It corrected 5 of the 7 real mistakes.** Gemini corrected 6 of the 7.
- **The judge was the weak part.** Of 16 answers it rejected, 7 were right already. After the judge's
  mistaken reasons the second try ended right in 1 of the 7, and Gemini in 2.
- **Three second tries lost calls that were right**, because of how we asked for a correction. Fixed since (WP-10c, below).

## The 16 rejected answers

The benchmark's checker marked every answer. We then read all 16, because its expected answer is not always right: it wants
$108 as 108 where the function's description asks for cents, and a year the request never gave. The hand reading was done
by the agent that ran the measurement, and two of the seven "right already" are arguable (`parallel_multiple_21`, `_148`).

| What the first answer was | Answers | Second try right | Gemini right |
|---|---|---|---|
| really wrong | 7 | 5 | 6 |
| right already | 7 | 1 | 2 |
| no right answer exists (a year, a genre not on offer) | 2 | - | - |
| **By the checker alone, all 16** | 16 | 5 | 7 |

- **The judge accepted only 3 of the 5 corrected answers**, so the other two would still have gone to Gemini.
- **By the checker, trying again first ended as well as going straight to Gemini** (7 of 16 right each way) and cost 18% less
  for each rejected answer ($0.0196 against $0.0238). The saving is small because 12 of the 16 still moved up.

## The judge

| Answers of | Judged by (after the decision model) | Rejected | Of them right already |
|---|---|---|---|
| Qwen4 35B | DeepSeek V4.1 Flash | 13 | 7 |
| DeepSeek V4.1 Flash | Qwen4 35B | 3 | 0 |

Both models did the same tasks about equally well (69 and 71 of 80 right by the checker), so most of the difference is the
judge. DeepSeek as judge rejected `5` where the description says float, and a price limit of 300 for "less than $300". Those
are points of form a check in code settles better. The judge accepted 9 answers the checker marked wrong; in 7 of them the
checker is too strict, and 2 are doubtful (a guessed year, a genre left out without saying so).

## What it means

1. **`tries=2` is worth setting on a cheap member, with a judge you have tested.** It costs almost nothing beside a strong
   model.
2. **Test the judge first, on answers you know are right.** One that rejects right answers costs more than any second try
   saves, and it damages them.
3. **Settle form in code** (`Judge(check=...)`): types, required fields, allowed values. Leave meaning to the judge.
4. **Our wording was wrong, and is fixed (WP-10c).** A model asked to correct its report sent back only the corrected call in 3 of the 13 second tries that were not cut off
   (`live_parallel_multiple_10`, `_13`, `_16`). It was told "Correct it and report again"; it is now also told that the
   new report replaces the last one, so it must give all of it. The same three tasks, live, with the same reasons from the
   judge: all three gave the whole report, and two were right. The third differs from the benchmark's answer only by an
   emoji in a message. The figures above are from before this change.

## Limits

- **Three second tries were cut off by our own setting**, a call allowance too small for two tries (since raised):
  `parallel_multiple_21` and `_145`, which were right already, and `live_multiple_766`, which has no right answer. None is
  a real mistake, so "5 of 7 corrected" stands. "1 of 7 kept right" could be up to 3.
- Seven real mistakes are few: "5 of 7" could truly be anything from about a third to nearly all.
- The tasks are short and run no tools. Long work with many tool calls may differ.
- The two cheap models had different judges, so their figures do not compare the two as workers.
- Gemini was given the same brief as in a cascade, the judge's mistaken reasons included. Without them it might have kept
  more of the right answers right.
