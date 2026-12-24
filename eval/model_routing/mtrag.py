"""mtRAG, with the passages given: answer the last question of a conversation from them, graded by a judge model.

The prompts, how an answer is read from the judge's words and how the two verdicts combine are the benchmark's, used
unmodified from the downloaded repository. Its third measure (RAGAS faithfulness) is left out: it needs many calls for
each answer. The judge is ours (`judge.MODEL`), so the scores do not compare with the published ones.
"""

from __future__ import annotations

import json
import sys
from functools import cache
from pathlib import Path
from typing import Any

from eval.model_routing import judge
from eval.model_routing.ledger import Ledger
from eval.model_routing.worker import Row, Worker

ROOT = Path("data/model_routing/mtrag")
#: The benchmark gives a score from 0 to 1 and no pass mark. This one is ours; the score is kept, so it can be moved.
PASS = 0.7
PROMPT = ("You answer the last question of a conversation, using only the passages given with it. Be complete and brief. "
          "If the passages do not hold the answer, say that you do not have the information, and answer the part they do "
          "hold, if any. Report `done` with your reply to the user in `answer`; a reply that the information is missing is "
          "also `done`.")


@cache
def tasks() -> dict[str, dict[str, Any]]:
    lines = (ROOT / "mtrag-human/generation_tasks/reference.jsonl").read_text().splitlines()
    return {task["task_id"]: task for task in map(json.loads, lines)}


def source(task: str) -> str:
    return task.split("<::>")[0]


def says(task: dict[str, Any]) -> str:
    passages = "\n\n".join(f"[passage {n}]\n{c['text']}" for n, c in enumerate(task["contexts"], 1)) or "(none was found)"
    talk = "\n".join(f"{turn['speaker']}: {turn['text']}" for turn in task["input"])
    return f"Passages:\n\n{passages}\n\nConversation:\n\n{talk}"


async def run(row: Row, ledger: Ledger, *, run_limit_usd: float | None = None, model: Any = None) -> Row:
    """The answer, in `detail`. It is graded later, with the others (`grade`)."""
    report = await Worker(row, ledger, prompt=PROMPT, calls=6, run_limit_usd=run_limit_usd, model=model).ask(
        says(tasks()[row.task]))
    if report is None or not report.answer.strip():
        row.failed(f"no answer ({row.outcome})")
    else:
        row.detail = {"answer": report.answer}
    return row


def _benchmark() -> Any:
    folder = str(ROOT / "scripts/evaluation")
    if folder not in sys.path:
        sys.path.append(folder)
    import judge_utils

    return judge_utils


def questions(answers: dict[str, tuple[str, str]]) -> dict[str, str]:
    """The judge's questions for `{run: (task, answer)}`: how good each answer is, and whether it says it cannot answer."""
    import pandas

    theirs = _benchmark()
    asked: dict[str, str] = {}
    for run_id, (task_id, answer) in answers.items():
        task = tasks()[task_id]
        inquiry = theirs.extract_conversation(task["input"])
        before, now = theirs.split_conversation(inquiry)
        frame = pandas.DataFrame([{"inquiry": inquiry, "response": answer, "previous_conversation": before,
                                   "current_question": now, "document": theirs.extract_document_texts(task["contexts"]),
                                   "reference_answer": theirs.extract_reference(task["targets"])}])
        asked[f"{run_id}-quality"] = theirs.format_conversation_radbench(frame)[0]
        asked[f"{run_id}-idk"] = theirs.format_idk_judge(frame)[0]
    return asked


def score(task_id: str, quality: str, idk: str) -> float:
    """The benchmark's own combination (`get_idk_score`): declining is right only when there is no answer to give."""
    theirs = _benchmark()
    declined = theirs.first_token_idk(idk) == 1
    if tasks()[task_id]["Answerability"][0] in ("UNANSWERABLE", "CONVERSATIONAL"):
        return float(declined)
    return 0.0 if declined else theirs.extract_rating(quality)


async def grade(rows: list[Row], ledger: Ledger, kept: Path, **waiting: Any) -> None:
    """Judge every answer that has no verdict yet; when a batch is still out, only the answers in it. One the judge
    failed stays ungraded, never failed."""
    out = judge.asked(kept)
    waiting_for = {row.run: row for row in rows if row.passed is None and row.detail.get("answer")
                   and (out is None or f"{row.run}-idk" in out)}
    said = await judge.ask(questions({r.run: (r.task, r.detail["answer"]) for r in waiting_for.values()}), ledger, kept,
                           **waiting)
    for run_id, row in waiting_for.items():
        quality, idk = said.get(f"{run_id}-quality"), said.get(f"{run_id}-idk")
        if quality and idk:
            row.score = score(row.task, quality, idk)
            row.passed = row.score >= PASS
            row.detail |= {"quality": quality, "idk": idk}
