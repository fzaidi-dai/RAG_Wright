# RAG_Wright

**A domain-retargetable, open-core engine for hybrid retrieval + knowledge-graph RAG.**

![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)
![status: alpha](https://img.shields.io/badge/status-alpha-orange.svg)

RAG_Wright parses documents, chunks and embeds them, runs hybrid (dense + sparse) search with reranking, extracts a
knowledge graph with resolved entities, and answers **cited, abstention-willing** questions over a corpus — with
provenance and confidence on every claim. What a document *means* (the vocabulary, schema, and constraints) lives in
an ontology (`.ttl`), not in code, so standing up a **new domain is a pack, not a fork**.

## Why it exists

Building a retrieval + knowledge-graph system for a new domain usually means rebuilding the same plumbing every time,
or hardcoding one domain so deeply that the next one is a rewrite. RAG_Wright splits the two:

- the **engine** (this repo) is the reusable, domain-neutral machinery — ingestion and query pipelines, a capability
  runtime, one store, and the model seam;
- the **domain** is just an ontology pack + a few capabilities you author against the engine.

Answers carry citations and will abstain rather than guess, because retrieval over real corpora has to be
trustworthy. It is **open-core**: a user-facing product is a separate repo that depends on the engine one way
(**Product → Engine, never the reverse**). The engine ships no domain: your product brings its own domain pack. The
quickstart runs a small neutral example end to end (ADR-0150 moved the earlier contract and compliance example out).

## What you get

- **One store.** ArcadeDB holds both the hybrid retrieval index and the knowledge graph — no cross-store join to
  keep consistent.
- **A capability runtime (ARD).** Parsing, chunking, embedding, hybrid search, reranking, graph extraction, entity
  resolution, reasoning/generation and more are registered capabilities invoked by name through one API — and
  **discoverable by task** (`discover`), so an agent can plan over them. The engine ships with an **empty
  catalog**; you register your domain's capabilities and, if you use them, the engine's own.
- **Generic, hook-based ingestion.** `build_ingestion(extractor, ...)` runs the engine's own pipeline (parse, chunk,
  segment, index, group into units, write) around your domain's extractor; every other step has a default you can
  override. It reads PDF, Office (Word, PowerPoint) and spreadsheets (including hidden sheets and row-per-record
  tables), ingests embedded files and PDF attachments as linked child documents, and comes with a structural
  evaluation (`evaluate_ingestion`) to tune it on your own samples.
- **A neutral default schema.** A new workspace gets only the engine's types (`Chunk`, `Entity`, `Span`, `Document`
  and their edges); a domain's types come from its pack.
- **Knowledge in the ontology.** Closed vocabularies, schema, SHACL constraints and mappings live in a `.ttl` pack;
  code holds mechanism only.
- **Model-neutral.** Model access is a profile seam — OpenRouter by default, self-hosted open models (vLLM)
  supported — never a hardcoded provider.
- **Typed, provenance-first, test-driven.** Ships with `py.typed`; every answer carries citations; capabilities are
  built eval-first (the evaluation harnesses are in `eval/`).

## Documentation — start here

The whole doc set is under [`docs/`](docs/). Pick your path:

- **New here?** Read [Concepts](docs/concepts.md) (the mental model), then run the [Quickstart](docs/quickstart.md).
- **Installing / configuring?** [Installation](docs/installation.md) → [Configuration](docs/configuration.md) →
  [Workspaces](docs/workspaces.md) (what applies per workspace, per call and per process).
- **Building a product on the engine?** The [domain-adaptation guide](docs/domain-adaptation/) walks the whole
  sequence (author a `.ttl` pack → build & register capabilities → eval-first → ingest → entity resolution → the
  product seam); a coding agent should drive it with the `using-the-rag-wright-engine` skill.
- **Measuring a capability?** [Evals](docs/evals.md): gold sets from your experts' files, a scorer per capability
  kind, a runner with repeats, a report your backend can return, optional Langfuse runs.
- **Tracing model calls?** [Observability](docs/observability.md): what the engine sends to Langfuse, when, and how a
  product correlates it with its own runs.
- **Building your product's agent?** [The agent harness](docs/harness.md): the third tier's design, every field a
  product declares, and where it goes quiet rather than failing.
