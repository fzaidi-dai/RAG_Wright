"""CR-5 (ADR-0162): priced calls are charged from the paying tenant's credits.

A `Paywall` on a server (or a door) charges each priced call: it holds the most the call can cost before the work
starts, settles what it cost when the work ends (`per_call`, plus the metered cost at the product's
`credits_per_usd`, between `minimum` and `maximum`), and frees the rest. A call the account cannot cover is refused
before anything runs, with the product's top-up link. An agent run is charged segment by segment where the door runs
it: the start pays `per_call` and its metered cost, each resume after a pause its metered cost, so no credits sit
reserved while a person takes days to answer. Work nested in a charged call is not charged again. Unpriced
capabilities are free. The ledger is the product's: one for all tenants (`ledger=`) or each tenant's own
(`ledger_for(scope)`).
"""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

import fastmcp.server.dependencies as deps
from rag_wright.api import InMemoryLedger, Paywall, build_capability_mcp
from rag_wright.capabilities import manifests as m
from rag_wright.models.usage import record_usage
from rag_wright.pack_sdk import Pricing
from tests.harness.test_harness_agent_capability import catalog  # noqa: F401 (isolates the catalogue)

TOP_UP = "https://portal.example.com/credits"
RAN: list = []


def _spends(resources, inputs):
    RAN.append(inputs)
    record_usage("m", input_tokens=inputs.get("input_tokens", 10), output_tokens=inputs.get("output_tokens", 5),
                 cost=inputs.get("cost", 0.004))
    if inputs.get("fail"):
        raise RuntimeError("the work failed after spending")
    return []


@dataclass(frozen=True)
class Tenant:
    scope: tuple[str, ...]
    shared_scope: tuple[str, ...] | None = None


def _priced(slug: str, pricing: Pricing | None) -> None:
    RAN.clear()
    m.register_capability(m.CapabilityManifest(
        slug=slug, kind="model", display_name=slug, description="A test model capability that spends.",
        representative_queries=("tag a text", "run a priced model"), impl_ref="tests.api.test_paywall:_spends",
        pricing=pricing))


def _as(monkeypatch, subject: str) -> None:
    monkeypatch.setattr(deps, "get_access_token", lambda: SimpleNamespace(subject=subject, claims={"sub": subject},
                                                                         client_id="c"))


async def _funded(credits: int, account: str = "acme") -> InMemoryLedger:
    ledger = InMemoryLedger()
    await ledger.grant(account, credits, key=f"buy-{account}")
    return ledger


def _server(slug: str, paywall: Paywall, **kwargs):
    return build_capability_mcp(slug, auth=object(), scope_for=lambda token: Tenant((token.subject,)),
                                resources_for=lambda tenant: None, paywall=paywall, **kwargs)


async def test_A_PRICED_CALL_IS_CHARGED_AND_ONE_THE_ACCOUNT_CANNOT_COVER_IS_REFUSED_BEFORE_IT_RUNS(monkeypatch) -> None:
    _priced("fixed_tagger", Pricing(per_call=5))
    ledger = await _funded(12)
    _as(monkeypatch, "acme")
    async with Client(_server("fixed_tagger", Paywall(ledger=ledger, credits_per_usd=1000, top_up_url=TOP_UP))) as c:
        await c.call_tool("fixed_tagger", {"inputs": {}})
        await c.call_tool("fixed_tagger", {"inputs": {}})
        refused = await c.call_tool("fixed_tagger", {"inputs": {}}, raise_on_error=False)

    assert refused.is_error and TOP_UP in refused.content[0].text
    assert refused.structured_content["payment_required"] == {"available": 2, "needed": 5, "top_up_url": TOP_UP}
    assert len(RAN) == 2 and (await ledger.balance("acme")).credits == 2


