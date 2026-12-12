# Installation

The engine needs two things your product provides: a store (ArcadeDB) and a model provider (OpenRouter, or a
self-hosted open-model endpoint). The engine holds no data of its own. Settings are in
[Configuration](configuration.md).

## Prerequisites

- Python 3.12 (`>=3.12,<3.13`) and [uv](https://docs.astral.sh/uv/). Use `uv add` and `uv run`, never bare `pip` or
  `python`.
- Docker, to run ArcadeDB locally (or an ArcadeDB server you already run).
- An OpenRouter API key, or a self-hosted vLLM endpoint.

## Install the engine

```sh
uv add rag-wright
```

To use unreleased work on `main`, or to develop the engine and a product side by side, depend on it by path or git:

```toml
# the product's pyproject.toml
[tool.uv.sources]
rag-wright = { path = "../RAG_Wright", editable = true }   # or: { git = "https://github.com/fzaidi-dai/RAG_Wright" }
```

### Optional extras

- `rag-wright[ner]`: spaCy named entity recognition (NER). The model is a separate download:
  ```sh
  uv add 'rag-wright[ner]'
  uv run python -m spacy download en_core_web_sm   # another model: set RAG_SPACY_MODEL
  ```
- `rag-wright[daytona]`: Daytona, a sandbox provider for a worker's Python (`DAYTONA_API_KEY` in `.env`).
- `rag-wright[modal]`: Modal, to deploy a self-hosted model server from the engine
  ([Configuration](configuration.md#a-self-hosted-model-server-qwen-on-modal)). Log in once with
  `uv run modal token new`.
- `rag-wright[postgres]`: psycopg 3, to read a live PostgreSQL database's schema into an ontology derivation
  (`postgres_ddl`, `infer_postgres`; [Ontology derivation](domain-adaptation/ontology-derivation.md)).
- `rag-wright[ocr-bench]`: OCR (optical character recognition) benchmark libraries.

### Skills for coding agents

The package ships its Claude Code skills at `rag_wright/.agents/skills/`, matched to the installed version. Link
them into your product repo's `.claude/skills/` (not your global skills folder), and re-run after every upgrade:

```sh
SKILLS=$(uv run python -c "import pathlib, rag_wright; print(pathlib.Path(rag_wright.__file__).parent / '.agents' / 'skills')")
mkdir -p .claude/skills && for d in "$SKILLS"/*/; do ln -sfn "${d%/}" ".claude/skills/$(basename "$d")"; done
```

## Run ArcadeDB

The database belongs to your product: run your own instance and keep its data directory somewhere you own. One
database holds both the retrieval index and the knowledge graph; `open_workspace` creates the schema. Use ArcadeDB
**26.11.1**, the tested version (not `:latest`):

```bash
docker run -d --name <your-product>-arcadedb \
  -p <http-port>:2480 -p <binary-port>:2424 \
  -v "$PWD/data/arcadedb:/home/arcadedb/databases" \
  -e JAVA_OPTS="-Darcadedb.server.rootPassword=<DEV_PASSWORD> -Darcadedb.server.mode=development" \
  -e ARCADEDB_OPTS_MEMORY="-Xms2G -Xmx6G" \
  arcadedata/arcadedb:26.11.1
curl -s -u root:<DEV_PASSWORD> http://localhost:<http-port>/api/v1/databases   # check it is up
```

- Gitignore `data/arcadedb` and back it up as your product's data.
- Pick host ports no other instance on the machine uses. A setting that defaults to another instance's port reaches
  that instance and appears to work.
- The JVM heap (`ARCADEDB_OPTS_MEMORY`, read at container start) is the capacity limit. The 2 GB default ran out
  part-way through a 510-document graph; 6 GB held it. Too small a heap shows as a read-lock error mid-write.
- A process that starts often (scale to zero, autoscaling) calls `warm_vector_indexes(ws)` before it serves, so
  loading the vector indexes happens at start-up rather than in a user's first search.
- Moving a database from ArcadeDB 26.7.1: back up the data directory, start 26.11.1 on it, and call
  `rebuild_vector_indexes(ws)` once per database before serving. Without it, searches stay correct but can scan
  every vector.

## Run Valkey (an agent served over MCP from several processes)

An agent served with `build_agent_mcp` from more than one process shares its task queue and its run registry
through Valkey, the BSD-licensed fork of Redis ([the agent harness](harness.md), section 5). One process needs none.

```bash
docker run -d --name <your-product>-valkey -p 127.0.0.1:6380:6379 valkey/valkey:8
```

Then `FASTMCP_DOCKET_URL=redis://127.0.0.1:6380/0` and `AgentDoor(runs=ValkeyRuns("redis://127.0.0.1:6380/0"))`.
The engine's own Valkey tests run with `-m valkey` against `RAG_TEST_VALKEY_URL` (default that URL).

The engine's OAuth tests (`-m oauth`) sign in through a local Keycloak and fetch Claude Code's and ChatGPT's published
client documents, so they need the internet too:

```bash
docker run -d --name rag-wright-keycloak -p 127.0.0.1:8180:8080 \
  -e KC_BOOTSTRAP_ADMIN_USERNAME=admin -e KC_BOOTSTRAP_ADMIN_PASSWORD=admin quay.io/keycloak/keycloak:26.4 start-dev
```

## Configure access

Put connection details and secrets in a gitignored `.env`:

```sh
ARCADEDB_HOST=localhost
ARCADEDB_PORT=<http-port>
ARCADEDB_USER=root
ARCADEDB_PASSWORD=<DEV_PASSWORD>
OPENROUTER_API_KEY=sk-or-...
```

To serve models yourself, set `RAG_SERVING=vllm` with `VLLM_BASE_URL` and `VLLM_API_KEY`.

## Upgrading an older database

`open_workspace` refuses a database whose `Span` type still has the old field names (`contract_id`, `function`,
`functions`) with a `RuntimeError`. Migrate it once, in place, with `migrate_span_fields`. It is idempotent and
returns the number of spans moved:

```python
from rag_wright.api import EngineConfig, StoreConfig, migrate_span_fields

config = EngineConfig(store=StoreConfig.from_env())
moved = migrate_span_fields(config, corpus="my_corpus",
                            progress=lambda done, total: print(f"[migrate] {done}/{total}"))
```

Other breaking changes are listed per release in the [CHANGELOG](../CHANGELOG.md).

## Verify

Run the [Quickstart](quickstart.md): it opens a workspace, ingests two documents and returns a cited answer.

## Working on the engine itself

```sh
uv sync
uv run pytest           # hermetic: a test not marked live fails if it reaches the network
uv run pytest -m store  # live markers: model, store, parse, embed, rerank, ner
uv run ruff check .
```

The engine's own live tests use the instance described in [`ArcadeDB_Local.md`](ArcadeDB_Local.md); a product never
uses it.
