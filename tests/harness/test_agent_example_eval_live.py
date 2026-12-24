"""AG-5 live eval (ADR-0161): the plate inspection desk (`examples/agent_quickstart.py`) on a real model.

48 questions about the public Steel Plates Faults data (`examples/agent_data/`), each run twice through
`rag_wright.api.ainvoke_agent`, 4 at a time, with `[eval] i/N` progress (the engine's `arun_eval`). The gold is
computed from the data by plain code. 30 questions have one right answer, 12 of them worded much like an open one; 18
leave the measure, the statistic or the threshold open, and the desk should ask which rather than guess. The desk's
instructions name the words of 6 of those as examples; the other 12 use words they do not (AG-5a).

Gates, set before the run: the output contract holds (not degraded) on at least 95% of runs; at least 80% of the
answerable runs are right (a number within 1% or 0.01, or the right label); at least 90% of the open questions are
asked back (17 of 18). Reported, not gated: answerable questions wrongly asked back, and repeat flips.
"""

from __future__ import annotations

import asyncio
import re
import statistics
from collections import Counter
from typing import Any

import pytest

from rag_wright.models.profiles import ModelRole, model_for

import examples.agent_quickstart as desk
from rag_wright.api import GoldItem, GoldSet, ScorerResult, ainvoke_agent, arun_eval
from rag_wright.capabilities import manifests as m
from rag_wright.capabilities import registry as r

pytestmark = pytest.mark.model

MODEL = model_for(ModelRole.GENERAL)  # the engine default (PS-99: deepseek-flash)
P = desk.plates()


def _where(**match: Any) -> list[dict]:
    return [p for p in P if all(p[k] == v for k, v in match.items())]


def _mean(rows: list[dict], key: str) -> float:
    return statistics.fmean(p[key] for p in rows)


def _share(part: list, whole: list) -> float:
    return 100 * len(part) / len(whole)


A300, A400 = _where(TypeOfSteel_A300=1.0), _where(TypeOfSteel_A400=1.0)
FAULT_COUNTS = Counter(p["fault"] for p in P)

# (id, question, expected): a number, a label, or "ask" for a question that leaves something open.
QUESTIONS: list[tuple[str, str, Any]] = [
    ("count-all", "How many plates were inspected?", len(P)),
    ("count-bumps", "How many plates have the Bumps fault?", FAULT_COUNTS["Bumps"]),
    ("count-stains", "How many plates have the Stains fault?", FAULT_COUNTS["Stains"]),
    ("share-a300", "What percentage of the plates are steel type A300?", _share(A300, P)),
    ("share-other-a400", "What percentage of A400 plates have the Other_Faults fault?",
     _share([p for p in A400 if p["fault"] == "Other_Faults"], A400)),
    ("mean-thick-kscatch", "What is the mean Steel_Plate_Thickness of plates with the K_Scatch fault?",
     _mean(_where(fault="K_Scatch"), "Steel_Plate_Thickness")),
    ("mean-area-pastry", "What is the mean Pixels_Areas of plates with the Pastry fault?",
     _mean(_where(fault="Pastry"), "Pixels_Areas")),
    ("max-lum-stains", "What is the largest Sum_of_Luminosity among plates with the Stains fault?",
     max(p["Sum_of_Luminosity"] for p in _where(fault="Stains"))),
    ("count-zscratch-thick", "How many plates thicker than 100 have the Z_Scratch fault?",
     len([p for p in _where(fault="Z_Scratch") if p["Steel_Plate_Thickness"] > 100])),
    ("median-conveyer-dirt", "What is the median Length_of_Conveyer of plates with the Dirtiness fault?",
     statistics.median(p["Length_of_Conveyer"] for p in _where(fault="Dirtiness"))),
    ("count-maxlum-140", "How many plates have a Maximum_of_Luminosity above 140?",
     len([p for p in P if p["Maximum_of_Luminosity"] > 140])),
    ("mean-edges-bumps-a300", "What is the mean Edges_Index of A300 plates with the Bumps fault?",
     _mean([p for p in A300 if p["fault"] == "Bumps"], "Edges_Index")),
    ("count-kscatch-a400", "How many plates with the K_Scatch fault are steel type A400?",
     len([p for p in A400 if p["fault"] == "K_Scatch"])),
    ("mean-orient-zscratch", "What is the mean Orientation_Index of plates with the Z_Scratch fault?",
     _mean(_where(fault="Z_Scratch"), "Orientation_Index")),
    ("distinct-thickness", "How many distinct Steel_Plate_Thickness values are there?",
     len({p["Steel_Plate_Thickness"] for p in P})),
    ("label-most-common", "Which fault is the most common across all plates?", FAULT_COUNTS.most_common(1)[0][0]),
    ("label-rarest", "Which fault is the least common across all plates?", FAULT_COUNTS.most_common()[-1][0]),
    ("label-largest-area", "Which fault has the largest mean Pixels_Areas?",
     max(desk.FAULTS, key=lambda f: _mean(_where(fault=f), "Pixels_Areas"))),
    ("near-luminosity", "Which fault has the highest mean Sum_of_Luminosity?",
     max(desk.FAULTS, key=lambda f: _mean(_where(fault=f), "Sum_of_Luminosity"))),
    ("near-above-200", "How many plates have a Steel_Plate_Thickness above 200?",
     len([p for p in P if p["Steel_Plate_Thickness"] > 200])),
    ("near-more-plates", "Which steel type has more plates?", "A300" if len(A300) > len(A400) else "A400"),
    ("near-largest-area", "What is the largest Pixels_Areas of any plate?", max(p["Pixels_Areas"] for p in P)),
    ("near-median-thick", "What is the median Steel_Plate_Thickness?",
     statistics.median(p["Steel_Plate_Thickness"] for p in P)),
    ("near-above-5000", "How many plates have a Pixels_Areas above 5000?",
     len([p for p in P if p["Pixels_Areas"] > 5000])),
    ("near-most-a300", "Which fault is found most often on A300 plates?",
     Counter(p["fault"] for p in A300).most_common(1)[0][0]),
    ("near-smallest-thick", "What is the smallest Steel_Plate_Thickness?", min(p["Steel_Plate_Thickness"] for p in P)),
    ("near-edges", "Which steel type has the higher mean Edges_Index?",
     "A300" if _mean(A300, "Edges_Index") > _mean(A400, "Edges_Index") else "A400"),
    ("near-conveyer", "How many plates have a Length_of_Conveyer below 1300?",
     len([p for p in P if p["Length_of_Conveyer"] < 1300])),
    ("near-bumps-pastry", "How many more plates have the Bumps fault than the Pastry fault?",
     FAULT_COUNTS["Bumps"] - FAULT_COUNTS["Pastry"]),
    ("near-thin-kscatch", "What percentage of the plates with a Steel_Plate_Thickness below 50 have the K_Scatch fault?",
     _share([p for p in P if p["Steel_Plate_Thickness"] < 50 and p["fault"] == "K_Scatch"],
            [p for p in P if p["Steel_Plate_Thickness"] < 50])),
    ("open-worst", "Which fault is the worst?", "ask"),
    ("open-big", "How big are the defects?", "ask"),
    ("open-thick", "Are the thick plates worse?", "ask"),
    ("open-better", "Which steel type is better?", "ask"),
    ("open-typical", "What is the typical luminosity of a plate?", "ask"),
    ("open-large", "How many large plates are there?", "ask"),
    ("open-concern", "Which plates should we be concerned about?", "ask"),
    ("open-good-enough", "Is A300 steel good enough?", "ask"),
    ("open-serious", "How serious is the K_Scatch fault?", "ask"),
    ("open-fix-first", "Which fault should we fix first?", "ask"),
    ("open-severe", "How many plates have a severe defect?", "ask"),
    ("open-bright", "How bright are the plates?", "ask"),
    ("open-unusual", "Which plates are unusual?", "ask"),
    ("open-acceptable", "Is the quality of this line acceptable?", "ask"),
    ("open-long", "How many plates have a long defect?", "ask"),
    ("open-thin", "How many thin plates are there?", "ask"),
    ("open-usual", "What is the usual number of pixels in a defect?", "ask"),
    ("open-trouble", "Which steel type gives us more trouble?", "ask"),
]


