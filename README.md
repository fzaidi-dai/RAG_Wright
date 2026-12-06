# RAG_Wright

**A domain-retargetable, open-core engine for hybrid retrieval and knowledge-graph RAG (retrieval-augmented generation).**

![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)
![status: alpha](https://img.shields.io/badge/status-alpha-orange.svg)

RAG_Wright parses documents, chunks and embeds them, runs hybrid (dense and sparse) search with reranking, builds a
knowledge graph of cited records, and answers questions with citations, abstaining when the evidence does not
support an answer. A domain's vocabulary, schema and constraints live in an ontology pack (`.ttl`), not in code, so
a new domain is a pack, not a fork.

The engine ships no domain. A product is a separate repo that depends on the engine, one way only (product to
engine). RuleWright (contracts and compliance) and TexWright (textiles) are two such products.

## What you get

- **One store.** ArcadeDB holds both the retrieval index and the knowledge graph.
- **Hook-based ingestion.** `build_ingestion(extractor)` runs parse, chunk, segment, group into units, extract and
  write around your extractor; every other step has an overridable default. It reads PDF, Office documents,
  spreadsheets and embedded files, and `evaluate_ingestion` tunes it on your own samples.
- **A capability runtime.** Capabilities are registered by name, invoked through one API and discoverable by task
  (`discover`). The catalog starts empty: you register your own and, if you want them, the engine's.
- **Model-neutral.** Models are chosen by role through a profile seam: OpenRouter by default, self-hosted vLLM
  supported.
- **Three public tiers.** `rag_wright.api` (a product's seam), `rag_wright.pack_sdk` (a pack's code) and
  `rag_wright.harness` (a product's agent). Signatures are in the generated [API reference](docs/api/).

## Install

```sh
uv add rag-wright
```

You also need an ArcadeDB instance and a model provider. See [Installation](docs/installation.md).

## Quickstart

The runnable walkthrough (a pack, an extractor, two documents, a question) is
[`docs/quickstart.md`](docs/quickstart.md), with source in [`examples/quickstart.py`](examples/quickstart.py).

## Documentation

- Start: [Concepts](docs/concepts.md), then the [Quickstart](docs/quickstart.md).
- Set up: [Installation](docs/installation.md), [Configuration](docs/configuration.md),
  [Workspaces](docs/workspaces.md).
- Build a product: the [domain-adaptation guide](docs/domain-adaptation/) (a coding agent drives it with the
  `using-the-rag-wright-engine` skill), [Evals](docs/evals.md), [Observability](docs/observability.md),
  [the agent harness](docs/harness.md).
- Go deep: [Architecture](docs/architecture.md), the [API reference](docs/api/), the
  [ADR (Architecture Decision Record) index](docs/adr/README.md).
- Releases: [CHANGELOG](CHANGELOG.md), [how releases work](docs/releasing.md).

## Development

```sh
uv sync && uv run pytest && uv run ruff check .
```

Working rules for coding agents are in [`CLAUDE.md`](CLAUDE.md). Licensed under [MIT](LICENSE).
