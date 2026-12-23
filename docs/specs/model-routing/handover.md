# MR-2: can the frontier model finish what a cheap one failed?

Measured 2026-12-24 with `scripts/measure_handover.py`: 34 runs, 118 model calls, $0.80.

**Yes. Gemini finished all 25 handed-over runs correctly, from a brief or from the full history.** It also undid the
changes a wrong attempt had left, and never repeated one that already stood. The brief should carry what the failed
attempt's tools returned: without that, the handover cost more than starting again.

## What was run

Ten shrinkage reports; every failing batch goes on hold. One right answer, checked in code: the report, and what is on
hold at the end. The cheap attempts were made to fail, so this says nothing about how often they fail by themselves.

| Attempt | DeepSeek V4.1 Flash | Qwen4 35B |
|---|---|---|
| `stopped` after 3 calls | all holds made, no report | 2 reports read, nothing held |
| `wrong`: two rules left out | reported and held 2 of 3 | ran out of its 8 calls: a second `stopped`, not a wrong answer |
| `extra`: told the wrong test counts | held 2 good batches and missed 1 | not run |

## Results

Mean of each group, Gemini only:

| Gemini starts from | Attempt | Right | Model calls | Cost | Time |
|---|---|---|---|---|---|
| the task alone | none | 2 of 2 | 4.0 | $0.026 | 21 s |
| brief | `stopped` | 4 of 4 | 3.5 | $0.026 | 19 s |
| brief | `wrong` | 4 of 4 | 4.8 | $0.032 | 20 s |
| brief | `extra` | 3 of 3 | 5.0 | $0.037 | 26 s |
| brief with tool results | `extra` | 3 of 3 | 4.0 | $0.032 | 19 s |
| full history | `stopped` | 4 of 4 | 2.0 | $0.023 | 13 s |
| full history | `wrong` | 4 of 4 | 2.2 | $0.024 | 14 s |
| full history | `extra` | 3 of 3 | 3.0 | $0.030 | 14 s |

- **A plain brief saves nothing.** Gemini read all ten reports again every time.
- **Adding the tool results** stopped the re-reading and cut the cost by about 15%.
- **The full history was cheapest here**, but these histories are short, about 2,000 tokens. A long one is sent again on
  every call and grows without limit. Long histories were not measured.
- **Another model's history is accepted**, also when it is cut off in the middle of a tool call (2 of 2 calls). Its
  reasoning is not in it: LangChain leaves reasoning out of what it sends to an OpenAI-style API.

## What it means for the cascade (WP-4)

The next member gets a brief written by code: the task; why the attempt was not accepted; its report, marked as possibly
wrong; and its tool calls with what they returned, up to a size limit. The list covers changes and reads alike, so the
engine need not know which tools change data. Past the limit, results are dropped and the calls stay, so the next member
knows what to read again.

This corrects the assumption that a brief is always cheaper than the history: it is bounded, not always cheaper.

## Limits

One small task, one frontier model, 2 to 4 runs a group: enough to see failures and large gaps, not small ones. Gemini
was given correct rules each time; a task whose instructions are themselves wrong would fail on any model.