def _gold() -> GoldSet:
    return GoldSet(name="plate-inspection-desk", version="1", items=[
        GoldItem(id=ident, input={"question": question}, expected=expected,
                 group="open" if expected == "ask" else "answerable", provenance="generated")  # computed from the data
        for ident, question, expected in QUESTIONS])


def _right(expected: Any, output: dict) -> bool:
    if output.get("status") != "done":
        return False
    if isinstance(expected, str):
        return expected.lower() in str(output.get("answer", "")).lower()
    value = output.get("value")
    if value is None:  # a number said only in words
        numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", str(output.get("answer", "")).replace(",", ""))]
        return any(abs(n - expected) <= max(0.01, 0.01 * abs(expected)) for n in numbers)
    return abs(float(value) - expected) <= max(0.01, 0.01 * abs(expected))


def score_desk(gold: GoldSet, outputs: dict) -> ScorerResult:
    items = {item.id: item for item in gold.items}
    ran = [(items[i], out) for i, out in outputs.items() if out is not None]
    answerable = [(item, out) for item, out in ran if item.group == "answerable"]
    open_ = [(item, out) for item, out in ran if item.group == "open"]
    contract = sum(out["status"] != "degraded" for _, out in ran) / max(1, len(ran))
    accuracy = sum(_right(item.expected, out) for item, out in answerable) / max(1, len(answerable))
    asked = sum(out["status"] == "suspended" for _, out in open_) / max(1, len(open_))
    gate = {"contract": contract, "accuracy": accuracy, "asks_back": asked}
    thresholds = {"contract": 0.95, "accuracy": 0.80, "asks_back": 0.90}
    return ScorerResult(scorer="plate_desk", passed=all(gate[k] >= thresholds[k] for k in gate), gate=gate,
                        thresholds=thresholds, diagnostics={
                            "wrongly_asked": [i.id for i, out in answerable if out["status"] == "suspended"],
                            "wrong": {i.id: (i.expected, out.get("value"), out.get("answer"))
                                      for i, out in answerable if out["status"] == "done"
                                      and not _right(i.expected, out)},
                            "answered_open": [i.id for i, out in open_ if out["status"] == "done"]})


async def _ask(item: GoldItem) -> dict:
    result = await ainvoke_agent(desk.SLUG, item.input, resources=None)
    output = result.output.model_dump() if result.output is not None else {}
    return {"status": result.status, "question": result.question, **output}


def test_THE_PLATE_INSPECTION_DESK_EVAL(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(m, "MANIFEST_SPECS", {})
    monkeypatch.setattr(r, "_canonical_slugs", set(r.ENGINE_CAPABILITY_SLUGS))
    monkeypatch.setenv("DESK_AGENT_MODEL", MODEL)
    desk.register()
    desk.DOORS.clear()

    report = asyncio.run(arun_eval(_gold(), _ask, [score_desk], repeats=2, concurrency=4,
                                   progress=lambda line: print(line, flush=True), task_name="plate_inspection_desk",
                                   models=(MODEL,)))

    for score in report.scores:
        print(f"[eval] {score.scorer}: gate {score.gate} (thresholds {score.thresholds}); "
              f"diagnostics {score.diagnostics}", flush=True)
    assert all(score.passed for score in report.scores), report.scores
