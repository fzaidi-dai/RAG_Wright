# Classification and decision models

A "do everything" model call over every unit of a long document bundles separable decisions, and most are cheaper,
faster and steadier as a deterministic rule, a trained classifier or a typed decision model. This page is the
framework; the skills hold the method: `classifier-opportunity-analysis` (find them), `creating-evals` (eval first),
`decision-model` (ask one well), `setfit` and `laya` (train one), `authoring-a-capability` (register it).

## 1. Match the mechanism to the decision

| decision | mechanism |
|---|---|
| unit boundary | layout and numbering first; a decision model only for the uncertain residue, through `boundary_decider` |
| closed value with a listable cue | a deterministic rule |
| single label from a closed set | a classifier or a decision model |
| several soft tags | a top-k classifier |
| verbatim text | the verbatim span, deterministically |
| open or numeric values | deterministic candidates, then a decision model saying what each is |
| checking extracted values | a decision model, one yes/no question per value |
| free text, synthesis | an LLM |

Ingestion, which runs per unit over long documents, is where this pays; query time is low volume. Decide the role
first: a soft tag that only adds guidance tolerates modest accuracy; a hard gate needs high accuracy and a fallback.
In the contract domain (RuleWright reference) the decision model matched or beat the LLM on boundaries, judging and
residual values at a small fraction of the cost (ADR-0040, ADR-0122); numbers never transfer, so measure on your data.

## 2. Pick the builder, by the eval

- **Trained classifier (SetFit)**: cheap per unit on CPU, needs labelled data. The `setfit` skill.
- **Managed decision model (Jev)**: a typed, calibrated answer (`noul` yes/no, `choice`, `score`) with no training
  (ADR-0119). Try it first when data is scarce or labels ambiguous.
- **Open decision model (Laya)**: open weights, must be fine-tuned; for on-premises or data-residency needs. The
  `laya` skill.

A/B them, and the LLM, on the capability's eval, selecting on the gate, cost and calibration. The training data is
the eval.

Running a decision model at ingestion: its answers can change between identical calls (flips sit near 0.5 and mean
the question is ambiguous: fix the question, do not vote); cache decisions keyed by model, prompt and inputs
([G6](_engine-gaps.md)); keep a setting that puts each decision back on the LLM.

## 3. Wire it behind a capability

A classifier or decision model is a `model` capability with an `impl_ref`, invoked by name
([Authoring capabilities](authoring-capabilities.md)). `jev_decision` is the engine's; register it from
`engine_capabilities()`. It needs its profile's key (`OPENROUTER_API_KEY` by default).

```python
out = await ainvoke_model("jev_decision", {
    "state": "<the rubric, stated once>\n\n<the numbered items>",
    "questions": {"c0": {"type": "choice", "instructions": "Candidate [0]",
                         "criteria": {"batch_id": "the identifier of the production batch", "none": "none of these"}}},
}, resources=ws)
out["answers"]["c0"]   # {"type": "choice", "choice": ..., "probabilities": {...}}
```

- A `DecisionModelProfile` holds the model id, served id, endpoint, `api_key_env`, timeout, thresholds and a
  `fallback` model asked once on failure; the reply's `answered_by` says which answered. `RAG_DECISION_MODEL` or the
  `model` input picks the profile (default `jev-1.14`, falling back to `pplx-decider-v1.2`). Point at your own server
  (a served Laya) with `register_decision_profile(DecisionModelProfile(model_id="laya-onprem", endpoint=...))`.
- Options and criteria live in the pack ([Ontology authoring](ontology-authoring.md)).
- An abstention or low confidence routes to a fallback or an explicit "ambiguous", never a silent wrong answer.

## 4. Swapping the decision behind a hook

A hook is where a domain decision plugs into an engine pipeline: `span_tagger=` on `build_ingestion` gives each span
its soft tags, for example. Keep the model out of the hook. The hook invokes a `model` capability **of your own** by
name, and that capability's `impl_ref` says what answers it: a trained classifier, the decision model or an LLM.
Trying another model is then a registration change: register a manifest under the same slug with a different
`impl_ref` (`register_capability` replaces a manifest by slug). The hook, the pipeline and the eval stay as they are.

The hook. The capability's contract is yours to define; here it takes `{"texts": [...]}` and returns one
`{"tags": [...], "scores": {label: probability}}` per text, tags strongest first:

```python
from rag_wright.api import TaggedSpan, ainvoke_model


def make_span_tagger(ws, slug="span_labelling"):
    """A span_tagger for build_ingestion that asks the `slug` capability, whatever implements it."""
    async def tag(chunk_text, spans):
        out = await ainvoke_model(slug, {"texts": [s.text for s in spans]}, resources=ws)
        return [TaggedSpan(span=s, tags=r["tags"], scores=r["scores"]) for s, r in zip(spans, out["results"])]
    return tag
```

