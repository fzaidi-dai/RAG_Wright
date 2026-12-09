"""CR-7 live (ADR-0162): a real agent capability's long runs on the direct server, over HTTP, charged.

The plate inspection desk, priced, served over streamable HTTP with a paywall on a `SqliteLedger`, on a real model:
one run called as an MCP task (with progress), one started with `wait: false` and followed with its status; each is
charged once, against its own run.
"""

from __future__ import annotations

import asyncio
import dataclasses
import socket

import pytest
from fastmcp import Client
from fastmcp.utilities.tests import run_server_async

import examples.agent_quickstart as desk
from rag_wright.api import Paywall, SqliteLedger, build_capability_mcp
from rag_wright.capabilities import manifests as m
from rag_wright.capabilities import registry as r
from rag_wright.pack_sdk import Pricing

pytestmark = pytest.mark.model


async def test_A_REAL_AGENT_RUNS_AS_AN_MCP_TASK_AND_IN_THE_BACKGROUND_EACH_CHARGED_ONCE(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(m, "MANIFEST_SPECS", {})
    monkeypatch.setattr(r, "_canonical_slugs", set(r.ENGINE_CAPABILITY_SLUGS))
    monkeypatch.setenv("DESK_AGENT_MODEL", "qwen3.8-27b-modal-or")
    desk.register()
    desk.DOORS.clear()
    m.MANIFEST_SPECS[desk.SLUG] = dataclasses.replace(
        m.MANIFEST_SPECS[desk.SLUG], pricing=Pricing(per_call=5, metered=True, minimum=1, maximum=200))
    ledger = SqliteLedger(tmp_path / "credits.db")
    await ledger.grant("acme", 1000, key="checkout-acme")
    server = build_capability_mcp(
        desk.SLUG, resources_for=lambda tenant: None,
        scope_for=lambda token: desk.DeskContext(organisation="acme", line="line-1"),
        paywall=Paywall(ledger=ledger, credits_per_usd=10_000, top_up_url="https://portal.example.com/credits"))
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    progress: list = []

    async def on_progress(value, total, message):
        progress.append(message)

    async with run_server_async(server, port=port) as url:
        async with Client(url, progress_handler=on_progress) as client:
            task = await client.call_tool(desk.SLUG, {"inputs": {"question": "How many plates have the Pastry fault?"}},
                                          task=True)
            tasked = (await task.result()).data
            started = (await client.call_tool(desk.SLUG, {"inputs": {
                "question": "Which fault is most common?"}, "wait": False})).data
            status = started
            for tick in range(120):
                if status["status"] != "running":
                    break
                await asyncio.sleep(2)
                status = (await client.call_tool(f"{desk.SLUG}_status", {"run_id": started["run_id"]})).data
                print(f"[live] background run {tick + 1}/120: {status['status']}", flush=True)

    charges = {e.run_id: e.credits for e in await ledger.history("acme") if e.kind == "charge"}
    balance = await ledger.balance("acme")
    print(f"[live] task: {tasked['output']}; background: {status['output']}; progress events {len(progress)}; "
          f"charges {charges}; available {balance.available}, held {balance.held}", flush=True)
    assert tasked["status"] == "done" and started["status"] == "running" and status["status"] == "done"
    assert set(charges) == {tasked["run_id"], started["run_id"]} and all(c > 5 for c in charges.values())
    assert balance.held == 0 and balance.available == 1000 - sum(charges.values())
