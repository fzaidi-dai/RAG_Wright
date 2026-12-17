"""MA-4 (ADR-0164): `examples/mcp_app.py` serves the quickstart's workspace with a Prefab view and a custom view."""

from __future__ import annotations

import ast
import asyncio
import importlib.util
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_EXAMPLE = _ROOT / "examples" / "mcp_app.py"


def _module():
    spec = importlib.util.spec_from_file_location("mcp_app_example", _EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_example_reaches_the_engine_only_through_the_api():
    imported = {node.module for node in ast.walk(ast.parse(_EXAMPLE.read_text()))
                if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("rag_wright")}
    assert imported == {"rag_wright.api"}


async def _views(server):
    from fastmcp import Client

    async with Client(server) as client:
        links = {t.name: t.meta["ui"]["resourceUri"] for t in await client.list_tools()}
        pages = {uri: (await client.read_resource(uri))[0] for uri in links.values()}
    return links, pages


def test_each_tool_has_its_view():
    links, pages = asyncio.run(_views(_module().build_server(ws=None)))
    assert links == {"sections": "ui://quality-desk/prefab.html", "ask": "ui://quality-desk/ask.html"}
    page = pages["ui://quality-desk/ask.html"].text
    assert "app.ontoolresult" in page and "app.sendMessage(" in page  # the product's own page


def test_the_sections_view_draws_a_table():
    table = _module().sections_table({"sections": [{"section_id": "spring:0", "title": "Results"}]})
    assert type(table).__name__ == "DataTable"


@pytest.mark.store
@pytest.mark.embed
@pytest.mark.parse
@pytest.mark.model
def test_the_example_ingests_and_both_tools_answer_with_their_views():
    from dotenv import load_dotenv
    from fastmcp import Client

    load_dotenv(_ROOT / ".env")
    module = _module()

    async def run():
        ws = await module.ingest(corpus="ragwright_test_mcp_app")
        try:
            async with Client(module.build_server(ws)) as client:
                return (await client.call_tool("sections", {}),
                        await client.call_tool("ask", {"question": module.quickstart.QUESTION}))
        finally:
            ws._store.drop()

    sections, ask = asyncio.run(run())
    assert "$prefab" in sections.structured_content and sections.content[0].text.startswith("- ")
    assert not ask.structured_content["abstained"] and ask.structured_content["citations"]
    assert "B-2002" in ask.structured_content["answer"]
