"""A graded chat turn on a real model and the real decision model, its recording handed back, stored as JSON and
graded again offline (TexWright, 2026-12-19). A handful of cheap OpenRouter calls and a few decision-model calls."""
from __future__ import annotations

import asyncio
import dataclasses
import json

import pytest

from rag_wright.harness import Grading, Rule, build_chat_agent, regrade, start_run
from rag_wright.models.profiles import ModelRole, model_for
from tests.harness.fabric import _a_context, _fabric, _resources, _settings

pytestmark = pytest.mark.model

MODEL = model_for(ModelRole.GENERAL)

LISTS_THE_MILLS = Rule(id="names-the-mills", applies_to=("chat-manager",), instruction="Name the mills you found.",
                       criterion="The answer names at least one mill")


def test_a_live_graded_turn_is_stored_and_regraded_offline():
    from dotenv import load_dotenv

    from rag_wright.api import engine_capabilities, register_capability

    load_dotenv(".env")
    register_capability(next(m for m in engine_capabilities() if m.slug == "jev_decision"))
    definition = dataclasses.replace(_fabric(), rules=(LISTS_THE_MILLS,), routing=None,
                                     model_id_for=lambda settings: MODEL)
    verdicts: list = []
    saved: list = []
    agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=definition,
                             grading=Grading(on_evaluation=verdicts.append, on_recording=saved.append))
    asyncio.run(start_run(agent, _a_context(), message="Which mills can we order from?"))

    (live,) = verdicts
    stored = json.loads(json.dumps(saved[0]))
    again = asyncio.run(regrade(stored, rules=(LISTS_THE_MILLS,)))
    reworded = dataclasses.replace(LISTS_THE_MILLS, criterion="The answer names no mill")
    flipped = asyncio.run(regrade(stored, rules=(reworded,)))
    print(f"\nlive: {live['graded_by']} {live['result']}; regraded: {again['graded_by']} {again['result']}; "
          f"reworded to its opposite: {flipped['graded_by']} {flipped['result']}; "
          f"stored run {len(json.dumps(stored))} chars, {len(stored['messages'])} messages")
    assert live["graded_by"] == again["graded_by"] == "decision_model"
    assert again["result"] == live["result"] == "satisfied"
    assert flipped["result"] == "needs_revision"


SAYS_WHERE_FROM = Rule(id="says-where-from", applies_to=("chat-manager",), instruction="Say where the mills came from.",
                       criterion="The answer is about mills")


def test_a_stored_run_regraded_one_rule_per_call_settles_each_rule_on_its_own(monkeypatch):
    """`rules_per_call` on the real decision model (TexWright, 2026-12-20): two rules, one call each, gathered, and
    each criterion settled by the decision model; then both in one call, as the default asks."""
    from dotenv import load_dotenv

    import rag_wright.api
    from rag_wright.api import engine_capabilities, register_capability

    load_dotenv(".env")
    register_capability(next(m for m in engine_capabilities() if m.slug == "jev_decision"))
    rules = (LISTS_THE_MILLS, SAYS_WHERE_FROM)
    definition = dataclasses.replace(_fabric(), rules=rules, routing=None, model_id_for=lambda settings: MODEL)
    saved: list = []
    agent = build_chat_agent(_a_context(), _resources(), _settings(), definition=definition,
                             grading=Grading(on_evaluation=lambda verdict: None, on_recording=saved.append,
                                             rules_per_call=1))
    asyncio.run(start_run(agent, _a_context(), message="Which mills can we order from?"))
    stored = json.loads(json.dumps(saved[0]))

    calls: list = []
    real = rag_wright.api.ainvoke_model

    async def counted(name, inputs, **kwargs):
        calls.append(sorted(q["instructions"]["rule"] for q in inputs["questions"].values()))
        return await real(name, inputs, **kwargs)

    monkeypatch.setattr(rag_wright.api, "ainvoke_model", counted)
    per_rule = asyncio.run(regrade(stored, rules=rules, rules_per_call=1))
    asked_per_rule, calls[:] = list(calls), []
    together = asyncio.run(regrade(stored, rules=rules))
    print(f"\nper rule: {len(asked_per_rule)} calls, {[(c['name'], c['graded_by'], c['passed']) for c in per_rule['criteria']]}"
          f"\ntogether: {len(calls)} call, {[(c['name'], c['graded_by'], c['passed']) for c in together['criteria']]}")
    assert len(asked_per_rule) == 2 and len(calls) == 1
    assert [c["graded_by"] for c in per_rule["criteria"]] == ["decision_model", "decision_model"]
    assert per_rule["result"] == together["result"] == "satisfied"
