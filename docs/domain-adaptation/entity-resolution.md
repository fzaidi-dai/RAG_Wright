# Entity resolution & disambiguation

The entity graph is only useful if the same real-world entity is **one node**, however its name varies across the
corpus. The engine provides two domain-neutral phases, then links each entity to a canonical `entity_id`.

These are building blocks, not stages `build_ingestion` runs: the generic pipeline builds no entity graph unless you
pass a `document_hook` that does ([KG construction](kg-construction.md)).

## The two phases

1. **Disambiguation.** Mentions are normalized, non-entities are rejected, and the rest are clustered by
   (normalized name, entity type), so surface variants of the same entity group together (ADR-0004). It lives in the
   engine (`rag_wright.pack_sdk.disambiguate`). Its built-in rules are generic to organization names: company-form
   suffixes (`Inc.`, `LLC`, `GmbH`, ...) are stripped, and placeholders and bare broad words (`services`, `global`,
   ...) are rejected. Your domain's ROLE words and phrases are yours: pass them as `EntityRules` (step 3 below). The
   name normalizer itself is not injectable yet (engine gap G13). Check its output on your own mentions.
2. **Resolution.** Each cluster is matched to a canonical id by an injected **resolver**
   (`rag_wright.pack_sdk.resolve_entities(..., resolver=…)`). A relationship endpoint takes
   the id of the cluster with the same name, so an entity seen both as a mention and as an endpoint becomes one node
   (the two-channel dedup, ADR-0004), and self-loops are dropped. The matching strategy is the domain's concern; only
   the surface-form lookup is delegated to the resolver (ADR-0013).

The resolver is **closed-world**: an unknown surface form resolves to `None` (an *unlinked* entity — expected for
private/unknown entities), **never a fabricated id**. Unlinked is a valid, honest outcome.

## The generic default

The engine ships a domain-neutral `EntityRegistry` (`rag_wright.pack_sdk`): a closed-world set of canonical
entities indexed by **normalized surface form**, with the normalizer **injectable** (`EntityRegistry(normalize=…)`,
default `default_surface_key`: lowercase, with runs of other characters folded to one space). `resolve(surface)`
returns the canonical `entity_id` (an `EntityId`) or `None`. This exact-normalized match
is high-recall for entities the registry knows and fabricates nothing for those it doesn't (ADR-0067: the registry
is generic; a domain's canonical ids and their normalization are the domain's concern).

## Configuring it for your domain

1. **Name your entity and relationship types.** They are opaque strings on `EntityNode.entity_type` and
   `RelationshipFact.relationship_type`. Listing them in your pack (`eng:EntityNodeType` /
   `eng:EntityRelationshipType`) is optional: no engine code reads those today
   ([ontology authoring](ontology-authoring.md)).
2. **Provide a resolver.** Either populate an `EntityRegistry` with your canonical entities
   (`registry.add(RegistryRecord(entity_id=EntityId(value=…), canonical_name=…, aliases=[…]))`; the name and each
   alias are indexed, and so is the optional `ticker`) and optionally inject a domain `normalize=`, or
   implement the `EntityResolver` protocol yourself (a custom strategy, or a call to an external authority service)
   honoring the closed-world contract.
3. **Declare your non-entity roles.** The engine rejects only generic noise (template placeholders, bare tokens
   like "Company" or "Holdings"). Words that name a ROLE in your documents ("the applicant", "the supplier") and
   phrases that mark a role description ("together with", "collectively") are your domain's: declare them in your
   pack and pass them as `EntityRules(role_terms=..., role_phrases=...)` (`rag_wright.pack_sdk`) to both
   `disambiguate` and `resolve_entities`. Keep the words in your `.ttl` and read them into `EntityRules`, so the
   ontology stays their source (ADR-0066).
   The same rules carry your markets' **company forms**. The engine strips common English and European forms
   ("Inc", "Ltd", "GmbH", "S.A."); declare the others as `company_suffixes` (after the name, "A/S", "Oy") and
   `company_prefixes` (before it, "ПАО", "PT"), so "Ørsted A/S" and "Orsted" are one entity. Pass the same rules
   to `entities_by_name(ws, name, rules=my_rules)`, so a lookup keys the name as the ingest did.
