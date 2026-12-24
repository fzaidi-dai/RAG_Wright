# Draft issue for `quickjs-rs`

**Not needed: fixed in quickjs-rs 0.4.0 (2026-12-10), so it was not sent.** Checked 2026-12-25 with the script below: 0.2.4,
0.2.6 and 0.3.0 raise `DeadlockError`, 0.4.0 raises `TimeoutError` (their item 68). `langchain-quickjs` 0.4.3, the latest,
still requires quickjs-rs below 0.4.0, so the engine keeps its workaround (`naming_its_limit`, PS-115) until PS-119.
Everything below the line is the draft as it was.

---

**Title:** `eval_async` raises `DeadlockError` instead of `TimeoutError` when the deadline passes after an `await`

**Versions:** quickjs-rs 0.2.4, Python 3.12, macOS (arm64)

**What happens**

When a script passes its deadline before its first `await`, `eval_async` raises `TimeoutError`, as documented. When it
passes the deadline after an `await` on an async host function, it raises `DeadlockError` instead.

**To reproduce**

```python
import asyncio
from quickjs_rs import Runtime

async def main():
    with Runtime() as runtime, runtime.new_context(timeout=0.5) as context:
        @context.function(name="read", is_async=True)
        async def read():
            return 1

        for code in ("while (true) {}", "await read(); while (true) {}"):
            try:
                await context.eval_async(code)
            except Exception as error:
                print(f"{code!r}: {type(error).__name__}: {error}")

asyncio.run(main())
```

```
'while (true) {}': TimeoutError: interrupted
'await read(); while (true) {}': DeadlockError: eval_async's top-level promise is pending but no async host calls are in
flight. Did you forget to register a function as async (is_async=True)? Or is a JS Promise missing its resolver?
```

**Expected**

`TimeoutError` in both cases.

**Why it seems to happen**

After the host call settles, the rest of the script runs inside `run_pending_jobs()`. The interrupt handler stops that
job at the deadline, but the top-level promise is left pending. The driving loop in `context.py` then finds a pending
promise and no pending host tasks, and raises `DeadlockError` without looking at the deadline. We read this from the
source and have not tested a patch.

**Suggested fix**

In the driving loop, before raising `DeadlockError`, raise `TimeoutError` if `time.monotonic() >= deadline`.

**Why it matters**

`langchain-quickjs` passes this message to the model. A model told to look for a missing resolver tries to fix a
promise, when it should do less work in one program.
