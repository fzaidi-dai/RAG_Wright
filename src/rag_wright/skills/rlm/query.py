"""The sub-model call a program makes: `llm_query` and `llm_query_batch` (FR-C.10, ADR-0161, ADR-0015).

RLM holds a large input as data in an interpreter and lets the program ask a model about a piece of it. This is that
ask, and the one implementation of it: the engine's RLM capabilities and the agent harness's `rlm` mode both call it.

- **Depth 1.** A sub-call is a plain model call, with no tools and no interpreter of its own, so a program's
  recursion is the program's own loop, never a model calling models (the RLM paper's measured setting).
- **Concurrent, bounded.** `batch` runs its prompts under a semaphore and keeps their order.
- **Metered by whoever holds it.** A `meter` may refuse a call before it is made (a run's budget), counts each reply
  after, and may be told of a call that failed; a `progress` callback hears `(done, total)` as a batch's calls finish.
- **The model comes through the model-profile seam**, built when first asked for, so nothing here names a provider.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any, Protocol

from langchain_core.tools import BaseTool, StructuredTool

#: How many sub-calls one batch has in flight at once.
CONCURRENCY = 8


class SubQueryRefused(RuntimeError):
    """A sub-call its meter would not let be made (a budget spent). The program is told why."""


class Meter(Protocol):
    """A meter that claims a call in `allow` may also have `give_back()`, called when that call fails."""

    def allow(self) -> str | None:
        """`None` to let the next call be made, or why it may not be."""

    def count(self, reply: Any) -> None:
        """One call made; `reply` is the model's message."""


class SubQueries:
    """`llm_query` and `llm_query_batch` over one model.

    `model` is a chat model, or a function returning one, called the first time a sub-call is made.
    """

    def __init__(self, model: Any, *, concurrency: int = CONCURRENCY) -> None:
        if concurrency < 1:
            raise ValueError("concurrency must be positive")
        self._model, self._concurrency = model, concurrency

    def _chat(self) -> Any:
        if callable(self._model) and not hasattr(self._model, "ainvoke"):
            self._model = self._model()
        return self._model

    async def query(self, prompt: str, *, meter: Meter | None = None) -> str:
        """The model's answer to `prompt`, as text."""
        if meter is not None and (refused := meter.allow()) is not None:
            raise SubQueryRefused(refused)
        try:
            reply = await self._chat().ainvoke(prompt)
        except BaseException:
            if (give_back := getattr(meter, "give_back", None)) is not None:
                give_back()
            raise
        if meter is not None:
            meter.count(reply)
        return _text(reply)

    async def batch(self, prompts: list[str], *, meter: Meter | None = None,
                    progress: Callable[[int, int], Any] | None = None) -> list[str]:
        """The answer to each of `prompts`, in order, `concurrency` at a time."""
        slots, total, done = asyncio.Semaphore(self._concurrency), len(prompts), 0

        async def one(prompt: str) -> str:
            nonlocal done
            async with slots:
                answer = await self.query(prompt, meter=meter)
            done += 1
            if progress is not None:
                progress(done, total)
            return answer

        return list(await asyncio.gather(*(one(prompt) for prompt in prompts)))

    def tools(self, *, meter: Meter | None = None,
              progress: Callable[[int, int], Any] | None = None) -> list[BaseTool]:
        """`llm_query` and `llm_query_batch` as tools a program calls (`tools.llmQuery({prompt})` in QuickJS)."""

        async def llm_query(prompt: str) -> str:
            """Ask a model about `prompt` (put the text it needs in the prompt); returns its answer as text. The model
            has no tools and sees nothing but the prompt."""
            return await self.query(prompt, meter=meter)

        async def llm_query_batch(prompts: list[str]) -> list[str]:
            """Ask a model each of `prompts`, several at once; returns the answers in the same order. Prefer this to
            calling llm_query in a loop."""
            return await self.batch(prompts, meter=meter, progress=progress)

        return [StructuredTool.from_function(coroutine=llm_query, name="llm_query"),
                StructuredTool.from_function(coroutine=llm_query_batch, name="llm_query_batch")]


def _text(reply: Any) -> str:
    content = getattr(reply, "content", reply)
    if isinstance(content, list):
        return "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
    return str(content)