async def test_A_METERED_CALL_HOLDS_ITS_MAXIMUM_AND_IS_CHARGED_WHAT_IT_COST(monkeypatch) -> None:
    _priced("metered_tagger", Pricing(per_call=2, metered=True, minimum=1, maximum=50))
    ledger = await _funded(100)
    _as(monkeypatch, "acme")
    async with Client(_server("metered_tagger", Paywall(ledger=ledger, credits_per_usd=1000, top_up_url=TOP_UP))) as c:
        await c.call_tool("metered_tagger", {"inputs": {"cost": 0.0041}})   # 4.1 credits: charged 5, rounded up
        await c.call_tool("metered_tagger", {"inputs": {"cost": 0.00001}})  # under the minimum: charged 1
        await c.call_tool("metered_tagger", {"inputs": {"cost": 9.0}})      # over the maximum: charged 50

    charges = [e.credits for e in reversed(await ledger.history("acme")) if e.kind == "charge"]
    assert charges == [2 + 5, 2 + 1, 2 + 50]
    assert (await ledger.balance("acme")).held == 0


async def test_A_CALL_THAT_FAILS_PAYS_WHAT_IT_SPENT_BUT_NOT_ITS_PER_CALL_PRICE(monkeypatch) -> None:
    _priced("failing_tagger", Pricing(per_call=5, metered=True, maximum=50))
    ledger = await _funded(100)
    _as(monkeypatch, "acme")
    async with Client(_server("failing_tagger", Paywall(ledger=ledger, credits_per_usd=1000, top_up_url=TOP_UP))) as c:
        with pytest.raises(ToolError):
            await c.call_tool("failing_tagger", {"inputs": {"cost": 0.003, "fail": True}})
    assert (await ledger.balance("acme")).credits == 97


async def test_AN_UNPRICED_CAPABILITY_IS_FREE(monkeypatch) -> None:
    _priced("free_tagger", None)
    ledger = await _funded(0)
    _as(monkeypatch, "acme")
    async with Client(_server("free_tagger", Paywall(ledger=ledger, credits_per_usd=1000, top_up_url=TOP_UP))) as c:
        await c.call_tool("free_tagger", {"inputs": {}})
    assert len(RAN) == 1 and [e for e in await ledger.history("acme") if e.kind == "charge"] == []


async def test_EACH_TENANT_IS_CHARGED_IN_ITS_OWN_LEDGER(monkeypatch) -> None:
    _priced("fixed_tagger", Pricing(per_call=5))
    ledgers = {"acme": await _funded(20, "acme"), "globex": await _funded(20, "globex")}
    paywall = Paywall(ledger_for=lambda tenant: ledgers[tenant.scope[0]], credits_per_usd=1000, top_up_url=TOP_UP)
    async with Client(_server("fixed_tagger", paywall)) as c:
        _as(monkeypatch, "acme")
        await c.call_tool("fixed_tagger", {"inputs": {}})
        _as(monkeypatch, "globex")
        await c.call_tool("fixed_tagger", {"inputs": {}})
        await c.call_tool("fixed_tagger", {"inputs": {}})
    assert ((await ledgers["acme"].balance("acme")).credits, (await ledgers["globex"].balance("globex")).credits) == (15, 10)


async def test_THE_CALLER_CAN_READ_ITS_CREDITS(monkeypatch) -> None:
    _priced("fixed_tagger", Pricing(per_call=5))
    ledger = await _funded(12)
    _as(monkeypatch, "acme")
    async with Client(_server("fixed_tagger", Paywall(ledger=ledger, credits_per_usd=1000, top_up_url=TOP_UP))) as c:
        await c.call_tool("fixed_tagger", {"inputs": {}})
        credits = (await c.call_tool("credits", {})).data
    assert credits == {"credits": 7, "held": 0, "available": 7, "top_up_url": TOP_UP}


# --- agent runs, charged where the door runs them ----------------------------------------------------------


def _door(ledger, *messages):
    from tests.api.test_metering import _metered_model
    from tests.harness.fabric import _fabric, _resources, _settings
    from rag_wright.harness import AgentDoor

    return AgentDoor(definition=_fabric(), resources_for=lambda context: _resources(), settings=_settings(),
                     model=_metered_model(*messages), name="fabric-desk",
                     paywall=Paywall(ledger=ledger, credits_per_usd=1000, top_up_url=TOP_UP),
                     pricing=Pricing(per_call=10, metered=True, maximum=40))


