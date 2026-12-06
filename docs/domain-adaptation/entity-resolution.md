# Entity resolution

The entity graph is useful only if one real-world entity is one node, however its name varies. The engine gives
building blocks on `rag_wright.pack_sdk`; `build_ingestion` runs them only if your `document_hook` does.

## The phases

1. **Disambiguation** (`disambiguate`): mentions are normalized, non-entities rejected, and the rest clustered by
   exact normalized key and entity type (ADR-0004, ADR-0151). The key is case-folded, drops the accents of Latin
   letters (`Nestlé` → `nestle`, `Ørsted` → `orsted`), keeps every script (`Газпром` → `газпром`), strips company
   forms and quotes, and keeps the name before an alias marker (`Acme Inc. d/b/a Brand` → `acme`). Placeholders,
   bare broad words and your role words are rejected. Similar but unequal names are flagged, never merged.
2. **Resolution** (`resolve_entities(..., resolver=...)`): each cluster is matched to a canonical id by your
   resolver; a relationship endpoint takes the id of the cluster with its name, and self-loops are dropped.

The resolver is closed-world: an unknown name resolves to `None` (an unlinked entity), never an invented id.

## Configuring it

1. **Name your entity and relationship types**: opaque strings on `EntityNode.entity_type` and
   `RelationshipFact.relationship_type`.
2. **Provide a resolver**: an `EntityRegistry` filled with `RegistryRecord(entity_id=EntityId(value=...),
   canonical_name=..., aliases=[...], ticker=...)` (name, aliases and the optional short identifier `ticker` are all
   indexed; ADR-0154), keyed by `rag_wright.ontology.registry.default_surface_key` (which folds the same way) or your
   own `EntityRegistry(normalize=...)`. Or implement `rag_wright.ontology.registry.EntityResolver` (`resolve(surface)
   -> EntityId | None`) over any strategy, honouring the closed world.
3. **Declare your rules** in your pack and read them into `EntityRules`: `role_terms` ("the applicant") and
   `role_phrases` ("together with"), and the company forms of your markets beyond the built-in English and European
   ones: `company_suffixes` ("A/S", "Oy") and `company_prefixes` ("ПАО", "PT"). Pass the same rules to
   `disambiguate`, `resolve_entities` and `entities_by_name(ws, name, rules=...)`, so a lookup keys a name as the
   ingest did.

## Recipe: an entity graph in a `document_hook`

```python
import hashlib
from pathlib import Path

from rag_wright.api import build_ingestion, pack_store
from rag_wright.pack_sdk import (
    ChunkId, EntityRules, GraphWriter, build_graph_extraction, disambiguate, resolve_entities,
)

graph = build_graph_extraction(my_entity_extractors)   # your GraphExtractor stack; there is no default
my_rules = EntityRules(role_terms=frozenset({"the applicant"}), role_phrases=("together with",),
                       company_suffixes=("A/S",), company_prefixes=("ПАО",))

async def entity_graph_hook(ws, sd, chunks):
    results = [graph.invoke({"chunk_id": ChunkId.of(sd.source_doc_id, c.chunk_index, c.text), "text": c.text})["result"]
               for c in chunks]
    clusters = disambiguate(results, entity_rules=my_rules)
    resolution = resolve_entities(clusters, results, resolver=my_resolver, entity_rules=my_rules)
    content_hash = hashlib.sha256(sd.text.encode("utf-8")).hexdigest()
    pack_store(ws, GraphWriter, checkpoint_dir=Path("cache")).write_document(sd.source_doc_id, content_hash, resolution)

pipeline = build_ingestion(extractor, document_hook=entity_graph_hook)
```

- A `GraphExtractor` has a `name` and `extract(chunk_id, text) -> ExtractionResult` (with `EntityMention`s); it is a
  different protocol from the ingestion extractor.
- `GraphWriter` writes `Entity` nodes and `Relationship` edges and skips a document whose content hash it has
  written. A linked entity's key is its canonical id; an unlinked one is `UNLINKED:<normalized name>`.
- Run slow extractors off the event loop (`asyncio.to_thread`).

`entity_id` is load-bearing: a non-canonical id fragments the graph and breaks the join to the records that cite the
entity. Keep it stable. What is not yet public is listed as [G1 and G13](_engine-gaps.md).
