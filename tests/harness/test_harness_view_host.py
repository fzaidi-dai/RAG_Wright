"""CV-3 (ADR-0166): what a product's back end needs to host its views in its own chat. `AgentDoor.view_resource` gives
a view's page as an MCP host reads it, and `AgentDoor.call_from_view` runs a tool a view calls, for the caller's
scope, metered and paywalled, as a served call is."""
import dataclasses

import pytest

from rag_wright.api import HtmlView, InMemoryLedger, Paywall, PaymentRequired, PrefabView, ViewCSP, collected
from rag_wright.harness import AgentDoor
from rag_wright.pack_sdk import Pricing
from tests.harness.fabric import _a_context, _fabric, _resources, _settings

PAGE = HtmlView(html="<!doctype html><title>mills</title>", csp=ViewCSP(connect_domains=["https://api.example"]),
                permissions=["clipboard_write"], prefers_border=True)


def _table(output: dict):
    from prefab_ui.components import Text

    return Text(content=", ".join(output["mills"]))


def _door(views: dict, **door) -> AgentDoor:
    return AgentDoor(definition=dataclasses.replace(_fabric(), views=views), settings=_settings(),
                     resources_for=lambda context: _resources(), **door)


def test_a_views_page_is_read_as_an_mcp_host_reads_it():
    page = _door({"list_mills": PAGE}).view_resource("list_mills")

    assert page["mimeType"] == "text/html;profile=mcp-app" and page["text"].startswith("<!doctype html>")
    assert page["uri"] == "ui://agent/list_mills.html"
    assert page["_meta"]["ui"] == {"csp": {"connectDomains": ["https://api.example"]},
                                   "permissions": {"clipboardWrite": {}}, "prefersBorder": True}


def test_a_prefab_views_page_is_prefabs_renderer_with_its_csp():
    page = _door({"list_mills": PrefabView(render=_table)}).view_resource("list_mills")

    assert page["uri"] == "ui://agent/prefab.html" and "<html" in page["text"].lower()
    assert "cdn.jsdelivr.net" in str(page["_meta"]["ui"]["csp"])


def test_a_tool_with_no_view_has_no_page():
    with pytest.raises(KeyError, match="match_compositions"):
        _door({"list_mills": PAGE}).view_resource("match_compositions")


async def test_a_view_calls_a_tool_for_its_callers_scope_and_is_metered():
    with collected() as records:
        result = await _door({"list_mills": PAGE}).call_from_view(_a_context(), "match_compositions",
                                                                 {"requirements": "poplin"})

    assert result == {"content": [{"type": "text", "text": result["content"][0]["text"]}], "isError": False,
                      "structuredContent": {"matched": ["cotton-poplin-120gsm"], "asked": "poplin"}}
    assert [r.capability for r in records] == ["agent/match_compositions"]
    assert records[0].scope == tuple(_a_context().scope)


async def test_a_viewed_tool_called_from_a_view_is_drawn_for_it():
    view = PrefabView(render=_table, text=lambda output: f"{len(output['mills'])} mills")
    result = await _door({"list_mills": view}).call_from_view(_a_context(), "list_mills", {})

    assert result["content"][0]["text"] == "2 mills" and "mill-a, mill-b" in str(result["structuredContent"])


async def test_a_tool_the_view_may_not_call_is_refused():
    model_only = HtmlView(html="<p></p>", visibility=["model"])
    door = _door({"list_mills": model_only})
    with pytest.raises(PermissionError, match="list_mills"):
        await door.call_from_view(_a_context(), "list_mills", {})
    with pytest.raises(PermissionError, match="not_a_tool"):
        await door.call_from_view(_a_context(), "not_a_tool", {})


async def test_a_priced_tool_is_charged_and_refused_when_the_account_cannot_pay():
    ledger = InMemoryLedger()
    await ledger.grant(_a_context().scope[0], 7, key="buy")
    door = _door({}, paywall=Paywall(ledger=ledger, credits_per_usd=1000, top_up_url="https://pay.example"),
                 tool_pricing={"list_mills": Pricing(per_call=5)})

    await door.call_from_view(_a_context(), "list_mills", {})
    with pytest.raises(PaymentRequired):
        await door.call_from_view(_a_context(), "list_mills", {})
    assert (await ledger.balance(_a_context().scope[0])).available == 2


async def test_a_failing_tool_tells_the_view_what_the_model_would_be_told():
    from tests.harness.fabric import UnknownComposition

    class Offline:
        exposed_names = {"fabric.list_mills"}

        def build(self, context, resources, *, only=None):
            from langchain_core.tools import tool

            @tool
            def list_mills() -> dict:
                """List the mills."""
                raise UnknownComposition("no such mill list")

            return [list_mills]

    door = AgentDoor(definition=dataclasses.replace(_fabric(), surface=Offline()), settings=_settings(),
                     resources_for=lambda context: _resources())
    result = await door.call_from_view(_a_context(), "list_mills", {})
    assert result["isError"] is True and result["content"][0]["text"]