Two implementations of that one contract. A trained classifier (sync, so `ainvoke_model` runs it off the event
loop), and the decision model: one `choice` question per span, all of a chunk's spans in one call, with a `none`
option so it can abstain. The labels and their one-line definitions belong in your pack's `.ttl` (ADR-0066); they are
inline here only to keep the example short.

```python
from rag_wright.api import ainvoke_model

LABELS = {
    "batch_id": "states the identifier of a production batch",
    "test_result": "states a measured test value",
    "none": "none of these",
}


def classifier_span_labelling(resources, inputs):
    results = []
    for probs in my_classifier.predict_proba(inputs["texts"]):   # your model: one {label: probability} per text
        tags = sorted((k for k, p in probs.items() if p >= 0.2), key=probs.get, reverse=True)[:3]
        results.append({"tags": tags, "scores": probs})
    return {"results": results}


async def jev_span_labelling(resources, inputs):
    texts = inputs["texts"]
    state = "Label each numbered item by what it states.\n\n" + "\n".join(f"[{i}] {t}" for i, t in enumerate(texts))
    questions = {f"s{i}": {"type": "choice", "instructions": f"Item [{i}]", "criteria": LABELS}
                 for i in range(len(texts))}
    out = await ainvoke_model("jev_decision", {"state": state, "questions": questions}, resources=resources)
    results = []
    for i in range(len(texts)):
        answer = out["answers"][f"s{i}"]
        scores = {k: p for k, p in answer["probabilities"].items() if k != "none"}
        results.append({"tags": [] if answer["choice"] == "none" else [answer["choice"]], "scores": scores})
    return {"results": results}
```

The swap. Both functions live in a module of yours (`my_product.caps.labelling` here); the manifest names the one in
use. `jev_decision` is an engine capability, registered from `engine_capabilities()`:

```python
from rag_wright.api import CapabilityManifest, engine_capabilities, register_capability


def register_span_labelling(impl):
    register_capability(CapabilityManifest(
        slug="span_labelling",
        kind="model",
        display_name="Span labelling",
        description="Soft labels for each span, with a probability per label.",
        representative_queries=("label these spans",),
        impl_ref=f"my_product.caps.labelling:{impl}",
    ))


USED = {"jev_decision"}                                  # the engine capabilities this product calls
for m in engine_capabilities():
    if m.slug in USED:
        register_capability(m)
register_span_labelling("classifier_span_labelling")   # the current arm
register_span_labelling("jev_span_labelling")          # the other arm: the same slug, replaced
```

Fill `scores`, not only `tags`. A unit is labelled and cited by its representative span, and a
`unit_representative` that votes reads `TaggedSpan.scores`; a tagger that returns tags alone leaves it nothing to
vote with. A `choice` answer carries a probability for every option, so the decision model's scores come for free.
A voting rule (the contract domain chose its own by measurement, ADR-0126):

```python
from rag_wright.api import build_ingestion


def vote(members):
    """The unit's label is the one with the highest probability summed over its members; the member most confident
    in that label represents it."""
    totals = {}
    for m in members:
        for label, p in m.scores.items():
            totals[label] = totals.get(label, 0.0) + p
    if not totals:
        return members[0]
    label = max(totals, key=totals.get)
    best = max(members, key=lambda m: m.scores.get(label, 0.0))
    return best.model_copy(update={"primary": label})


pipeline = build_ingestion(my_extractor, span_tagger=make_span_tagger(ws), unit_representative=vote)
```

Before you choose an arm:

- **Measure both on the same gold** (section 3, the `creating-evals` skill). Judge by the per-label floor, and by
  top-1 accuracy wherever anything acts on the primary label, not only by top-k recall. Run the comparison on spans
  the pipeline produced (headings, fragments, spans with no label), not only on curated snippets.
- **Count the calls and their cost.** The decision model costs one call per chunk here, recorded in
  `measure_usage`; a classifier costs none. Estimate the count for a bulk run before starting it.
- **Make it repeatable.** The decision model's answers can change between identical calls (section 2); cache them,
  with the prompt in the key, so a re-ingest gives the same tags.
- **A long label list is a harder question.** A `choice` over dozens of options may lose accuracy; measure it. If it
  does, try a two-step question (the group first, then the label within it), and measure that too: a cascade
  multiplies the two steps' errors.
- **The open-weight decision model (Laya)** fits behind the same slug: register its server's
  `DecisionModelProfile` with `register_decision_profile` and select it by id.