4. **Run it in a `document_hook`**: pass your resolver and rules to `resolve_entities`. The clustering/dedup stays
   the engine's generic disambiguation; only the lookup and the rules are yours.

### Recipe: an entity graph in a `document_hook`

```python
import hashlib
from pathlib import Path

from rag_wright.api import build_ingestion, pack_store
from rag_wright.pack_sdk import (
    ChunkId, EntityRules, GraphWriter, build_graph_extraction, disambiguate, resolve_entities,
)

graph = build_graph_extraction(my_entity_extractors)   # required: your stack of graph extractors
my_rules = EntityRules(role_terms=frozenset({"the applicant", "the supplier"}), role_phrases=("together with",),
                       company_suffixes=("A/S",), company_prefixes=("ПАО",))
cache_dir = Path("cache")                              # GraphWriter keeps its content-hash checkpoints here

async def entity_graph_hook(ws, sd, chunks):
    results = [graph.invoke({"chunk_id": ChunkId.of(sd.source_doc_id, c.chunk_index, c.text), "text": c.text})["result"]
               for c in chunks]
    clusters = disambiguate(results, entity_rules=my_rules)
    resolution = resolve_entities(clusters, results, resolver=my_resolver, entity_rules=my_rules)
    content_hash = hashlib.sha256(sd.text.encode("utf-8")).hexdigest()
    pack_store(ws, GraphWriter, checkpoint_dir=cache_dir).write_document(sd.source_doc_id, content_hash, resolution)

pipeline = build_ingestion(extractor, document_hook=entity_graph_hook)
```

- The hook receives the workspace, the parsed source document (`sd.source_doc_id`, `sd.text`) and the document's
  chunks (each with `chunk_id`, `chunk_index`, `text`).
- Each graph extractor implements the graph-extraction protocol `GraphExtractor` (`rag_wright.pack_sdk`)
  (`name`, and `extract(chunk_id, text) -> ExtractionResult`, whose `entity_mentions` are `EntityMention`s); this
  is a different protocol from the ingestion `Extractor` you pass to `build_ingestion`. `extractors` is required:
  the engine has no default extractor stack.
- The generic graph targets are `EntityNode` and `RelationshipFact` (`rag_wright.pack_sdk`); their type
  fields are opaque strings your domain names.
- `GraphWriter` writes `Entity` nodes and `Relationship` edges, and skips a document whose content hash it has
  already written. A linked entity's node key is its canonical id; an unlinked one is `UNLINKED:<normalized name>`
  with an empty `canonical_id`.
- These building blocks are on the pack tier `rag_wright.pack_sdk`, not on `rag_wright.api`; `pack_store(ws,
  GraphWriter, ...)` hands `GraphWriter` the workspace's store. Run the graph off the event loop
  (`asyncio.to_thread`) if your extractors are slow.

### The `entity_id` rule

`entity_id` is the canonical registry id and is **load-bearing**: a non-canonical id fragments the entity graph
across surface-form variants (and breaks the join to the records that cite the entity). Resolve to one canonical id
per entity; keep it stable.

## Known gap (new-domain exposure), partly closed: tracked for the engine

`build_ingestion(document_hook=)` is now a public per-document seam, so a domain runs its entity graph and resolver
there (the recipe above). Still open (engine gap G1): `entity_resolution` and `entity_disambiguation` are internal
steps (ADR-0118, EP-CORE-1b-iii), not invocable-by-name capabilities, and there is no resolver/registry hook on
`EngineConfig` or `rag_wright.api`. The building blocks themselves (`build_graph_extraction`, `disambiguate`,
`resolve_entities`, `GraphWriter`, their contracts `ExtractionResult`, `EntityMention`, `ChunkId`, `EntityId`, and
the registry `EntityRegistry`, `RegistryRecord`) are public on `rag_wright.pack_sdk`, and the role rules are
injectable as `EntityRules`. What stays fixed is the name normalizer the clustering uses (engine gap G13).

## An example from the contract domain

The contract reference implementation (now a separate repository) populates its registry from a public company
register and resolves contract parties to that register's ids; that choice of authority is **the contract domain's**,
not an engine assumption. It runs extraction, disambiguation and resolution inside its own contract pipeline.
Next: [authoring capabilities](authoring-capabilities.md).