def _context():
    from tests.harness.fabric import FabricContext

    return FabricContext(account="acme-mills", season="ss26", collection="resort")


async def test_A_PAUSED_RUN_PAYS_ITS_PER_CALL_PRICE_ONCE_AND_HOLDS_NOTHING_WHILE_IT_WAITS() -> None:
    from langchain_core.messages import AIMessage

    ledger = await _funded(100, "acme-mills")
    door = _door(ledger, AIMessage(content="", tool_calls=[{"name": "ask_the_user", "args": {"question": "Season?"},
                                                             "id": "q1", "type": "tool_call"}]),
                 AIMessage(content="Using ss26."))
    paused = await door.ask(_context(), "Find me a jersey.")
    waiting = await ledger.balance("acme-mills")
    await door.answer(_context(), paused.run_id, "ss26")

    charges = [e for e in reversed(await ledger.history("acme-mills")) if e.kind == "charge"]
    assert waiting.held == 0, "nothing is reserved while the run waits on a person"
    assert [e.credits for e in charges] == [10], "the start pays per_call; the resume spent nothing, so pays nothing"
    assert all(e.run_id == paused.run_id for e in charges)


async def test_A_RUN_THE_ACCOUNT_CANNOT_COVER_IS_REFUSED_OVER_MCP_WITH_THE_TOP_UP_LINK() -> None:
    from langchain_core.messages import AIMessage

    from rag_wright.harness.mcp import build_agent_mcp

    door = _door(await _funded(5, "acme-mills"), AIMessage(content="Three jerseys."))
    async with Client(build_agent_mcp(door, scope_for=lambda token: _context())) as client:
        refused = await client.call_tool("ask", {"message": "Find me a jersey."}, raise_on_error=False)
    assert refused.is_error and TOP_UP in refused.content[0].text


async def test_A_RUN_NESTED_IN_A_CHARGED_CALL_IS_NOT_CHARGED_AGAIN() -> None:
    from rag_wright.api import metered

    ledger = await _funded(100, "acme-mills")
    paywall = Paywall(ledger=ledger, credits_per_usd=1000, top_up_url=TOP_UP)
    async with metered(None, scope=("acme-mills",), caller=None, capability="outer", run_id=None,
                       paywall=paywall, pricing=Pricing(per_call=3)):
        async with metered(None, scope=("acme-mills",), caller=None, capability="inner", run_id=None,
                           paywall=paywall, pricing=Pricing(per_call=7)):
            pass
    assert [e.credits for e in await ledger.history("acme-mills") if e.kind == "charge"] == [3]


async def test_A_PRICED_OPERATION_IS_CHARGED_AND_THE_AGENT_SERVER_READS_CREDITS() -> None:
    from langchain_core.messages import AIMessage

    from rag_wright.harness.mcp import build_agent_mcp, build_operations_mcp
    from tests.harness.fabric import _resources
    from tests.harness.test_harness_operations_mcp import ShopSurface

    ledger = await _funded(10, "acme-mills")
    paywall = Paywall(ledger=ledger, credits_per_usd=1000, top_up_url=TOP_UP)
    operations = build_operations_mcp(ShopSurface(), only=("shop.whose_swatches",), resources_for=lambda c: _resources(),
                                      scope_for=lambda token: _context(), paywall=paywall,
                                      pricing={"whose_swatches": Pricing(per_call=4)})
    async with Client(operations) as client:
        await client.call_tool("whose_swatches", {"colour": "navy"})
        await client.call_tool("whose_swatches", {"colour": "navy"})
        refused = await client.call_tool("whose_swatches", {"colour": "navy"}, raise_on_error=False)
    assert refused.is_error and (await ledger.balance("acme-mills")).credits == 2

    async with Client(build_agent_mcp(_door(ledger, AIMessage(content="Hi.")), scope_for=lambda token: _context())) as c:
        assert (await c.call_tool("credits", {})).data["available"] == 2


