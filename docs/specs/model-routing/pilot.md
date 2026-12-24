# The pilot (MR-4): what running four benchmarks through our harness showed

2026-12-24. Three tasks from each of four public benchmarks, on three models, once: 36 runs, each done by one of our
harness's workers and marked by the benchmark's own grader. How to run it: the `running-model-routing-benchmarks` skill.

**In short:** the machinery works, and MR-5 can start at any time, whole or in part, with one command. The whole of MR-5
would cost about **$90** at measured prices, and up to about $120 if Gemini needs twice what we measured on spreadsheets.
Three tasks a benchmark is too few to rank the models, and nothing here should be read as if it did.

## Results

Passed, of the runs that could be graded, and the mean cost of a run:

| Benchmark | Qwen4 35B | DeepSeek V4.1 Flash | Gemini 4 Neon |
|---|---|---|---|
| BFCL | 1 of 3, $0.0016 | 2 of 3, $0.0012 | 2 of 3, $0.112 |
| mtRAG | 3 of 3, $0.0003 | 3 of 3, $0.0004 | 3 of 3, $0.019 |
| Terminal-Bench 2.0 | 2 of 3, $0.003 | 2 of 3, $0.044 | 3 of 3, $0.189 |
| SpreadsheetBench 2 | 1 of 3, $0.017 | 1 of 2, $0.069 | 0 of 1, over $0.31 |

33 of the 36 runs were graded. The other three, all spreadsheets, were not failures of a model:

- Gemini, `template-09-01`: ended by a fault of ours, since fixed.
- Gemini, `financial-model-04-04`: refused by the $3 limit.
- DeepSeek, `debugging-02-07`: lost to a dropped connection, then stopped by us when redone, as it could change nothing.

Gemini's one graded spreadsheet run was cut at $0.30, the most one run could spend, so it says little about Gemini.

**Spent: $2.05 known, of a limit of $3.** Another $0.80 is set aside for calls that were abandoned and may have been
billed. The limit held: it refused two of Gemini's calls. About $0.30 of the known spending went on runs that our own faults
or the network made us redo.

## What it suggests, to be tested by MR-5

- **The cheap models did 15 of 23 runs, and Gemini 8 of 10.** On these tasks only one, `mailman`, was solved by Gemini and
  by neither cheap model.
- **Qwen was much cheaper than DeepSeek on long work,** 4 times on spreadsheets and 14 on terminal tasks, and faster (2
  minutes against 14 on a spreadsheet). DeepSeek writes about 8 times as many tokens there.
- **Confident wrong answers are real.** Qwen reported the financial model done, and it was wrong. Only a check sees that.
- **The opposite happens too.** DeepSeek finished a workbook correctly and ran out of steps before saying so. A cascade
  would have paid Gemini to do it again.
- **Each cheap model failed a BFCL task by inventing an argument** for a function that takes none, and repeating it after the
  error told it so.
- **One BFCL task failed Qwen and Gemini for its strictness:** it wants an exact ticket text where the user asked for a
  fuller one. Every model meets the same noise.

## What went wrong, and is fixed

| Fault | Effect | Now |
|---|---|---|
| BFCL evaluates a name made from the run's id; one that began with a digit made every call fail, for the reference too | two runs that did nothing were marked passed; about 6 in 10 would have been affected | the name always begins with a letter, with a test |
| Replies were limited to 8,000 tokens, thoughts included | DeepSeek was cut off in the middle of thinking | 24,000, and a cut reply is named in the result |
| Money set aside for a timed-out call counted against the run's own limit | a Gemini run ended after $0.016 | only known costs count there; the campaign's limit still counts all |
| One dropped connection ended a run | two runs of 19 minutes lost | the call is made again |
| Each call was a trace of its own | a run could not be read in Langfuse | one session for each run |

**Fixed since, in the engine (PS-110):** a single model call was abandoned after 60 seconds and made again, whatever the
model. A profile can now allow longer. DeepSeek has 180 seconds: 5 of its 270 calls in the pilot had passed 60. No Qwen
call did, and one of Gemini's, whose other calls all ended within 17 seconds.

## The price of MR-5

260 tasks, three models, twice (1,560 runs), from the means above:

| | Qwen | DeepSeek | Gemini | All |
|---|---|---|---|---|
| BFCL (160 runs a model) | $0.26 | $0.19 | $17.94 | $18.39 |
| mtRAG (160) | $0.04 | $0.06 | $2.97 | $3.07 |
| Terminal-Bench (100) | $0.31 | $4.44 | $18.91 | $23.66 |
| SpreadsheetBench 2 (100) | $1.74 | $6.93 | $30.93 or more | $39.60 |
| Models | $2.35 | $11.62 | $70.75 | $84.72 |
| Containers on Modal, and the judge | | | | about $4 |

- **About $90 in all. We suggest a limit of $130,** for Gemini's spreadsheets and for money set aside for abandoned calls.
- **In part:** once instead of twice is about $45; the two cheap models alone, twice, about $17.
- **Time:** about 10 hours for the spreadsheets, three at a time on this machine, mostly DeepSeek; about 3 hours for
  Terminal-Bench, at the same time. It can be stopped and continued.
- These come from one to three runs a cell, so any one of them can be off by half or more.
