# Installation

RAG_Wright is a Python package with two runtime prerequisites you provide: a **store** (ArcadeDB) and a **model
provider** (OpenRouter or a self-hosted open-model endpoint). Both belong to your product: the engine holds no data of
its own and only connects to what you configure. Configuration is covered in
[`configuration.md`](configuration.md); this page gets you to a working install.

## Prerequisites

- **Python 3.12.x** (`requires-python = ">=3.12,<3.13"`).
- **[uv](https://docs.astral.sh/uv/)** — the engine is uv-native; use `uv add`/`uv run`, never bare `pip`/`python`.
- **Docker** — to run your product's ArcadeDB locally (or an ArcadeDB server you already run).
- **A model provider** — an OpenRouter API key (default), or a self-hosted vLLM endpoint.

## Install the engine

```sh
uv add rag-wright
```

That installs the latest PyPI release. Work merged after it is on `main` until the next batched release
([`releasing.md`](releasing.md)); to use it now, or to develop the engine and a product side by side, depend on it by
path or git instead:

```toml
# pyproject.toml of the product
[tool.uv.sources]
rag-wright = { path = "../RAG_Wright", editable = true }   # or: { git = "https://github.com/fzaidi-dai/RAG_Wright" }
```

Working on the engine itself:

```sh
uv sync                 # create the environment from pyproject.toml + uv.lock
uv run pytest           # hermetic suite (store/model/parse tests are opt-in markers)
uv run ruff check .     # lint
```

The engine's own live store tests and evals use the engine developer's ArcadeDB instance, set up in
[`ArcadeDB_Local.md`](ArcadeDB_Local.md); a product never uses that instance or its data directory.

The default suite is hermetic and enforces it: `tests/conftest.py` fails any test that is not marked live and tries
to reach the network (mock the call, or mark the test). The live markers, declared in `pyproject.toml`, are `model`,
`store`, `parse`, `embed`, `rerank`, `ner` and `fleet`; run one with `uv run pytest -m <marker>`.

### Optional extras

- **`rag-wright[ner]`** — spaCy NER (named entity recognition). The library is the extra; the model is a runtime
  download (it is not on PyPI):
  ```sh
  uv add 'rag-wright[ner]'                         # in a product; working on the engine itself: uv sync --extra ner
  uv run python -m spacy download en_core_web_sm   # configurable via RAG_SPACY_MODEL
  ```
- **`rag-wright[modal]`**: Modal, for deploying the self-hosted Qwen server from the engine
  (`adeploy_model_server`; see [Configuration](configuration.md)). Log in once with `uv run modal token new`.
- **`rag-wright[ocr-bench]`** — the OCR-benchmark extras (`mlx-vlm`, `ocrmac`, `onnxruntime`, `scikit-image`).

### Skills for coding agents

The engine ships its Claude Code skills (`using-the-rag-wright-engine`, `specifying-a-product-on-the-engine`,
`building-an-ingestion-capability`, `authoring-a-capability`, `creating-evals`, `building-an-agent-harness`,
`building-a-product-backend`, `building-a-product-frontend`, `classifier-opportunity-analysis`, `decision-model`, `setfit`,
`laya`, `qwen-vllm-modal`)
inside the package, at `rag_wright/.agents/skills/`, so they match the installed version. Link them into a product
repo's `.claude/skills/`, never into your global Claude Code skills, so they apply only in the repo that depends on
this engine version (ADR-0134). Re-run this after every engine upgrade:

```sh
SKILLS=$(uv run python -c "import pathlib, rag_wright; print(pathlib.Path(rag_wright.__file__).parent / '.agents' / 'skills')")
mkdir -p .claude/skills && for d in "$SKILLS"/*/; do ln -sfn "${d%/}" ".claude/skills/$(basename "$d")"; done
```

## Run your product's ArcadeDB (the single store)

**The store and everything in it belong to your product**: the documents' retrieval index and the knowledge graph
are your product's data. Your product runs its own ArcadeDB instance, keeps its data directory in a place it owns
(your product's repo, gitignored, or a server or volume you manage), and points the engine at it with the
`ARCADEDB_*` settings below or a `StoreConfig`. The engine creates the schema it needs in that database
(`open_workspace`); it never chooses where the data lives, and nothing of yours is stored in the engine's checkout or
in the installed package.

One ArcadeDB database holds both the hybrid retrieval index and the knowledge graph. Use **26.11.1**, the version the
engine is tested on (do not use `:latest`; it is a moving snapshot). For local development, from your product's repo:

```bash
docker run -d --name <your-product>-arcadedb \
  -p <http-port>:2480 -p <binary-port>:2424 \
  -v "$PWD/data/arcadedb:/home/arcadedb/databases" \
  -e JAVA_OPTS="-Darcadedb.server.rootPassword=<DEV_PASSWORD> -Darcadedb.server.mode=development" \
  -e ARCADEDB_OPTS_MEMORY="-Xms2G -Xmx6G" \
  arcadedata/arcadedb:26.11.1
```

- `$PWD/data/arcadedb` is your product's data directory; add it to your product's `.gitignore`. Any path you own
  works; back it up as your product's data.
- Inside the container, port 2480 is the HTTP API the client uses (2424 is the binary protocol). On the host,
  publish a pair **no other instance on the machine uses** (the engine's own test instance uses 2480/2424; one
  product used 2481/2425), set `ARCADEDB_PORT` to your HTTP port, and make your product's settings default to it: a
  setting that defaults to another instance's port reaches that instance and appears to work.
- Give Docker enough memory for the heaps of every instance you run (Docker Desktop's memory setting is a cap on
  all containers together).
- **JVM heap is the capacity cap.** It is set by the container's `ARCADEDB_OPTS_MEMORY` (read at container start,
  so changing it means recreating the container). The image's default 2 GB ran out of memory part-way through a
  510-document knowledge graph; `-Xmx6G` above holds it. Raise it for a larger corpus. An under-sized heap shows up
  as a read-lock error mid-write (an out-of-memory error, OOM, in `docker logs`) on a full ingest.
- Verify it is up:
  ```bash
  curl -s -u root:<DEV_PASSWORD> http://localhost:<http-port>/api/v1/databases
  ```
- **A process that starts often** (a scale-to-zero or autoscaled deployment) calls
  `rag_wright.api.warm_vector_indexes(ws)` at start-up, before it serves: the store loads each dense index's vector
  graph on the first search in a process, and this makes that cost land at start-up rather than in a user's first
  search. On 26.11.1 a saved graph is reused across restarts, through ingests, re-ingests and deletes; it is built
  again only after a large share of an index has changed (on 26.7.1 any re-ingest made every later start rebuild it).
- **Moving a database from 26.7.1 to 26.11.1:** back up the data directory, start 26.11.1 on it, and call
  `rag_wright.api.rebuild_vector_indexes(ws)` once per database before serving. The first 26.11.1 open rebuilds each
  dense index by itself, and on real data that rebuild can leave nearly every vector searchable only by a full scan
  (results stay correct; every search reads every vector). The explicit rebuild takes seconds per 100,000 vectors.

## Configure access (`.env`)

Secrets and connection details live in a gitignored `.env` in your product's repo. The minimum:

```sh
# store
ARCADEDB_HOST=localhost
ARCADEDB_PORT=<http-port>
ARCADEDB_USER=root
ARCADEDB_PASSWORD=<DEV_PASSWORD>
ARCADEDB_DATABASE=<your-database>

# model provider (default: OpenRouter)
OPENROUTER_API_KEY=sk-or-...
```

To serve open models yourself instead, set `RAG_SERVING=vllm` with `VLLM_BASE_URL` + `VLLM_API_KEY` (see
[`configuration.md`](configuration.md)).

## Upgrading a database from an earlier engine version

`open_workspace` (through `ensure_schema`) refuses a database whose `Span` type still has the old field names
(`contract_id`, `function`, `functions`; renamed to `document_id`, `primary_tag`, `tags`) and raises a `RuntimeError`
naming the fix. Migrate each such database once, in place, with `migrate_span_fields` from `rag_wright.api`. It is
idempotent (it returns the number of spans moved, 0 when already migrated), never creates a database, and reports
progress after each batch:

```python
from rag_wright.api import EngineConfig, StoreConfig, migrate_span_fields

config = EngineConfig(store=StoreConfig.from_env())
moved = migrate_span_fields(config, corpus="my_corpus",
                            progress=lambda done, total: print(f"[migrate] {done}/{total}"))
```

From an engine checkout, `uv run python -u scripts/migrate_span_fields.py <database>` does the same.

Every other breaking change since 0.1.0, with the exact change a consumer makes, is in
[`specs/ingestion-hooks/ing8-breaking-changes.md`](specs/ingestion-hooks/ing8-breaking-changes.md).

## Verify

With ArcadeDB up and a provider key set, follow [`quickstart.md`](quickstart.md) to open a workspace, ingest a
document, and get a cited answer. Store-backed tests are opt-in:

```sh
uv run pytest -m store        # runs the live ArcadeDB tests
```

A non-live test that reaches the network fails by design (see "Working on the engine itself" above).
