"""A product's own chat as the host of its MCP App views (ADR-0166), in one file.

The maintenance desk of `examples/harness_quickstart.py`, with a view on each of its two tools:
  - `list_open_tickets`: a Prefab table (`PrefabView`, the `rag-wright[apps]` extra);
  - `find_similar_faults`: the product's own page (`HtmlView`, `chat_with_views_data/faults.html`), which calls a tool
    back ("Open tickets here") and sends a message into the chat ("Ask about this").
The same `views` mapping would give these tools their views in Claude or ChatGPT through `build_operations_mcp`.

The back end is four routes over one `AgentDoor`:
  - `POST /ask`: a turn, streamed as server-sent events (each run event, then the answer, or the question the run
    stopped on, which the next message answers). A `view` event carries what a view shows;
  - `GET /views/{tool}`: the view's page and its sandbox settings (`AgentDoor.view_resource`);
  - `POST /tools/{tool}`: a tool a view calls (`AgentDoor.call_from_view`), for the caller's scope;
  - `GET /`: the chat page (`chat_with_views_data/chat.html`). It renders each view in a sandboxed iframe and speaks
    MCP Apps to it with the SDK's host bridge (`AppBridge`).

The caller's scope is fixed here (`acme`, `site-1`); a product derives it from its signed-in user.

Run it from the repo root against a real model (a registered engine model profile id, with its credentials in `.env`),
then open http://127.0.0.1:8010:

    DESK_AGENT_MODEL=deepseek-flash uv run python examples/chat_with_views.py
"""

from __future__ import annotations

import asyncio
import dataclasses
import importlib.util
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from dotenv import load_dotenv
from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse

from rag_wright.api import HtmlView, PrefabView, ViewCSP
from rag_wright.harness import AgentDoor

HERE = Path(__file__).resolve().parent
DATA = HERE / "chat_with_views_data"
_spec = importlib.util.spec_from_file_location("harness_quickstart_example", HERE / "harness_quickstart.py")
desk = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = desk  # a dataclass resolves its annotations through its module
_spec.loader.exec_module(desk)  # its context, tools, workers and prompts

SDK = "https://cdn.jsdelivr.net"  # where the faults page loads the MCP Apps SDK's view side from


def tickets_table(output: dict) -> Any:
    """`list_open_tickets`'s output as a Prefab table."""
    from prefab_ui.components import DataTable, DataTableColumn

    return DataTable(columns=[DataTableColumn(key="ticket", header=f"Open at {output['site']}")],
                     rows=[{"ticket": ticket} for ticket in output["open"]])


VIEWS = {
    "list_open_tickets": PrefabView(render=tickets_table,
                                    text=lambda output: f"{len(output['open'])} open at {output['site']}"),
    "find_similar_faults": HtmlView(html=DATA / "faults.html", csp=ViewCSP(resource_domains=[SDK])),
}
DEFINITION = dataclasses.replace(desk.DEFINITION, views=VIEWS)


def build_app(door: AgentDoor, context: Any) -> FastAPI:
    """The chat's back end over `door`, every route under `context` (a product resolves it per request)."""
    app = FastAPI(title="Maintenance desk chat")

    @app.get("/")
    async def chat() -> FileResponse:
        return FileResponse(DATA / "chat.html")

    @app.post("/ask")
    async def ask(question: str = Body(embed=True), run_id: str | None = Body(default=None, embed=True),
                  answering: bool = Body(default=False, embed=True)):
        """A turn: a new question, or (`answering`) the answer to the question `run_id` is waiting on."""
        events: asyncio.Queue = asyncio.Queue()

        async def run() -> None:
            try:
                result = (await door.answer(context, run_id, question, on_event=events.put) if answering
                          else await door.ask(context, question, run_id=run_id, on_event=events.put))
                if result.waiting_on is not None:  # the run stopped on a question: the next message answers it
                    await events.put({"name": "question", "data": {"text": result.waiting_on.question,
                                                                   "run_id": result.run_id}})
                else:
                    messages = result.state.get("messages") or []
                    await events.put({"name": "answer", "data": {"text": messages[-1].content if messages else "",
                                                                 "run_id": result.run_id}})
            except Exception as error:  # noqa: BLE001 - the chat is told the turn failed, rather than left waiting
                await events.put({"name": "error", "data": {"text": f"{type(error).__name__}: {error}"}})
            await events.put(None)

        async def stream():
            task = asyncio.create_task(run())
            while (event := await events.get()) is not None:
                frame = event if isinstance(event, dict) else {"name": event.name, "data": event.data,
                                                               "namespace": event.namespace}
                yield f"data: {json.dumps(frame, default=str)}\n\n"
            await task

        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.get("/views/{tool}")
    async def view(tool: str) -> dict:
        try:
            return door.view_resource(tool)
        except KeyError as missing:
            raise HTTPException(404, str(missing)) from missing

    @app.post("/tools/{tool}")
    async def call(tool: str, arguments: dict = Body(default_factory=dict, embed=True)) -> dict:
        try:
            return await door.call_from_view(context, tool, arguments)
        except PermissionError as refused:
            raise HTTPException(403, str(refused)) from refused

    return app


def desk_door(*, model: Any = None) -> AgentDoor:
    resources = desk.DeskResources(tickets={"site-1": ["pump P-3 leaking", "door sensor stuck"],
                                            "site-2": ["pump P-7 leaking"]})
    settings = SimpleNamespace(agent_model=os.environ.get("DESK_AGENT_MODEL", ""))
    return AgentDoor(definition=DEFINITION, resources_for=lambda context: resources, settings=settings,
                     skills=desk.PROMPTS.skills, model=model, name="desk")


if __name__ == "__main__":
    import uvicorn

    load_dotenv(HERE.parent / ".env")
    if not os.environ.get("DESK_AGENT_MODEL"):
        raise SystemExit("Set DESK_AGENT_MODEL to a registered engine model profile id.")
    uvicorn.run(build_app(desk_door(), desk.DeskContext(organisation="acme", site="site-1")),
                host="127.0.0.1", port=8010)
