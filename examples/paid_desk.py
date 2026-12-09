"""The plate inspection desk (`examples/agent_quickstart.py`) sold by the call: served over HTTP, paid from prepaid
credits the customer buys with Stripe Checkout (ADR-0162).

- **A price** on the capability: 5 credits a call plus its metered cost, at 10,000 credits a dollar, up to 200.
- **A ledger**, `SqliteLedger` here (a product usually implements `CreditLedger` over its own tenant database).
- **The paywall** on the MCP server: each call held for before it runs, refused with the top-up link when the
  account cannot cover it, charged what it cost; a `credits` tool reads the balance.
- **Purchases**: Stripe's webhook at `/stripe/webhook` grants each paid Checkout Session's credits (each Price's
  `credits` metadata) to the account in its `client_reference_id`.

Run it in a Stripe sandbox (`docs/harness.md`, "Buying credits"), with `.env` holding the model profile's
credentials, `STRIPE_SECRET_KEY` (a test key) and `STRIPE_WEBHOOK_SECRET`, and in another terminal
`stripe listen --events checkout.session.completed,checkout.session.async_payment_succeeded
--forward-to localhost:4242/stripe/webhook`:

    DESK_AGENT_MODEL=<profile id> uv run python -m examples.paid_desk

It serves MCP at `http://127.0.0.1:4242/mcp`, and `http://127.0.0.1:4242/buy` opens a Stripe Checkout page for
the local account (standing in for the product's portal: it is the top-up link a refused call names). One local account, no sign-in: a deployment passes `auth=` and a `scope_for` that reads
the account from the caller's token. Its test is `tests/harness/test_paid_desk_example.py`.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import Any

from rag_wright.api import CreditLedger, Paywall, SqliteLedger, StripePurchases, build_capability_mcp, stripe_webhook
from rag_wright.pack_sdk import Pricing

from examples import agent_quickstart as desk

PRICE = Pricing(per_call=5, metered=True, minimum=1, maximum=200)
CREDITS_PER_USD = 10_000
ACCOUNT = "acme-steel"
PORT = 4242


def serve(ledger: CreditLedger, *, purchases: StripePurchases | None = None, auth: Any = None,
          scope_for: Any = None, top_up_url: str = f"http://127.0.0.1:{PORT}/buy") -> Any:
    """The desk's MCP server, charged from `ledger`, with Stripe's webhook when `purchases` is given."""
    desk.register(pricing=PRICE)
    server = build_capability_mcp(
        desk.SLUG, auth=auth, resources_for=lambda account: None,
        scope_for=scope_for or (lambda token: desk.DeskContext(organisation=ACCOUNT, line="line-1")),
        paywall=Paywall(ledger=ledger, credits_per_usd=CREDITS_PER_USD, top_up_url=top_up_url))
    if purchases is not None:
        from starlette.responses import PlainTextResponse, RedirectResponse

        async def buy(request: Any) -> Any:
            return RedirectResponse(await checkout_link(purchases, request.query_params.get("price"), ACCOUNT), 303)

        async def paid(request: Any) -> Any:
            return PlainTextResponse("Paid. Your credits arrive as soon as Stripe confirms the payment.")

        server.custom_route("/stripe/webhook", methods=["POST"])(stripe_webhook(purchases))
        server.custom_route("/buy", methods=["GET"])(buy)
        server.custom_route("/paid", methods=["GET"])(paid)
    return server


async def checkout_link(purchases: StripePurchases, price_id: str | None, account: str) -> str:
    """A Checkout Session for one package, for `account`: what the product's portal does when a customer buys."""
    client = purchases.client
    if price_id is None:
        prices = await client.v1.prices.list_async({"active": True, "limit": 100})
        price_id = next(p.id for p in prices.data if (p.to_dict().get("metadata") or {}).get("credits"))
    session = await client.v1.checkout.sessions.create_async({
        "mode": "payment", "line_items": [{"price": price_id, "quantity": 1}], "client_reference_id": account,
        "success_url": f"http://127.0.0.1:{PORT}/paid"})
    return session.url


def main() -> None:
    from dotenv import load_dotenv

    load_dotenv()
    if not os.environ.get("DESK_AGENT_MODEL"):
        sys.exit("Set DESK_AGENT_MODEL to a registered engine model profile id.")
    ledger = SqliteLedger(Path(os.environ.get("DESK_LEDGER", Path(tempfile.gettempdir()) / "paid_desk_credits.db")))
    purchases = StripePurchases(api_key=os.environ["STRIPE_SECRET_KEY"], ledger=ledger,
                                webhook_secret=os.environ["STRIPE_WEBHOOK_SECRET"])
    print(f"MCP: http://127.0.0.1:{PORT}/mcp\nBuy credits for {ACCOUNT} (test card 4242 4242 4242 4242): "
          f"http://127.0.0.1:{PORT}/buy", flush=True)
    serve(ledger, purchases=purchases).run(transport="http", host="127.0.0.1", port=PORT)


if __name__ == "__main__":
    main()
