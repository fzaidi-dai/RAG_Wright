"""Run a routing campaign: tasks from four public benchmarks, each done by our harness's worker on each model, graded by
the benchmark's own grader, under a spending limit that holds across every process.

    uv run python -m eval.model_routing.run plan   pilot --take 3
    uv run python -m eval.model_routing.run run    pilot --take 3 --limit-usd 3 --run-limit-usd 0.25
    uv run python -m eval.model_routing.run grade  pilot        # mtRAG's answers, judged in one batch
    uv run python -m eval.model_routing.run report pilot

A campaign is a folder, `data/model_routing/runs/<name>`: its ledger, whose limit is set once, and a line for each run.
`run` does only what is missing, so it can be stopped, repeated, or first run in part (`--bench`, `--model`, `--half`,
`--take`, `--repeats`) and later in full.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from eval.model_routing import bfcl, harbor_bench, mtrag, sample
from eval.model_routing.ledger import Ledger, LimitReached
from eval.model_routing.worker import Row

RUNS = Path("data/model_routing/runs")
MODELS = ("mr_test-qwen4-35b", "mr_test-deepseek-flash", "mr_test-gemini-4-neon")
#: How many runs of each benchmark go at once: the containers of `sheets` are on this machine and take up to 3 GB each.
AT_ONCE = {"bfcl": 6, "mtrag": 6, "terminal": 4, "sheets": 3}


class Campaign:
    def __init__(self, name: str, limit_usd: float | None = None, root: Path = RUNS) -> None:
        self.folder = root / name
        self.folder.mkdir(parents=True, exist_ok=True)
        self.ledger = Ledger(self.folder / "ledger.db", limit_usd)
        self.file = self.folder / "rows.jsonl"

    def rows(self) -> list[Row]:
        """The last word on each run: a run done again, or graded later, has a newer line."""
        lines = self.file.read_text().splitlines() if self.file.exists() else []
        return list({row.key: row for row in (Row(**json.loads(line)) for line in lines)}.values())

    def keep(self, row: Row) -> None:
        with self.file.open("a") as file:
            file.write(json.dumps(row.record()) + "\n")

    def missing(self, wanted: Iterable[Row]) -> list[Row]:
        done = {row.key for row in self.rows() if not row.broke}
        return [row for row in wanted if row.key not in done]


def wanted(benches: list[str], models: list[str], halves: list[str], take: int | None, repeats: int) -> list[Row]:
    """In an order that gives every benchmark and model something early, should the money run out."""
    tasks = sample.load()
    return [Row(bench, task, model, repeat)
            for repeat in range(repeats)
            for n in range(max(len(tasks[b][h]) for b in benches for h in halves))
            if take is None or n < take
            for bench in benches for half in halves for task in tasks[bench][half][n:n + 1]
            for model in models]


async def one(row: Row, campaign: Campaign, run_limit_usd: float | None) -> Row:
    if row.bench == "bfcl":
        return await bfcl.run(row, campaign.ledger, run_limit_usd=run_limit_usd)
    if row.bench == "mtrag":
        return await mtrag.run(row, campaign.ledger, run_limit_usd=run_limit_usd)
    bench = {"terminal": harbor_bench.TERMINAL, "sheets": harbor_bench.SHEETS}[row.bench]
    return await harbor_bench.run(row, campaign.ledger, bench, campaign.folder / "jobs", run_limit_usd=run_limit_usd)


async def run(campaign: Campaign, rows: list[Row], run_limit_usd: float | None, do: Any = one) -> None:
    """Every row, a few of each benchmark at once. The first one the limit refuses is the last one started."""
    gates = {bench: asyncio.Semaphore(count) for bench, count in AT_ONCE.items()}
    refused = asyncio.Event()
    done = 0

    async def go(row: Row) -> None:
        nonlocal done
        async with gates[row.bench]:
            if refused.is_set():
                return
            try:
                row = await do(row, campaign, run_limit_usd)
            except LimitReached as error:
                print(f"[run] {error}", flush=True)
                refused.set()
                return
            except Exception as error:  # noqa: BLE001 - one run that breaks must not lose the others
                row.outcome = f"error: {type(error).__name__}: {error}"[:400]
            campaign.keep(row)
            if row.broke and "LimitReached" in row.outcome:
                refused.set()
            done += 1
            print(f"[run] {done}/{len(rows)} {row.bench} {row.task[:40]} {row.model} {_verdict(row)} {row.outcome[:90]} "
                  f"{row.calls} calls ${row.usd:.4f} {row.seconds:.0f}s | campaign ${campaign.ledger.spent():.3f} of "
                  f"${campaign.ledger.limit_usd}", flush=True)

    await asyncio.gather(*(go(row) for row in rows))
    if refused.is_set():
        print(f"[run] stopped by the limit: {len(rows) - done} not run", flush=True)


def _verdict(row: Row) -> str:
    return "broke" if row.broke else {True: "PASS", False: "fail", None: "to grade"}[row.passed]


def report(campaign: Campaign) -> str:
    """Pass rate and cost by benchmark and model. Broken runs are counted apart, never as failures."""
    of: dict[tuple[str, str], list[Row]] = defaultdict(list)
    for row in campaign.rows():
        of[row.bench, row.model].append(row)
    lines = ["| benchmark | model | runs | passed | to grade | broke | $ per run | calls | tokens in / out | seconds |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for (bench, model), rows in sorted(of.items()):
        ran = [row for row in rows if not row.broke]
        mean = (lambda name: statistics.mean(getattr(row, name) for row in ran)) if ran else (lambda name: 0.0)
        lines.append(f"| {bench} | {model} | {len(rows)} | {sum(row.passed is True for row in ran)} | "
                     f"{sum(row.passed is None for row in ran)} | {len(rows) - len(ran)} | {mean('usd'):.4f} | "
                     f"{mean('calls'):.1f} | {mean('input_tokens'):.0f} / {mean('output_tokens'):.0f} | {mean('seconds'):.0f} |")
    ledger = campaign.ledger
    lines += ["", f"Spent ${ledger.spent():.4f} of ${ledger.limit_usd}, of which ${ledger.unsettled():.4f} is held for calls "
              "whose real cost is not known. Models, containers and the judge are all in it."]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("plan", "run", "grade", "report"))
    parser.add_argument("campaign")
    parser.add_argument("--limit-usd", type=float, help="what the whole campaign may spend; needed once, then fixed")
    parser.add_argument("--run-limit-usd", type=float, help="what one run may spend on its model")
    parser.add_argument("--bench", action="append", choices=tuple(AT_ONCE))
    parser.add_argument("--model", action="append", choices=MODELS)
    parser.add_argument("--half", action="append", choices=sample.HALVES)
    parser.add_argument("--take", type=int, help="the first N tasks of each half")
    parser.add_argument("--repeats", type=int, default=1)
    asked = parser.parse_args()
    load_dotenv()
    os.environ.setdefault("RAG_QUESTION_ENCODER", "off")  # it would load an embedding model no benchmark uses

    if asked.what in ("plan", "run"):
        rows = wanted(asked.bench or list(AT_ONCE), asked.model or list(MODELS), asked.half or ["tuning"], asked.take,
                      asked.repeats)
    if asked.what == "plan":
        for row in rows:
            print(row.bench, row.task, row.model, row.repeat)
        print(f"{len(rows)} runs")
        return
    campaign = Campaign(asked.campaign, asked.limit_usd)
    if asked.what == "run":
        asyncio.run(run(campaign, campaign.missing(rows), asked.run_limit_usd))
    elif asked.what == "grade":
        waiting = [row for row in campaign.rows() if row.bench == "mtrag" and row.passed is None and not row.broke]
        batch = campaign.folder / "judge.json"
        asyncio.run(mtrag.grade(waiting, campaign.ledger, batch))
        for row in waiting:
            campaign.keep(row)
        batch.unlink(missing_ok=True)  # collected and kept: the next grading is a new batch
    print(report(campaign))


if __name__ == "__main__":
    main()
