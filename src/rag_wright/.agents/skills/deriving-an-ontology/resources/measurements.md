# What was measured (ontology derivation, 2026-12)

One domain: public procurement (ePO v5.2.0 with CPV division 45 as the gold, 60 English TED notices as the corpus;
93 gold terms the notices name, 31 held out). Directions, not targets.

## The pipeline, end to end (60 notices, augment)

| Measure | First run (OD-6) | With term sheets (OD-7b) | Bar |
|---|---|---|---|
| Recall (exact or factored) | 0.484 | 0.581 | 0.75 |
| Not a duplicate of a seed term | 0.978 | 0.981 | 0.90 |
| Attachment (parents, domains, ranges) | 0.273 | 0.643 (with value sets) | 0.70 |
| Seed untouched; schema valid | 1.0; 1.0 | 1.0; 1.0 | 1.0 |

About $0.16 a run (Qwen for Propose, Jev for the rest).

## Placement (150 seed terms left out one at a time)

| Method | Exact | Top-3 | Graded |
|---|---|---|---|
| Nearest seed concept | 0.07 | | |
| The judge's "broader" | 0.29 | | |
| Choice among seed candidates | 0.57 | | |
| ... with a candidate under another marked | 0.70 | 0.89 | 0.87 |
| ... and a candidate named by the term's words and more never offered (unions excepted) | **0.72** | 0.89 | 0.87 |

The gold parent was among the candidates 0.94 of the time; most remaining misses pick a sibling. Without the
narrower-label rule a term whose own parent is missing can be put under its child ("Construction work" under
"Structures construction work"); treating a union ("Roof repair and maintenance work") as narrower lost five right
parents.

## Termhood (50 reviewed proposed terms)

| | Before (one "domain term?" question) | Three questions combined in code |
|---|---|---|
| Action accuracy | 0.68 (keeps all) | 0.80 |
| Demote right | 0 of 4 | 4 of 4 |
| Reject right | 0 of 9 | 2 of 9 |
| Reviewer-kept terms lost | 0 | 0 |

The bars (generic >= 0.6, fragment >= 0.5, value >= 0.75) were set on this same sample.

## Schema import

A hand-labelled OCDS layout (42 terms): exact precision and recall 1.00. Linked against ePO: 4 covered (3 right, 1
wrong merge), 36 new, 2 uncertain.

With types (OD-9b), the same layout's attributes carry their declared XSD datatypes, exact. pagila (PostgreSQL 18):
its `pg_dump --schema-only` (functions, views, triggers, 52 partitions, a domain, an enum) and its live catalog give the
same 72 terms, types exact.

What only the data shows, measured by dropping every foreign key and reading them back (`infer_postgres`, 1,000 rows a
column):

| Database | Keys dropped | Inferred | Precision | Recall (of those with values) | Decision-model calls | Value sets |
|---|---|---|---|---|---|---|
| pagila, rating enum made text, an 8-row table added | 22 (21 with values) | 22 | 1.00 (one is `store.manager_staff_id`, which pagila never declares) | 0.95 (1.00) | 4, each answered none | the rating's five values; none from the small table |
| Chinook, not seen while the rules were written | 11 | 11 | 1.00 | 1.00 | 3 | one for review: `invoice.billing_country` (24 over 412 rows) |

Two runs, the same keys. The decision model is asked only where several keys hold a column's values and its name names
none: it chose `employee` for Chinook's role-named `support_rep_id` (0.83 and 0.85) and `reports_to` (0.99 and 1.00)
and answered none for the measures whose values are also key values (`length`, `rental_duration`, `quantity`,
`active`, `release_year`: 0.79 to 0.98; the likeliest wrong table at most 0.21). Shown only each table's columns it
chose `employee` for `support_rep_id` at 0.62, and shown each table's first row at 0.68: the row the column's value
names (employee 3, a sales support agent) is what settles it. Two rules came from pagila and were then held out on
Chinook: name evidence reads the column's head word (a first run took `film.rental_duration` for a reference to
`rental`), and a table's own key references another only where its name names it (`film_embedding.film_id`).

## Question coverage (OD-16)

24 procurement questions (`gold/questions/questions.csv`, 14 naming a held-out term), each labelled with the gold
terms it names, asked against the pack without its held-out third:

| Run | Held-out terms flagged | Pack terms covered | Wrong covers | Extra flags | Coverage error |
|---|---|---|---|---|---|
| A document's Propose (term sheet) and Link | 0.47 | 0.87 | 12 | 5 | 0.18 |
| No term sheet; only a key match covers | 0.58 | 0.94 | 1 | 18 | 0.17 |
| Its own instruction (whole phrases, no bare relations) | **0.79** | **0.97** | **0** | 5 | **0.06** |

About 25 Qwen and 110 Jev calls, $0.013. The term sheet made Propose rename question terms to near pack labels
("substation construction work" to "Transformer substation"); the judge, given a bare wording, called held-out work
types the same as a sibling ("Road-repair works" as "Road-maintenance works"). Left: a compound flagged in part
("port lighting equipment" for "Installation of port lighting equipment"), which the reviewer still sees, and a
"how many" read as an attribute `count`, which review rejects.

## Dead ends (do not repeat)

- **A second model judging whether each quote supports its candidate** (two models, reasoning on and off): rejected 0
  to 11 of about 150 candidates, differently each run. Ground stays deterministic.
- **Asking "is it a domain term?" once:** kept every term.
- **Termhood questions that did not separate keep from reject:** "can you name its instances?", "would another
  document reuse it?", "is it named in the text?".
- **A work-or-reading termhood flag** (Auto Ontology: a label ending in optimisation, reduction, migration or fix names
  work done, one ending in coverage, rate, latency or count a reading): it ends no label of the 50-term sample and 3 of
  557 proposed labels, each rightly an attribute (`has Count`); in a domain whose terms are kinds of work ('Tree
  removal', 'Maintenance'), naming work done is what a term does. Check a borrowed word list against your own
  proposals before measuring it.
- **Automating generalise:** no question separated it; it renamed good terms ("Surface water pipe" to "water pipe")
  as often as it fixed one.
- **The nearest seed term as parent** (0.07) and **label votes** alone: parents need a choice among candidates with
  their structure shown.
- **Classes and values as separate families:** a proposer's class-or-value choice hid matches against the seed's
  values (recall 0.04 to 0.22 before they were one family).
- **Conflicts by shared key:** a class and its property normally share one ("Contractor", "specifies Contractor").
- **An outside tool (OntoCast) as the base:** writes its catalog after every document, so documents run one at a time,
  and nothing checks a term against the text; the method above was built instead, borrowing its term sheet and
  termhood ideas.