async def test_A_MODEL_THAT_REPORTS_NO_COST_IS_CHARGED_BY_ITS_TOKENS(monkeypatch) -> None:
    """A self-hosted model reports no cost; its tokens are priced instead."""
    _priced("token_tagger", Pricing(metered=True, input_per_1k=2, output_per_1k=4, maximum=100))
    ledger = await _funded(100)
    _as(monkeypatch, "acme")
    async with Client(_server("token_tagger", Paywall(ledger=ledger, credits_per_usd=1000, top_up_url=TOP_UP))) as c:
        await c.call_tool("token_tagger", {"inputs": {"cost": None, "input_tokens": 1500, "output_tokens": 600}})
    (charge,) = [e for e in await ledger.history("acme") if e.kind == "charge"]
    assert charge.credits == 6, "1.5k input at 2 + 0.6k output at 4 = 5.4 credits, rounded up"


async def test_A_RUN_FOR_THE_BACKGROUND_THAT_CANNOT_BE_PAID_FOR_IS_REFUSED_AT_ONCE() -> None:
    from langchain_core.messages import AIMessage

    from rag_wright.api import PaymentRequired
    from rag_wright.harness.mcp import build_agent_mcp

    door = _door(await _funded(5, "acme-mills"), AIMessage(content="Three jerseys."))
    with pytest.raises(PaymentRequired):
        await door.start(_context(), "Find me a jersey.", run_id="r1")
    assert not (await door.live(_context(), "r1")).running, "a refused run is not left marked as running"

    async with Client(build_agent_mcp(door, scope_for=lambda token: _context())) as client:
        refused = await client.call_tool("ask", {"message": "Find me a jersey.", "wait": False}, raise_on_error=False)
    assert refused.is_error and TOP_UP in refused.content[0].text


async def test_A_RUN_IN_THE_BACKGROUND_IS_CHARGED_FROM_THE_HOLD_MADE_BEFORE_IT_LEFT() -> None:
    import asyncio

    from langchain_core.messages import AIMessage

    ledger = await _funded(100, "acme-mills")
    door = _door(ledger, AIMessage(content="Three jerseys."))
    run_id = await door.start(_context(), "Find me a jersey.")
    reserved_at_start = (await ledger.balance("acme-mills")).held
    for _ in range(200):
        if not (await door.live(_context(), run_id)).running:
            break
        await asyncio.sleep(0.05)

    assert reserved_at_start == 50, "held before the run went to the background: per_call 10 + maximum 40"
    assert [e.credits for e in await ledger.history("acme-mills") if e.kind == "charge"] == [10]
    assert (await ledger.balance("acme-mills")).held == 0


async def test_A_CALL_FROM_A_VIEW_IS_CHARGED_ONCE_AND_A_VIEW_ONLY_TOOL_IS_STILL_PRICED() -> None:
    """MA-2 (ADR-0164): the server cannot tell a view's call from the model's, so both pay the same, once."""
    from prefab_ui.components import Metric

    from rag_wright.api import HtmlView, PrefabView
    from rag_wright.harness.mcp import build_operations_mcp
    from tests.harness.fabric import _resources
    from tests.harness.test_harness_operations_mcp import ShopSurface

    ledger = await _funded(10, "acme-mills")
    paywall = Paywall(ledger=ledger, credits_per_usd=1000, top_up_url=TOP_UP)
    operations = build_operations_mcp(
        ShopSurface(), only=("shop.whose_swatches", "shop.order_swatch"), resources_for=lambda c: _resources(),
        scope_for=lambda token: _context(), paywall=paywall, name="shop",
        pricing={"whose_swatches": Pricing(per_call=4), "order_swatch": Pricing(per_call=3)},
        views={"whose_swatches": PrefabView(render=lambda out: Metric(label="limit", value=out["limit"])),
               "order_swatch": HtmlView(html="<p>order</p>", visibility=["app"])})
    async with Client(operations) as client:
        drawn = await client.call_tool("whose_swatches", {"colour": "navy"})
        ordered = await client.call_tool("order_swatch", {"swatch": "navy-12"})
    assert "$prefab" in drawn.structured_content and ordered.structured_content == {"ordered": "navy-12"}
    charges = [e.credits for e in await ledger.history("acme-mills") if e.kind == "charge"]
    assert sorted(charges) == [3, 4] and (await ledger.balance("acme-mills")).credits == 3
