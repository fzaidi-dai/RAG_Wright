"""CR-6 (ADR-0162): credits bought on the product's portal are granted from Stripe's signed webhook.

Each event is signed as Stripe signs it (`stripe.WebhookSignature`), and Stripe's API (the session's line items) is
answered locally, so nothing reaches the network.
"""

from __future__ import annotations

import json
import time

import httpx
import pytest

stripe = pytest.importorskip("stripe")

from rag_wright.api import InMemoryLedger  # noqa: E402
from rag_wright.api import PurchaseError, StripePurchases, stripe_webhook  # noqa: E402

SECRET = "whsec_test_fixture"
ASKED: list[str] = []


def _stripe_api(lines):
    def answer(request: httpx.Request) -> httpx.Response:
        ASKED.append(request.url.path)
        data = [{"object": "item", "id": f"li_{n}", "quantity": quantity,
                 "price": {"object": "price", "id": f"price_{n}", "metadata": metadata}}
                for n, (metadata, quantity) in enumerate(lines)]
        return httpx.Response(200, json={"object": "list", "data": data, "has_more": False,
                                         "url": request.url.path})

    http = stripe.HTTPXClient()
    http._client_async = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    return stripe.StripeClient("rk_test_fixture", http_client=http)


def _purchases(ledger, lines=(({"credits": "1000"}, 1),), **kwargs):
    ASKED.clear()
    return StripePurchases(api_key="rk_test_fixture", webhook_secret=SECRET, ledger=ledger, client=_stripe_api(lines),
                           **kwargs)


def _event(kind="checkout.session.completed", *, event_id="evt_1", session_id="cs_test_1", reference="acme",
           paid="paid", secret=SECRET):
    payload = json.dumps({"id": event_id, "object": "event", "type": kind, "data": {"object": {
        "id": session_id, "object": "checkout.session", "client_reference_id": reference,
        "payment_status": paid, "amount_total": 1000, "currency": "usd"}}})
    header = stripe.WebhookSignature.generate_signature_header(payload, secret, int(time.time()))
    return payload.encode(), header


async def test_A_PAID_CHECKOUT_GRANTS_THE_PRICES_CREDITS_TO_THE_SESSIONS_ACCOUNT() -> None:
    ledger = InMemoryLedger()
    bought = await _purchases(ledger, lines=[({"credits": "1000"}, 2), ({"credits": "250"}, 1)]).fulfil(*_event())
    assert (bought.account, bought.credits) == ("acme", 2250)
    assert (await ledger.balance("acme")).available == 2250
    assert ASKED == ["/v1/checkout/sessions/cs_test_1/line_items"]
    (entry,) = await ledger.history("acme")
    assert entry.detail["stripe_session"] == "cs_test_1" and entry.detail["stripe_event"] == "evt_1"


async def test_A_REDELIVERED_PURCHASE_IS_GRANTED_ONCE() -> None:
    ledger = InMemoryLedger()
    purchases = _purchases(ledger)
    await purchases.fulfil(*_event(event_id="evt_1"))
    await purchases.fulfil(*_event(event_id="evt_1"))
    await purchases.fulfil(*_event("checkout.session.async_payment_succeeded", event_id="evt_2"))  # same session
    assert (await ledger.balance("acme")).available == 1000


async def test_A_PAYMENT_STILL_SETTLING_GRANTS_NOTHING_UNTIL_IT_SUCCEEDS() -> None:
    ledger = InMemoryLedger()
    purchases = _purchases(ledger)
    assert await purchases.fulfil(*_event(paid="unpaid")) is None
    assert (await ledger.balance("acme")).available == 0
    await purchases.fulfil(*_event("checkout.session.async_payment_succeeded", event_id="evt_2", paid="paid"))
    assert (await ledger.balance("acme")).available == 1000


async def test_AN_UNSIGNED_OR_FORGED_EVENT_GRANTS_NOTHING() -> None:
    ledger = InMemoryLedger()
    purchases = _purchases(ledger)
    payload, _ = _event()
    with pytest.raises(stripe.SignatureVerificationError):
        await purchases.fulfil(payload, None)
    with pytest.raises(stripe.SignatureVerificationError):
        await purchases.fulfil(*_event(secret="whsec_someone_else"))
    assert (await ledger.balance("acme")).available == 0 and ASKED == []


async def test_A_SESSION_WITH_NO_ACCOUNT_OR_A_PRICE_WITHOUT_CREDITS_IS_REFUSED() -> None:
    with pytest.raises(PurchaseError, match="client_reference_id"):
        await _purchases(InMemoryLedger()).fulfil(*_event(reference=None))
    with pytest.raises(PurchaseError, match="credits"):
        await _purchases(InMemoryLedger(), lines=[({}, 1)]).fulfil(*_event())


async def test_EACH_TENANT_CAN_KEEP_ITS_OWN_LEDGER() -> None:
    ledgers = {"acme": InMemoryLedger(), "globex": InMemoryLedger()}
    purchases = StripePurchases(api_key="rk_test_fixture", webhook_secret=SECRET, ledger_for=ledgers.__getitem__,
                                client=_stripe_api([({"credits": "500"}, 1)]))
    await purchases.fulfil(*_event(reference="globex"))
    assert (await ledgers["globex"].balance("globex")).available == 500
    assert (await ledgers["acme"].balance("globex")).available == 0


async def test_THE_WEBHOOK_ENDPOINT_ANSWERS_AS_STRIPE_EXPECTS() -> None:
    from starlette.applications import Starlette
    from starlette.routing import Route

    ledger = InMemoryLedger()
    app = Starlette(routes=[Route("/stripe/webhook", stripe_webhook(_purchases(ledger)), methods=["POST"])])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://portal.local") as http:
        payload, header = _event()
        assert (await http.post("/stripe/webhook", content=payload, headers={"stripe-signature": header})).json() \
            == {"granted": 1000}
        assert (await http.post("/stripe/webhook", content=payload, headers={"stripe-signature": "t=1,v1=x"})) \
            .status_code == 400
        assert (await http.post("/stripe/webhook", content=b"{", headers={"stripe-signature": header})) \
            .status_code == 400
        unpaid = _event(reference=None, session_id="cs_test_2")
        assert (await http.post("/stripe/webhook", content=unpaid[0], headers={"stripe-signature": unpaid[1]})) \
            .status_code == 500
    assert (await ledger.balance("acme")).available == 1000
