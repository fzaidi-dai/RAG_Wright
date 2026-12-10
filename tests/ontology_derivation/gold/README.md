# Ontology derivation gold set (OD-1)

Fetched by `scripts/fetch_ontology_derivation_gold.py`; `manifest.json` pins every source and the sha256 of every file.
Do not edit by hand: re-run the script, and it fails if anything differs from the manifest.

| Path | Source | Reuse terms |
|---|---|---|
| `epo/` | eProcurement Ontology v5.2.0 (`ePO_core`, `eNotice`, `eAccess`), github.com/OP-TED/ePO | EUPL 1.2 |
| `cpv/cpv_45.ttl` | CPV 2008 division 45 (construction work), SKOS, Publications Office SPARQL endpoint | Regulation (EC) No 213/2008; reuse under Commission Decision 2011/833/EU (the SKOS data states no licence of its own) |
| `ted/notices.jsonl` | 60 English contract notices (Ireland, Malta; 2024 to 2025; 12 per CPV group 451 to 455), TED Search API | © European Union, TED; reuse under Commission Decision 2011/833/EU |
