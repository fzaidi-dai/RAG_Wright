"""MCP App example (ADR-0164): the quickstart's workspace served over MCP, with a view on each tool.

Two tools, two kinds of view:
  - `sections`: the pack's records, shown as a Prefab table (`PrefabView`, the `rag-wright[apps]` extra);
  - `ask`: a cited answer, shown in the product's own page (`HtmlView`, `mcp_app_data/answer.html`), whose
    follow-up buttons ("Explain the sources", "Check the other reports") each send their intent into the conversation.
A host that supports MCP Apps (Claude, ChatGPT, VS Code, MCPJam) shows the views; any other host shows the text.
Everything is imported from `rag_wright.api`.

Prerequisites: those of `examples/quickstart.py`, plus `rag-wright[apps]`.

Run from the repo root, then connect a host to http://127.0.0.1:8000/mcp:
    uv run python examples/mcp_app.py
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import tempfile
from pathlib import Path

from dotenv import load_dotenv
from fastmcp import FastMCP

from rag_wright.api import (
    EngineConfig,
    EvidenceItem,
    HtmlView,
    IngestSource,
    PrefabView,
    StoreConfig,
    ViewCSP,
    add_views,
    agenerate_answer,
    aspan_search,
    build_ingestion,
    kg_read,
    open_workspace,
)

HERE = Path(__file__).resolve().parent
ANSWER_PAGE = HERE / "mcp_app_data" / "answer.html"
_spec = importlib.util.spec_from_file_location("quickstart_example", HERE / "quickstart.py")
quickstart = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(quickstart)  # its pack, reports and extractor


def sections_table(output: dict):
    """The `sections` tool's output as a Prefab table."""
    from prefab_ui.components import DataTable, DataTableColumn

    return DataTable(columns=[DataTableColumn(key="title", header="Section"),
                              DataTableColumn(key="section_id", header="Where")],
                     rows=output["sections"], search=True)


def build_server(ws, name: str = "quality-desk", auth=None) -> FastMCP:
    """The workspace's tools, each with its view. To serve it remotely (to Claude or ChatGPT), pass
    `auth=mcp_auth(McpAuth(...))` from `rag_wright.harness` (docs/harness.md)."""
    server = FastMCP(name=name, auth=auth)

    @server.tool
    def sections() -> dict:
        """Every section of the ingested reports."""
        rows = kg_read(ws, quickstart.RECORD_TYPE, fields=["section_id", "title"])
        return {"sections": sorted(rows, key=lambda r: r["section_id"])}

    @server.tool
    async def ask(question: str) -> dict:
        """Answer a question from the reports, citing the passages it used."""
        hits = await aspan_search(ws, question, k=6)
        answer = await agenerate_answer(question, [EvidenceItem(chunk_id=h.span_id, text=h.text) for h in hits],
                                        ws=ws)
        by_span = {h.span_id: h for h in hits}
        return {"question": question, "answer": answer.answer, "abstained": answer.abstained,
                "citations": [{"span_id": s, "document": by_span[s].document_id, "text": by_span[s].text}
                              for s in answer.citations if s in by_span]}

    return add_views(server, {
        "sections": PrefabView(render=sections_table,
                               text=lambda out: "\n".join(f"- {r['title']}" for r in out["sections"])),
        "ask": HtmlView(html=ANSWER_PAGE, csp=ViewCSP(resource_domains=["https://cdn.jsdelivr.net"])),
    })


async def ingest(corpus: str = "mcp_app_demo"):
    """The quickstart's workspace: its pack and its two reports, ingested into a fresh database."""
    load_dotenv()
    config = EngineConfig(
        store=StoreConfig(host=os.environ.get("ARCADEDB_HOST", "localhost"),
                          port=os.environ.get("ARCADEDB_PORT", "2480"),
                          user=os.environ.get("ARCADEDB_USER", "root"),
                          password=os.environ["ARCADEDB_PASSWORD"],
                          protocol=os.environ.get("ARCADEDB_PROTOCOL", "http")),
        pack=str(quickstart.PACK_TTL))
    ws = open_workspace(config, corpus=corpus, reset=True)
    with tempfile.TemporaryDirectory() as cache:
        await build_ingestion(quickstart.extract).aingest(
            ws, [IngestSource(path=str(p)) for p in quickstart.REPORTS], cache_dir=cache)
    return ws


async def main() -> None:
    ws = await ingest()
    await build_server(ws).run_http_async(host="127.0.0.1", port=8000)


if __name__ == "__main__":
    asyncio.run(main())
