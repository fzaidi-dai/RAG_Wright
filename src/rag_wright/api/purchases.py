"""CR-6 (ADR-0162): credits bought on the product's portal, granted from Stripe's webhook.

The product's portal sells credit packages with Stripe Checkout, one Stripe Price per package, each Price naming the
credits it buys in its metadata (`credits`), and the paying account in the session's `client_reference_id` (the
tenant). Stripe posts `checkout.session.completed` (or, for a payment that settles later,
`checkout.session.async_payment_succeeded`) to the product's webhook; `StripePurchases.fulfil` checks the signature
and grants the session's credits to the account, once per Checkout Session however often Stripe delivers it.
`stripe_webhook` is that endpoint for a Starlette or FastAPI app, or a FastMCP server's `custom_route`.

Needs the `payments` extra (`stripe`).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from rag_wright.api.credits import Balance, CreditLedger

log = logging.getLogger(__name__)

_PAID = ("paid", "no_payment_required")


class PurchaseError(Exception):
    """A paid session the product's settings cannot turn into credits: no account, or a Price without `credits`."""


@dataclass(frozen=True)
class Purchase:
    account: str
    credits: int
    session_id: str
    balance: Balance


def _reference(session: Any) -> str | None:
    return session.get("client_reference_id")


@dataclass(frozen=True)
class StripePurchases:
    """The product's Stripe settings. `api_key` (a restricted `rk_test_`/`rk_live_` key: Checkout Sessions read) and
    `webhook_secret` (`whsec_`) come from the product's environment, never code. `ledger` (one for every tenant) or
    `ledger_for(account)` (each tenant's own); `account_for(session)` (the session as a dict) names the paying
    account, by default the session's `client_reference_id`."""

    api_key: str
    webhook_secret: str
    ledger: CreditLedger | None = None
    ledger_for: Callable[[str], CreditLedger] | None = None
    account_for: Callable[[Any], str | None] = _reference
    client: Any = field(default=None, compare=False)  # a `stripe.StripeClient`; built from `api_key` if not given

    def __post_init__(self) -> None:
        if (self.ledger is None) == (self.ledger_for is None):
            raise ValueError("purchases take ledger (one for every tenant) or ledger_for (each tenant's own)")
        if self.client is None:
            import stripe

            object.__setattr__(self, "client", stripe.StripeClient(self.api_key, http_client=stripe.HTTPXClient()))

    async def fulfil(self, payload: bytes, signature: str | None) -> Purchase | None:
        """Grant a paid Checkout Session's credits. Raises `stripe.SignatureVerificationError` on a payload Stripe did
        not sign (or that is not JSON), `PurchaseError` on one the settings cannot fulfil; returns None for an event that grants nothing."""
        import stripe

        try:
            event = self.client.construct_event(payload, signature, self.webhook_secret)
        except ValueError as error:  # not JSON: Stripe did not send it
            raise stripe.SignatureVerificationError(str(error), signature) from error
        session = event.data.object.to_dict()
        if not (event.type == "checkout.session.async_payment_succeeded"
                or (event.type == "checkout.session.completed" and session.get("payment_status") in _PAID)):
            return None
        account = self.account_for(session)
        if not account:
            raise PurchaseError(f"Checkout Session {session['id']} names no account (set client_reference_id)")
        credits = await self._credits(session["id"])
        ledger = self.ledger if self.ledger is not None else self.ledger_for(account)
        balance = await ledger.grant(account, credits, key=f"stripe:{session['id']}", detail={
            "stripe_session": session["id"], "stripe_event": event.id,
            "amount_total": session.get("amount_total"), "currency": session.get("currency")})
        return Purchase(account, credits, session["id"], balance)

    async def _credits(self, session_id: str) -> int:
        items = await self.client.v1.checkout.sessions.line_items.list_async(session_id, {"limit": 100})
        total = 0
        async for item in items.auto_paging_iter():
            price = item.price.to_dict()
            credits = (price.get("metadata") or {}).get("credits")
            if credits is None or not str(credits).isdigit():
                raise PurchaseError(f"Price {price['id']} has no whole-number `credits` metadata")
            total += int(credits) * (item.quantity or 1)
        return total


def stripe_webhook(purchases: StripePurchases) -> Callable[[Any], Awaitable[Any]]:
    """A Starlette endpoint for Stripe's webhook: 400 for an unsigned payload (Stripe does not retry it as valid),
    500 for a purchase the settings cannot fulfil (logged; Stripe retries it once fixed), else 200."""
    import stripe
    from starlette.responses import JSONResponse

    async def endpoint(request: Any) -> Any:
        try:
            bought = await purchases.fulfil(await request.body(), request.headers.get("stripe-signature"))
        except stripe.SignatureVerificationError:
            return JSONResponse({"error": "invalid signature"}, status_code=400)
        except PurchaseError as error:
            log.error("Stripe purchase not fulfilled: %s", error)
            return JSONResponse({"error": str(error)}, status_code=500)
        return JSONResponse({"granted": bought.credits if bought else 0})

    return endpoint
