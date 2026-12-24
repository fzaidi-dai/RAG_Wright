"""The spending limit of one benchmark campaign, kept in a file so every process of it shares one limit.

A call holds its worst-case cost before it is sent, and is refused when that could pass the limit. Its real cost replaces
the hold afterwards. A hold whose real cost is never learned (a crash, a timeout, a provider that reports none) stays, so
the total can read too high and never too low.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import openai
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import get_buffer_string

from rag_wright.api import profile_for

#: Characters per token, low on purpose: a hold must not be smaller than the call.
CHARS_PER_TOKEN = 2.5


class LimitReached(RuntimeError):
    """The next call could pass the campaign's limit, so it was not sent."""


class RunLimitReached(RuntimeError):
    """This run has spent what one run may. The campaign goes on."""


class Ledger:
    """What a campaign may spend, and what it has. `limit_usd` is fixed when the file is made."""

    def __init__(self, path: Path, limit_usd: float | None = None) -> None:
        self.path = path
        if limit_usd is None and not path.exists():
            raise FileNotFoundError(f"no ledger at {path}: a campaign is started with its limit")
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._open()) as db:
            db.execute("CREATE TABLE IF NOT EXISTS campaign (only INTEGER PRIMARY KEY CHECK (only = 1), usd REAL)")
            db.execute("CREATE TABLE IF NOT EXISTS charges (id INTEGER PRIMARY KEY, run TEXT, what TEXT, held REAL, "
                       "actual REAL)")
            if limit_usd is not None:
                db.execute("INSERT OR IGNORE INTO campaign VALUES (1, ?)", (limit_usd,))
            self.limit_usd: float = db.execute("SELECT usd FROM campaign").fetchone()[0]
        if limit_usd is not None and limit_usd != self.limit_usd:
            raise ValueError(f"this campaign's limit is ${self.limit_usd}, not ${limit_usd}: start another campaign")

    def _open(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=30, isolation_level=None)

    def hold(self, run: str, what: str, usd: float) -> int:
        """Set `usd` aside, or raise `LimitReached`."""
        with closing(self._open()) as db:
            db.execute("BEGIN IMMEDIATE")  # one process at a time between the reading and the writing
            spent = db.execute("SELECT COALESCE(SUM(COALESCE(actual, held)), 0) FROM charges").fetchone()[0]
            if spent + usd > self.limit_usd:
                db.execute("ROLLBACK")
                raise LimitReached(f"{what} could cost ${usd:.4f}; ${spent:.4f} of ${self.limit_usd} is spent or held")
            charge = db.execute("INSERT INTO charges (run, what, held) VALUES (?, ?, ?)", (run, what, usd)).lastrowid
            db.execute("COMMIT")
        return int(charge or 0)

    def settle(self, charge: int, usd: float) -> None:
        with closing(self._open()) as db:
            db.execute("UPDATE charges SET actual = ? WHERE id = ?", (usd, charge))

    def spent(self, run: str | None = None) -> float:
        """What is spent or held, in all or by one run."""
        where, given = ("WHERE run = ?", (run,)) if run else ("", ())
        with closing(self._open()) as db:
            return db.execute(f"SELECT COALESCE(SUM(COALESCE(actual, held)), 0) FROM charges {where}", given).fetchone()[0]

    def known(self, run: str) -> float:
        """What this run is known to have spent, without what is set aside."""
        with closing(self._open()) as db:
            return db.execute("SELECT COALESCE(SUM(actual), 0) FROM charges WHERE run = ?", (run,)).fetchone()[0]

    def calls(self, run: str) -> int:
        with closing(self._open()) as db:
            return db.execute("SELECT COUNT(*) FROM charges WHERE run = ?", (run,)).fetchone()[0]

    def unsettled(self) -> float:
        """The part of `spent` that is only held: its real cost is not known."""
        with closing(self._open()) as db:
            return db.execute("SELECT COALESCE(SUM(held), 0) FROM charges WHERE actual IS NULL").fetchone()[0]


class PayFirst(BaseCallbackHandler):
    """Put on a chat model, makes each of its calls hold its cost first. `run_limit_usd` also ends one run that has spent
    that much: it is checked before a call, so a run can pass it by the cost of one call. It counts only known costs: one
    call that timed out, set aside at its highest cost, must not end a run that has spent almost nothing."""

    raise_error = True  # LangChain logs and ignores a handler's error otherwise, and the call would be sent
    run_inline = True

    def __init__(self, ledger: Ledger, run: str, model_id: str, run_limit_usd: float | None = None) -> None:
        self.ledger, self.run, self.model_id, self.run_limit_usd = ledger, run, model_id, run_limit_usd
        #: Replies cut at the output limit: the setting's doing, not the model's.
        self.cut = 0
        self._open: dict[Any, int] = {}

    def on_chat_model_start(self, serialized: Any, messages: list, *, run_id: Any, **kwargs: Any) -> None:
        asked = kwargs.get("invocation_params") or {}
        most = asked.get("max_completion_tokens") or asked.get("max_tokens")
        if not most:
            raise ValueError(f"{self.model_id} was called with no output limit, so its cost has no bound")
        if self.run_limit_usd is not None and self.ledger.known(self.run) >= self.run_limit_usd:
            raise RunLimitReached(f"stopped: it had spent the ${self.run_limit_usd} one run may")
        said = sum(len(get_buffer_string(batch)) for batch in messages) + len(str(asked.get("tools") or ""))
        usd = profile_for(self.model_id).expected_cost(int(said / CHARS_PER_TOKEN), most)
        if usd is None:
            raise ValueError(f"{self.model_id} has no price, so its cost has no bound")
        self._open[run_id] = self.ledger.hold(self.run, self.model_id, usd)

    def on_llm_end(self, response: Any, *, run_id: Any, **kwargs: Any) -> None:
        charge = self._open.pop(run_id, None)
        cost = _reported_cost(response)
        self.cut += any(g.message.response_metadata.get("finish_reason") == "length"
                        for batch in response.generations for g in batch)
        if charge is not None and cost is not None:
            self.ledger.settle(charge, cost)

    def on_llm_error(self, error: BaseException, *, run_id: Any, **kwargs: Any) -> None:
        charge = self._open.pop(run_id, None)
        if charge is not None and isinstance(error, openai.APIStatusError):
            self.ledger.settle(charge, 0.0)  # refused by the provider, so not billed; a timeout may have been


def _reported_cost(response: Any) -> float | None:
    cost = ((response.llm_output or {}).get("token_usage") or {}).get("cost")
    for generation in (g for batch in response.generations for g in batch):
        if cost is None:
            cost = (generation.generation_info or {}).get("cost")
    return None if cost is None else float(cost)
