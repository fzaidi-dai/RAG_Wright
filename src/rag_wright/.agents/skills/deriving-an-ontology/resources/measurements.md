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

## Dead ends (do not repeat)

- **A second model judging whether each quote supports its candidate** (two models, reasoning on and off): rejected 0
  to 11 of about 150 candidates, differently each run. Ground stays deterministic.
- **Asking "is it a domain term?" once:** kept every term.
- **Termhood questions that did not separate keep from reject:** "can you name its instances?", "would another
  document reuse it?", "is it named in the text?".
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
