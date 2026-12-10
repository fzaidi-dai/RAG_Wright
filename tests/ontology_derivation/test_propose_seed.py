"""OD-7b: Propose sees the seed. Each unit's prompt carries a term sheet of the seed classes, values and properties
nearest to it, each by its best match over the unit's spans (BGE-M3 in the engine; a fake embedder here), with their parent
chain, domain and range, and a few siblings each so the seed's naming conventions show by example. Hermetic: a fake model factory and a fake embedder."""

from __future__ import annotations

from rag_wright.ontology.derivation import propose_terms
from rag_wright.ontology.matching import Term
from tests.ontology_derivation.test_propose_ground import UNITS, FakeStructured

# axis 0: "works" (unit 0 is about road works); axis 1: "agreements" (unit 1)
SEED = [Term("x:Works", "class", "Works", "Construction work."),
        Term("x:Roads", "value", "Construction work for roads", "", "x:scheme", parents=("x:Works",)),
        Term("x:Bridges", "value", "Construction work for bridges", "", "x:scheme", parents=("x:Works",)),
        Term("x:Tunnels", "value", "Construction work for tunnels", "", "x:scheme", parents=("x:Works",)),
        Term("x:Agreement", "class", "Framework agreement", "An agreement with suppliers."),
        Term("x:duration", "datatype_property", "has duration", "How long it runs.", domain=("x:Agreement",))]
AXIS = {"x:Works": [0.6, 0.4], "x:Roads": [1, 0], "x:Bridges": [1, 0.05], "x:Tunnels": [0.5, 0.5],
        "x:Agreement": [0, 1], "x:duration": [0, 0.9]}


def _embed(texts):
    by_text = {f"{t.label}: {t.definition}": AXIS[t.id] for t in SEED}
    return [by_text.get(text, [0, 1] if "agreement" in text else [1, 0]) for text in texts]


def _reply(n):
    return {"Proposals": [{"candidates": []} for _ in range(n)]}


async def test_EACH_UNIT_SEES_ITS_NEAREST_SEED_TERMS_WITH_PARENTS_AND_SIBLINGS() -> None:
    fake = FakeStructured(_reply(2))
    await propose_terms(UNITS, model="m", structured=fake, seed=SEED, embed=_embed, k=1, siblings=1)
    roads, agreement = fake.prompts[0][2], fake.prompts[1][2]
    assert "Construction work for roads" in roads and "a kind of Works" in roads
    assert "Construction work for bridges" in roads, "a sibling shows how the seed names a value"
    assert "Construction work for tunnels" not in roads, "siblings are capped"
    assert "- Works (class)" in roads and "has duration" in roads, "each kind (class, value, property) is chosen apart"
    assert "- Framework agreement (" not in roads, "only the unit's nearest class"
    assert "- Framework agreement (" in agreement and "Construction work for roads" not in agreement


async def test_A_PROPERTY_IS_SHOWN_WITH_ITS_DOMAIN() -> None:
    fake = FakeStructured(_reply(2))
    await propose_terms(UNITS, model="m", structured=fake, seed=SEED, embed=_embed, k=2, siblings=0)
    assert "has duration (datatype_property): Framework agreement ->" in fake.prompts[1][2]


async def test_WITHOUT_A_SEED_THE_PROMPT_HAS_NO_SHEET() -> None:
    fake = FakeStructured(_reply(2))
    await propose_terms(UNITS, model="m", structured=fake)
    assert "already has" not in fake.prompts[0][2]
