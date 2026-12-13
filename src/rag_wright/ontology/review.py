"""OD-10a (FR-C.8, ADR-0163): review export and import. A proposal is reviewed before anything uses it.

`review_items` exports what needs a person: each new term below `sure` confidence (Link sets no confidence yet, so
today that is every new term), each uncertain, rejected and conflicting term, and every proposed store property (its
vertex, name and type). `apply_decisions` applies a reviewer's decisions to a copy of the proposal:

- a term: accept (into `new_terms`, minted in the run's namespace if it was not; a decision may give its parent or
  kind), reject (into `rejected`) or synonym (into `covered`, as a wording of `seed_term`);
- a conflict or a source issue (OD-19d): reject drops it; accept keeps it;
- a store property: accept (optionally renamed or retyped; renaming the key renames the unique index) or reject.

The store schema is recomputed from the reviewed terms, keeping an earlier review's schema for a class still there,
and the decisions are kept on the proposal (`decisions`) as labelled data. Undecided items stay as they were. The review
screen is the product's.
"""

from __future__ import annotations

from rag_wright.contracts.ontology_derivation import (CoveredTerm, OntologyProposal, ProposedTerm, ReviewDecision,
                                                      ReviewItem, SchemaProperty, SchemaProposal)
from rag_wright.ontology.derivation import _local_name, schema_proposals


def _schema(proposal: OntologyProposal) -> list[SchemaProposal]:
    """The store schema of `proposal`'s new classes, an earlier review's entry kept for a class still there."""
    reviewed = {s.term: s for s in proposal.schema_proposals}
    return [reviewed.get(s.term, s) for s in schema_proposals(proposal)]


def _term_item(t: ProposedTerm, item, reason: str) -> ReviewItem:
    return ReviewItem(id=t.id, item=item, label=t.label, reason=reason, evidence=t.evidence, proposed={
        "kind": t.kind, "parent": t.parent, "domain": t.domain, "range": t.range, "in_scheme": t.in_scheme})


def review_items(proposal: OntologyProposal, *, sure: float = 0.5) -> list[ReviewItem]:
    """Everything in `proposal` a person decides (OD-10a)."""
    items = [_term_item(t, "new_term", f"a new term, confidence {t.confidence:.2f}")
             for t in proposal.new_terms if t.confidence < sure]
    items += [_term_item(t, "uncertain", "close to a seed term: the same, or new?") for t in proposal.uncertain]
    items += [_term_item(t, "rejected", "judged not a term of the domain") for t in proposal.rejected]
    items += [ReviewItem(id=f"conflict:{i}", item="conflict", label=c.seed_term, reason=c.note, evidence=c.evidence)
              for i, c in enumerate(proposal.conflicts)]
    items += [ReviewItem(id=f"source_issue:{i}", item="source_issue", label=x.source, reason=x.note,
                         evidence=x.evidence, proposed={"issue": x.issue}) for i, x in enumerate(proposal.source_issues)]
    items += [ReviewItem(id=f"{s.vertex_name}.{p.name}", item="store_property", label=p.name, reason=s.reason,
                         proposed={"vertex": s.vertex_name, "name": p.name, "type": p.type})
              for s in _schema(proposal) for p in s.properties]
    return items


def apply_decisions(proposal: OntologyProposal, decisions: list[ReviewDecision]) -> OntologyProposal:
    """`proposal` with `decisions` applied (a copy; the input is untouched) and recorded (OD-10a)."""
    items = {i.id: i for i in review_items(proposal, sure=1.1)}
    out = proposal.model_copy(deep=True)
    terms = {t.id: t for t in out.new_terms + out.uncertain + out.rejected}
    placed: dict[str, list] = {}  # term id -> the list it now belongs in (None: covered)
    dropped: set[str] = set()  # the conflicts and source issues rejected
    store: list[ReviewDecision] = []
    for d in decisions:
        item = items.get(d.id)
        if item is None:
            raise ValueError(f"no review item {d.id!r}")
        if item.item == "store_property":
            if d.action == "synonym":
                raise ValueError(f"a store property is accepted or rejected, not a synonym: {d.id!r}")
            store.append(d)
        elif item.item in ("conflict", "source_issue"):
            if d.action == "reject":
                dropped.add(d.id)
        elif d.action == "synonym" and not d.seed_term:
            raise ValueError(f"a synonym names its seed_term: {d.id!r}")
        else:
            t = terms[d.id]
            t.parent = d.parent or t.parent
            t.kind = d.kind or t.kind
            placed[d.id] = d
    taken = {t.id[len(out.namespace):] for t in out.new_terms if t.id.startswith(out.namespace)}
    new, rejected, uncertain = [], [], []
    origin = {t.id: home for home, ts in ((new, out.new_terms), (uncertain, out.uncertain), (rejected, out.rejected))
              for t in ts}
    for t in out.new_terms + out.uncertain + out.rejected:
        d = placed.get(t.id)
        home = origin[t.id] if d is None else new if d.action == "accept" else rejected if d.action == "reject" \
            else None
        if home is None:
            out.covered.append(CoveredTerm(seed_term=d.seed_term, label=t.label, evidence=t.evidence))
            continue
        if home is new and not t.id.startswith(out.namespace):
            t.id = out.namespace + _local_name(t.label, taken)
        home.append(t)
    out.new_terms, out.uncertain, out.rejected = new, uncertain, rejected
    out.conflicts = [c for i, c in enumerate(out.conflicts) if f"conflict:{i}" not in dropped]
    out.source_issues = [x for i, x in enumerate(out.source_issues) if f"source_issue:{i}" not in dropped]
    schema = {s.vertex_name: s for s in _schema(out)}
    for d in store:
        vertex, name = d.id.split(".", 1)
        s = schema.get(vertex)
        if s is None:  # its class was rejected or made a synonym in this review
            continue
        props = []
        for p in s.properties:
            if p.name != name:
                props.append(p)
            elif d.action == "accept":
                props.append(SchemaProperty(name=d.name or p.name, type=d.type or p.type))
        key = s.unique_index
        if key == name:
            key = (d.name or name) if d.action == "accept" else None
        schema[vertex] = s.model_copy(update={"properties": props, "unique_index": key})
    out.schema_proposals = list(schema.values())
    out.decisions = [*proposal.decisions, *decisions]
    return out


__all__ = ["apply_decisions", "review_items"]
