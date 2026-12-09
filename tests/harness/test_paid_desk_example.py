"""CR-9 (ADR-0162): `examples/paid_desk.py` sells the desk by the call, run here with a scripted model.

A call with no credits is refused with the top-up link and runs nothing; Stripe's signed webhook (Stripe's API answered
locally) grants the package's credits; the call then runs and is charged its per-call price, and the `credits` tool
reads the balance.
"""

from __future__ import annotations

import httpx
import pytest
from fastmcp import Client

pytest.importorskip("stripe")

import examples.paid_desk as paid  # noqa: E402
from rag_wright.api import InMemoryLedger, StripePurchases  # noqa: E402
from tests.api.test_purchases import SECRET, _event, _stripe_api  # noqa: E402
from tests.harness.test_agent_example import BUMPS, _computes_bumps, _scripted, registered  # noqa: E402, F401


async def test_THE_DESK_IS_BOUGHT_THEN_CALLED_AND_CHARGED() -> None:
    ledger = InMemoryLedger()
    purchases = StripePurchases(api_key="rk_test_fixture", webhook_secret=SECRET, ledger=ledger,
                                client=_stripe_api([({"credits": "1000"}, 1)]))
    server = paid.serve(ledger, purchases=purchases)
    _scripted(*_computes_bumps())
    question = {"inputs": {"question": "How many plates have the Bumps fault?"}}

    async with Client(server) as client:
        refused = await client.call_tool(paid.desk.SLUG, question, raise_on_error=False)

        payload, signature = _event(reference=paid.ACCOUNT)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(server.http_app()), base_url="http://desk") as web:
            bought = await web.post("/stripe/webhook", content=payload, headers={"stripe-signature": signature})

        done = (await client.call_tool(paid.desk.SLUG, question)).data
        credits = (await client.call_tool("credits", {})).data

    assert refused.is_error and "/buy" in refused.content[0].text
    assert bought.json() == {"granted": 1000}
    assert done["status"] == "done" and done["output"]["value"] == BUMPS
    assert credits["available"] == 1000 - paid.PRICE.per_call - paid.PRICE.minimum and credits["held"] == 0, \
        "scripted: no metered cost, so the minimum"
