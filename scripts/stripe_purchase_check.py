"""CR-6 live check (ADR-0162), in a Stripe sandbox: buy credits with Checkout, then spend them over MCP.

Serves, on one local port, the plate inspection desk over MCP (priced, charged by a paywall) and the Stripe webhook
that grants purchased credits into the same ledger. It opens a Checkout Session for a sandbox Price carrying `credits`
metadata, prints its URL for a person to pay with the test card 4242 4242 4242 4242, waits for the webhook to grant
the credits, then makes one MCP call and shows its charge.

Needs `.env`: STRIPE_SECRET_KEY (rk_test_/sk_test_), STRIPE_WEBHOOK_SECRET (from `stripe listen`); and, in another
terminal, `stripe listen --events checkout.session.completed,checkout.session.async_payment_succeeded
--forward-to localhost:4242/stripe/webhook`.

    UV_NO_SYNC=1 uv run python -m scripts.stripe_purchase_check [price_id]
"""

from __future__ import annotations

import asyncio
import dataclasses
import os
import sys
import tempfile
import time
from pathlib import Path

PORT = 4242
ACCOUNT = "acme-sandbox"


def log(message: str) -> None:
    print(message, flush=True)


async def main(price_id: str | None) -> None:
    import stripe
    from dotenv import load_dotenv
    from fastmcp import Client
    from fastmcp.utilities.tests import run_server_async
    from starlette.responses import PlainTextResponse

    import examples.agent_quickstart as desk
    from rag_wright.api import Paywall, SqliteLedger, StripePurchases, build_capability_mcp, stripe_webhook
    from rag_wright.capabilities import manifests as m
    from rag_wright.pack_sdk import Pricing

    load_dotenv()
    key, secret = os.environ.get("STRIPE_SECRET_KEY", ""), os.environ.get("STRIPE_WEBHOOK_SECRET", "")
    if not key.startswith(("rk_test_", "sk_test_")) or not secret.startswith("whsec_"):
        sys.exit("set STRIPE_SECRET_KEY (a test key) and STRIPE_WEBHOOK_SECRET in .env")

    client = stripe.StripeClient(key, http_client=stripe.HTTPXClient())
    if price_id is None:
        prices = await client.v1.prices.list_async({"active": True, "limit": 100})
        priced = [p for p in prices.data if (p.to_dict().get("metadata") or {}).get("credits")]
        if not priced:
            sys.exit("no active sandbox Price has `credits` metadata (plan step 3)")
        price_id = priced[0].id
    price = (await client.v1.prices.retrieve_async(price_id)).to_dict()
    log(f"[check] price {price_id}: {price['metadata'].get('credits')} credits for "
        f"{price['unit_amount'] / 100:.2f} {price['currency'].upper()}")

    os.environ.setdefault("DESK_AGENT_MODEL", "qwen3.8-27b-modal-or")
    desk.register()
    m.MANIFEST_SPECS[desk.SLUG] = dataclasses.replace(
        m.MANIFEST_SPECS[desk.SLUG], pricing=Pricing(per_call=5, metered=True, minimum=1, maximum=200))
    ledger = SqliteLedger(Path(tempfile.mkdtemp()) / "credits.db")
    server = build_capability_mcp(desk.SLUG, resources_for=lambda tenant: None,
                                  scope_for=lambda token: desk.DeskContext(organisation=ACCOUNT, line="line-1"),
                                  paywall=Paywall(ledger=ledger, credits_per_usd=10_000,
                                                  top_up_url=f"http://127.0.0.1:{PORT}/buy"))
    server.custom_route("/stripe/webhook", methods=["POST"])(
        stripe_webhook(StripePurchases(api_key=key, webhook_secret=secret, ledger=ledger, client=client)))

    async def done(request):
        return PlainTextResponse("Paid. Return to the terminal.")

    server.custom_route("/done", methods=["GET"])(done)

    async with run_server_async(server, port=PORT) as url:
        session = await client.v1.checkout.sessions.create_async({
            "mode": "payment", "line_items": [{"price": price_id, "quantity": 1}],
            "client_reference_id": ACCOUNT, "success_url": f"http://127.0.0.1:{PORT}/done"})
        log(f"[check] pay with 4242 4242 4242 4242 at:\n{session.url}")
        started = time.monotonic()
        while (await ledger.balance(ACCOUNT)).available == 0:
            await asyncio.sleep(5)
            log(f"[alive] waiting for payment, {time.monotonic() - started:.0f}s")
        bought = (await ledger.balance(ACCOUNT)).available
        log(f"[check] 1/2 granted {bought} credits to {ACCOUNT} from session {session.id}")

        async with Client(url) as mcp:
            answer = (await mcp.call_tool(desk.SLUG, {"inputs": {
                "question": "How many plates have the Pastry fault?"}})).data
            left = (await mcp.call_tool("credits", {})).data
        log(f"[check] 2/2 desk answered ({answer['status']}): {answer['output']}")
        log(f"[check] charged {bought - left['available']} credits; {left['available']} left, {left['held']} held")
        history = await ledger.history(ACCOUNT)
        log("[check] ledger: " + "; ".join(f"{e.kind} {e.credits}" for e in history))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else None))
