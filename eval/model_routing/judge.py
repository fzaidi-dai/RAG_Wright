"""The judge model, asked in one batch: about half the price, and the answers come back within minutes to a day.

The batch's id is kept in a file before anything waits on it, so a campaign that stops meanwhile collects the same batch
and never pays for a second.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any

import httpx

from eval.model_routing.ledger import CHARS_PER_TOKEN, Ledger

MODEL = "openai/gpt-5.6-luna-pro:batch"
#: Dollars per million tokens, input and output, read from OpenRouter on 2026-12-24.
PRICE = (0.10, 0.60)
MAX_TOKENS = 6000
URL = "https://openrouter.ai/api/v1/batches"
_ENDED = ("completed", "failed", "cancelled", "expired")


def asked(kept: Path) -> set[str] | None:
    """The ids in the batch that is still out, or None when there is none."""
    return set(json.loads(kept.read_text())["asked"]) if kept.exists() else None


async def ask(questions: dict[str, str], ledger: Ledger, kept: Path, *, wait_s: float = 3600, every_s: float = 15,
              transport: Any = None) -> dict[str, str]:
    """`{id: answer}` for `{id: question}`, without the ones the judge failed. Raises `TimeoutError` when the batch has not
    finished in `wait_s`: call again to collect it."""
    if not questions:
        return {}
    key = {"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}"}
    async with httpx.AsyncClient(headers=key, timeout=60, transport=transport) as web:
        if not kept.exists():
            await _submit(web, questions, ledger, kept)
        state = json.loads(kept.read_text())
        if set(state["asked"]) != set(questions):
            raise ValueError(f"{kept} holds a batch with other questions: collect or remove it first")
        batch = await _ended(web, state["id"], wait_s, every_s)
    cost = (batch.get("usage") or {}).get("cost")
    if cost is not None or batch["status"] == "failed":
        ledger.settle(state["charge"], float(cost or 0.0))
    return {one["custom_id"]: text for one in batch.get("results") or [] if (text := _text(one))}


async def _submit(web: httpx.AsyncClient, questions: dict[str, str], ledger: Ledger, kept: Path) -> None:
    most = sum(len(q) / CHARS_PER_TOKEN * PRICE[0] + MAX_TOKENS * PRICE[1] for q in questions.values()) / 1_000_000
    charge = ledger.hold("judge", MODEL, most)
    body = {"endpoint": "/v1/chat/completions", "model": MODEL, "requests": [  # OpenRouter reads `requests` last
        {"custom_id": name, "body": {"messages": [{"role": "user", "content": text}], "max_tokens": MAX_TOKENS}}
        for name, text in questions.items()]}
    answer = await web.post(URL, json=body)
    if answer.is_error:
        ledger.settle(charge, 0.0)
        raise RuntimeError(f"the judge's batch was refused ({answer.status_code}): {answer.text[:300]}")
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps({"id": answer.json()["id"], "charge": charge, "asked": sorted(questions)}))


async def _ended(web: httpx.AsyncClient, batch_id: str, wait_s: float, every_s: float) -> dict[str, Any]:
    began = time.monotonic()
    while True:
        said = await _look(web, batch_id)
        print(f"[judge] {said['status']} {said.get('request_counts') or ''} {time.monotonic() - began:.0f}s", flush=True)
        if said["status"] in _ENDED:
            return said
        if time.monotonic() - began > wait_s:
            raise TimeoutError(f"the judge's batch {batch_id} is still {said['status']}")
        await asyncio.sleep(every_s)


async def _look(web: httpx.AsyncClient, batch_id: str) -> dict[str, Any]:
    """The batch, or a status saying the look failed: a busy server says nothing about the batch, so it is asked again."""
    try:
        answer = await web.get(f"{URL}/{batch_id}")
    except httpx.TransportError as error:
        return {"status": f"unknown ({type(error).__name__})"}
    if answer.status_code == 429 or answer.is_server_error:
        return {"status": f"unknown ({answer.status_code})"}
    answer.raise_for_status()
    return answer.json()


def _text(one: dict[str, Any]) -> str:
    body = (one.get("response") or {}).get("body") or {}
    return ((body.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