- **Going deep?** [Architecture](docs/architecture.md), the generated [API reference](docs/api/), and the
  [ADR index](docs/adr/README.md).
- **Releases?** See the [CHANGELOG](CHANGELOG.md) and [how releases work](docs/releasing.md) (batched via
  release-please; products adopt them through automated dependency PRs).

## Install

```sh
uv add rag-wright
```

This installs the latest PyPI release. Work on `main` lands in the next release; to use it earlier, depend on the
engine from git or a local path (see [`docs/installation.md`](docs/installation.md)).

Runtime prerequisites: **ArcadeDB** (the store: your product runs its own instance and owns its data, including
the knowledge graph; see [`docs/installation.md`](docs/installation.md)); **a model provider** (an OpenRouter key by default, or a self-hosted
endpoint); and, only for NER (named entity recognition), the optional extra `uv add 'rag-wright[ner]'` +
`uv run python -m spacy download en_core_web_sm`.

## Quickstart (shape)

The whole public surface is `rag_wright.api`. The full runnable walkthrough (a pack, an extractor, two documents,
a question) is in [`docs/quickstart.md`](docs/quickstart.md) / [`examples/quickstart.py`](examples/quickstart.py):

```python
import asyncio
from rag_wright.api import (EngineConfig, EvidenceItem, IngestSource, KgNode, StoreConfig, UnitExtraction,
                            agenerate_answer, aspan_search, build_ingestion, open_workspace)

async def extract(unit, *, source_doc_id):  # your domain: one unit of a document -> its records, each cited
    return UnitExtraction(nodes=[KgNode("ReportSection", "section_id", {
        "section_id": f"{source_doc_id}:{unit.index}", "title": unit.text.splitlines()[0],
        "span_id": unit.anchor.span_id, "confidence": "EXTRACTED"})])

async def main():
    config = EngineConfig(store=StoreConfig(host="localhost", port="2480", user="root", password="<arcadedb-password>"),
                          pack="examples/quickstart_data/pack.ttl")  # your record types, in Turtle
    ws = open_workspace(config, corpus="demo", reset=True)  # corpus = the backend database name
    await build_ingestion(extract).aingest(
        ws, [IngestSource(path="examples/quickstart_data/summer_quality_report.md")], cache_dir="data/cache/demo")
    question = "Which batch failed its tensile test?"
    hits = await aspan_search(ws, question)
    answer = await agenerate_answer(question, [EvidenceItem(chunk_id=h.span_id, text=h.text) for h in hits], ws=ws)
    print(answer.answer, answer.citations)  # a grounded, cited answer (or an abstention)

asyncio.run(main())
```

## Status

Alpha. Releases are published to PyPI; newer engine work is on `main` until the next batched release.

## Development

Python with uv (never bare `python`/`pip`):

```sh
uv sync && uv run pytest && uv run ruff check .
```

## Layout

```
src/rag_wright/
  api/           the stable, domain-agnostic public surface (import everything from here)
  capabilities/  the capability catalog + ARD runtime (manifests, registry, the invoker)
  ingestion/     the generic ingestion builder (build_ingestion), default segmenter/grouper, table rows, eval
  contracts/     Pydantic contracts + the shared identifiers (chunk_id, entity_id) and the ingestion hook contracts
  subgraphs/     the generic LangGraph scaffolding, semantic chunking and graph extraction
  models/        the model-profile seam (OpenRouter default / self-hosted open models)
  ontology/      the generic pack-schema reader + entity-registry derivation
  pack_sdk/      the pack-author tier: what a domain pack imports beyond rag_wright.api
  store/         the single ArcadeDB store behind the query seam
  spans/         page_map (page and bounding-box positions of spans)
  corpus/        document parsing + embedded-file extraction
  skills/        authored SKILL.md content for the generic capabilities
  util/          shared, capability-agnostic utilities
examples/        the quickstart (a neutral domain end to end) and the agent-harness quickstart
docs/            documentation (docs/archive/ holds superseded/historical material)
```

Licensed under [MIT](LICENSE). Working rules for coding agents are in [`CLAUDE.md`](CLAUDE.md).
