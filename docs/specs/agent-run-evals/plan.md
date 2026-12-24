# Evals from failed runs: plan and ledger

**Status:** COMPLETE 2026-12-25 (approved 2026-12-24). EF-1 to EF-5 done.

**Goal:** a run judged wrong becomes a test case, so a fix is proven and the same mistake cannot return unnoticed.
**Reuse:** run records and verdicts (ADR-0169), and the eval toolkit (`GoldSet`, `arun_eval`, `EvalReport`). No new dependency.

## Rules
- A failed run is only a **candidate**. The expected result comes from a person or a check in code, never from a model's own output.
- A tenant's runs make evals for that tenant only. Mixing tenants needs `cross_tenant_use` to be true on every segment of every run used.
- Case sets are `local_only`, and each case names its run, so deleting a tenant's data can delete its cases too.
- The engine supplies the mechanism. What counts as "right" is the product's to say.

## Tasks (one at a time, each approved by you)
- **EF-1 Collect candidates.** *(done 2026-12-24)* From runs whose last verdict is "failed": the request, any earlier turns, the final answer, the verdict and its reason, and a link to the full record. Repeats of one request are grouped.
  - Done when: it works on both stores; runs nobody has judged are never included; one tenant's runs never reach another's set.
- **EF-2 Turn candidates into cases.** *(done 2026-12-24)* Export them for a reviewer, who gives the expected result or names a check; load them back as a `GoldSet`. Runs judged "passed" can be added, to catch regressions.
  - Done when: a case with no expected result is refused; editing and reloading keeps case ids stable.
- **EF-3 Run the agent on the cases.** *(done 2026-12-24)* Each case goes through the product's own agent (`AgentDoor`) under `arun_eval`, with earlier turns restored and a spending cap for the whole eval.
  - Done when: a tool that changes data cannot run unless the product allows it; a stopped or paused run is reported as such, not as a wrong answer.
- **EF-4 Compare before and after.** *(done 2026-12-24)* Score by the product's check or an existing scorer, over repeats, and list what was fixed, what broke and what is unstable. Some cases are held back while fixing.
  - Done when: a planted fix and a planted regression are both reported correctly.
- **EF-5 Prove it live, and document it.** *(done 2026-12-25)* Plant a fault in the sample agent, record and judge its runs, build the cases, fix the fault, and show the eval go from failing to passing. Update `docs/evals.md` and the `creating-evals` skill.

## Cost
- EF-1 to EF-4 use scripted models: $0. EF-5: about 5 cases, before and after, roughly 50 calls and $0.10, with a hard cap of $0.25. I will confirm the exact count with you first.

## Decisions (2026-12-24)
1. **Tools during an eval:** tools that only read run live on the product's test data; tools that change data are blocked
   unless the product allows them. Replaying recorded results fails as soon as a fixed agent asks something new.
2. **Reviewers work in a spreadsheet or a JSONL file.** A review screen belongs to the product.
3. **Left out:** automatic fixing and prompt optimisation (GEPA); both need these evals first.

## The live proof (EF-5, 2026-12-24)
The plate inspection desk on `deepseek-v4.1-flash`; the planted fault: its tool gave the first 1,000 of 1,941 plates.
Recorded and judged 5 runs: 3 wrong, 2 right, as the data says. Eval before the fix failed (the 3 wrong in both repeats),
after it passed. Compared: 3 `fixed`, 2 `still_right`, nothing broke, no errors. 76 calls and $0.0093, after a first run of 3
calls and $0.0012. `tests/harness/test_harness_agent_eval_live.py`.

## Found while building
- **A program that reads many rows is slow** (EF-5, carded as PS-114): the live test took 9 min 46 s, and its model calls
  about 4 s a run.
- **A turn is what is judged, not a run** (EF-1). In a chat a complaint can come after the conversation went on, so a verdict
  may name its turn, and the record is read only up to the verdict.
- **What was asked is recorded as such** (EF-1). The harness puts messages of its own into a conversation, so the first
  user message found is not always the person's.
- **An answer judged right is not an expected result either** (EF-2). A verdict may come from a model, and one right answer
  may not be the only one, so the reviewer completes those rows too.
- **A tool is refused until the product names it** (EF-3). The engine cannot tell which tools change data, so it does not
  guess, and a tool added later is refused too.
- **A stopped turn read back as complete** in a chat whose earlier turn was answered (EF-3, fixed): `outcome_of` looked at the
  whole conversation, and now at the turn.
- **A case is fixed or broken only when every repeat agrees** (EF-4), and one whose run gave no answer is neither. The
  comparison is in the eval toolkit, not the harness, so it serves any capability's eval.
- **No CSV is written** (EF-2). A program that opens one runs text that begins with `=`, and a run's text is not trusted.
