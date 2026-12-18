"""CV-1 (ADR-0166): a product's views go on its agent definition, so the views its MCP server shows in Claude are the
ones its own chat shows. One registry, checked against the operations the agent may call."""
import dataclasses

import pytest

from rag_wright.api import HtmlView
from tests.harness.fabric import FABRIC_EXPOSED, _fabric

PAGE = HtmlView(html="<!doctype html><title>mills</title>")


def test_a_definition_has_no_views_by_default():
    assert dict(_fabric().views) == {}


def test_a_definition_carries_a_view_for_an_operation_it_exposes():
    tool = sorted(FABRIC_EXPOSED)[0]
    definition = dataclasses.replace(_fabric(), views={tool: PAGE})
    assert definition.views[tool] is PAGE


def test_a_view_for_an_operation_the_agent_cannot_call_is_refused():
    with pytest.raises(ValueError, match="not_an_operation"):
        dataclasses.replace(_fabric(), views={"not_an_operation": PAGE})


def test_a_view_must_be_a_view():
    tool = sorted(FABRIC_EXPOSED)[0]
    with pytest.raises(TypeError, match="HtmlView or PrefabView"):
        dataclasses.replace(_fabric(), views={tool: "<html>"})


async def test_the_operations_server_serves_the_definitions_views():
    from fastmcp import Client

    from rag_wright.harness.mcp import build_operations_mcp

    tool = sorted(FABRIC_EXPOSED)[0]
    definition = dataclasses.replace(_fabric(), views={tool: PAGE})
    server = build_operations_mcp(definition.surface, only={tool}, scope_for=lambda token: None,
                                  resources_for=lambda scope: None, name="fabric", views=definition.views)
    async with Client(server) as client:
        pages = {str(resource.uri) for resource in await client.list_resources()}
    assert f"ui://fabric/{tool}.html" in pages
