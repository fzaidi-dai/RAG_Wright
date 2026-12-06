# Authoring a domain `.ttl` pack

A pack is one Turtle file holding the domain's knowledge: the graph schema, closed value sets, constraints, synonyms
and decision criteria. Code holds mechanism; the pack holds what the domain means (ADR-0066). The engine reads only
the schema declarations, in its `eng:` namespace (`https://ragwright.local/ontology/engine#`); everything else is
read by your own capabilities (with `rdflib` / `pyshacl`), so ingestion and query share one source.

## 1. The graph schema (read by the engine)

```turtle
@prefix eng:  <https://ragwright.local/ontology/engine#> .
@prefix ex:   <https://example.com/mydomain#> .

ex:RecordNode a eng:KgVertexType ;
    eng:vertexName "Record" ;
    eng:kgProperty "record_id:STRING", "category:STRING", "span_id:STRING", "confidence:STRING" ;
    eng:uniqueIndexOn "record_id" .

ex:RelatesToEdgeDecl a eng:KgStructuralEdge ; eng:edgeName "RELATES_TO" .
```

`rag_wright.pack_sdk.load_kg_schema(path)` reads these; `open_workspace` creates each declared vertex type (with
its properties and unique index) and edge type when absent.

- **Declare every type your extractor writes.** Types are not created on write; a write to an undeclared type fails.
- **A pack that gains a property** gets it on the existing database the next time a workspace opens. Nothing is
  altered or dropped: a changed property type, or a numeric type over values stored before it, is logged and left
  for you to migrate (a value that does not convert, `'195 GSM'` for a `DOUBLE`, fails its write and dead-letters
  that document).
- **A measurement is a `DOUBLE`.** A Python float is written as a 64-bit double so it filters and compares exactly;
  declare `FLOAT` only for a value meant to stay at 32 bits.
- **Record types carry provenance**: `span_id` and `confidence` (checked by `check_extraction`,
  [KG construction](kg-construction.md#what-the-engine-checks)).
- `eng:EntityNodeType` and `eng:EntityRelationshipType` may label entity-graph types; no engine code reads them.
- The engine's own types (`Chunk`, `Span`, `Entity`, `Relationship`, `Mentions`, `Document`, `EmbeddedIn`,
  `AttachedTo`) are created by the engine, not declared in a pack.

`EngineConfig.pack` takes one file ([engine gap G9](_engine-gaps.md)); `pack=None` gives the engine types only.

## 2. Knowledge your capabilities read

- **Closed value sets**: your own classes or SKOS concepts, the vocabulary classifiers classify into and
  extraction targets.
- **Constraints**: SHACL `sh:NodeShape`s for applicability and cardinality, validated with `pyshacl` in your own
  hooks; `build_ingestion` has no SHACL step ([G10](_engine-gaps.md)).
- **Synonyms and roll-ups**: `skos:altLabel`, `skos:broader`.
- **Entity rules**: your role words and company forms, read into `EntityRules`
  ([Entity resolution](entity-resolution.md)).
- **Decision criteria** for a decision model: a criterion per option, an option order and one instructions string,
  read with a few lines of `rdflib` ([G7](_engine-gaps.md)) into the questions sent to `jev_decision`
  ([Classification and decision models](classification-and-decision-models.md)). Include a `none` option.

```turtle
@prefix ex:   <https://example.com/mydomain#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .

ex:sampleRoleQuestion ex:questionInstructions "For each numbered candidate, decide what it is in this record." .
ex:role_batch_id a ex:SampleRole ; skos:prefLabel "batch_id" ; ex:roleOrder 0 ;
    ex:decisionCriterion "the identifier of the production batch the record describes" .
ex:role_none     a ex:SampleRole ; skos:prefLabel "none" ; ex:roleOrder 1 ;
    ex:decisionCriterion "none of these" .
```

## Starting from an existing ontology (a bridge pack)

Keep the domain's own ontology untouched as the authority for meaning, and put a bridge `.ttl` beside it: each stored
class becomes an `eng:KgVertexType` (with a unique key and the provenance properties), each traversed object
property an `eng:KgStructuralEdge`, and annotation constraints become SHACL shapes in a separate file. Generate the
bridge from the ontology plus a small reviewed mapping table, with a CI check that regenerates, diffs and fails on any
change. `EngineConfig.pack` takes the bridge.

## No drift

Where a consumer needs a form the ontology cannot express (a prompt overlay), generate it from the pack and have CI
fail on any difference; never hand-copy knowledge into code.

Worked examples: `examples/quickstart_data/pack.ttl` (one `ReportSection` record type) and
`tests/journey/incidents_pack.ttl` (`Incident`, `System`, an `AFFECTS` edge). They show the schema only; the
RuleWright reference repository shows every section. Next: [KG construction](kg-construction.md).
