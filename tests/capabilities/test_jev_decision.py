"""ADR-0119: the generic `jev_decision` model capability. Hermetic tests stub the HTTP call and prove the request
shape + parsing, that it's invocable by name as an ASYNC model cap via `ainvoke_model`, and that the sync
`invoke_model` refuses it. A `-m model` live test hits the real OpenRouter Decisions API."""
from __future__ import annotations

import os

import pytest

import rag_wright.capabilities.jev_decision as jd
from rag_wright.api import ainvoke_model, invoke_model
from rag_wright.api import EngineConfig, StoreConfig, WorkspaceHandle


def _handle():
    return WorkspaceHandle(store=object(), config=EngineConfig(store=StoreConfig(host="h", port="1", user="u", password="p")), corpus="c")


class _Resp:
    def __init__(self, data):
        self._d = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._d


class _Client:
    captured = {}

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, headers=None, json=None, timeout=None):
        _Client.captured = {"url": url, "headers": headers, "body": json}
        return _Resp({"answers": {"operative": {"type": "noul", "noul": 0.93}}, "usage": {"cost": 1e-5}})


@pytest.fixture
def _jev_registered(monkeypatch):
    """Register the engine's `jev_decision` manifest into a COPY of the runtime catalog (it ships empty), so the
    by-name invokers resolve it without relying on what another test or the conftest registered."""
    from rag_wright.capabilities import manifests as m

    monkeypatch.setattr(m, "MANIFEST_SPECS", dict(m.MANIFEST_SPECS))
    m.register_capability(next(s for s in m.engine_capabilities() if s.slug == "jev_decision"))


@pytest.fixture
def _stub_http(monkeypatch):
    import httpx
    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")


async def test_jev_decision_builds_request_and_parses(_stub_http):
    out = await jd.jev_decision(None, {"state": "Advertisers must disclose connections.",
                                       "questions": {"operative": {"type": "noul", "instructions": "binding rule?",
                                                                    "criteria": {"true": "rule", "false": "not"}}}})
    assert out["answers"]["operative"]["noul"] == 0.93
    b = _Client.captured["body"]
    assert b["model"] == "typesafe/jev-1.14" and b["state"].startswith("Advertisers")
    assert "operative" in b["questions"] and b["questions"]["operative"]["type"] == "noul"
    assert _Client.captured["headers"]["Authorization"] == "Bearer test-key"


async def test_jev_decision_invocable_by_name_via_ainvoke_model(_stub_http, _jev_registered):
    out = await ainvoke_model("jev_decision",
                              {"state": "x", "questions": {"q": {"type": "noul", "instructions": "?",
                                                                 "criteria": {"true": "a", "false": "b"}}}},
                              resources=_handle())
    assert out["answers"]["operative"]["noul"] == 0.93  # routed through the impl_ref to the stubbed client


def test_sync_invoke_model_refuses_the_async_jev_cap(_jev_registered):
    # jev_decision is an async impl; the sync invoker must redirect to ainvoke_model (EP-API-7 guard).
    with pytest.raises(TypeError, match="ainvoke_model"):
        invoke_model("jev_decision", {"state": "x", "questions": {}}, resources=_handle())


def test_missing_api_key_raises(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    import asyncio
    with pytest.raises(RuntimeError, match="OPENROUTER_API_KEY"):
        asyncio.run(jd.jev_decision(None, {"state": "x", "questions": {}}))


# --- live: real Jev via OpenRouter (opt-in) ---

@pytest.mark.model
@pytest.mark.skipif(not os.getenv("OPENROUTER_API_KEY"), reason="OPENROUTER_API_KEY not set")
def test_jev_decision_live():
    import asyncio
    out = asyncio.run(jd.jev_decision(None, {
        "state": "The advertiser must clearly and conspicuously disclose any material connection.",
        "questions": {"operative": {"type": "noul", "instructions": "Is this a binding operative rule?",
                                    "criteria": {"true": "imposes a binding obligation/prohibition/permission",
                                                 "false": "an example, definition, cross-reference, or description"}}}}))
    v = out["answers"]["operative"]["noul"]
    assert 0.0 <= v <= 1.0 and v > 0.5  # a clear 'must' obligation -> rule


@pytest.mark.model
@pytest.mark.skipif(not os.getenv("OPENROUTER_API_KEY"), reason="OPENROUTER_API_KEY not set")
def test_EVERY_REGISTERED_DECISION_MODEL_ANSWERS_ITSELF_live():
    """Asked without its fallback, which would hide a model id the endpoint does not know (PS-111)."""
    import asyncio

    from rag_wright.models.profiles import DECISION_PROFILES

    asked = {"state": "The shirt is blue.", "questions": {"colour": {
        "type": "choice", "instructions": "Which colour?", "criteria": {"blue": "it is blue", "red": "it is red"}}}}

    async def ask_each():
        return await asyncio.gather(*(jd._decide(p, asked) for p in DECISION_PROFILES.values()), return_exceptions=True)

    answers = dict(zip(DECISION_PROFILES, asyncio.run(ask_each())))
    failed = {name: repr(a) for name, a in answers.items() if isinstance(a, BaseException)}
    assert not failed, failed
    assert {a["answers"]["colour"]["choice"] for a in answers.values()} == {"blue"}


# --- ADR-0119: the decision-model profile ---


def test_decision_profile_resolves_and_defaults():
    from rag_wright.models.profiles import decision_profile
    p = decision_profile()  # default
    assert p.model_id == "jev-1.14" and p.served == "typesafe/jev-1.14"
    assert p.endpoint.endswith("/api/alpha/decisions") and p.api_key_env == "OPENROUTER_API_KEY"
    assert 0.0 < p.op_threshold <= 1.0 and 0.0 < p.multilabel_threshold <= 1.0
    # a raw/unregistered id still works (used as its own served id) -> swapping is config, not code
    raw = decision_profile("typesafe/jev-1.16")
    assert raw.served == "typesafe/jev-1.16"


def test_the_other_decision_models_stay_registered():
    """ADR-0147: Jev failed upstream on 2026-11-26 and Perplexity's decider was the default until it returned; both
    stay selectable by `RAG_DECISION_MODEL`, with no edit beyond that."""
    from rag_wright.models.profiles import decision_profile

    assert decision_profile("jev-1.13").served == "typesafe/jev-1.13"
    assert decision_profile("jev-latest").served == "~typesafe/jev-latest"  # OpenRouter's aliases start with `~`
    assert {decision_profile(jev).fallback for jev in ("jev-1.13", "jev-1.14", "jev-latest")} == {"pplx-decider-v1.2"}
    assert decision_profile("pplx-decider-v1.2").served == "perplexity/pplx-decider-v1.2"


def test_jev_decision_uses_profile_served_id_and_key_env(_stub_http):
    import asyncio
    asyncio.run(jd.jev_decision(None, {"state": "x", "questions": {"q": {"type": "noul", "instructions": "?",
                                                                         "criteria": {"true": "a", "false": "b"}}}}))
    assert _Client.captured["body"]["model"] == "typesafe/jev-1.14"  # from the profile, not hardcoded


async def test_a_jev_call_is_metered_like_any_model_call(_stub_http):
    """ING-4c: the decisions endpoint returns its own `usage` (cost); it lands in `measure_usage` -- a paid call is
    never invisible to the meter."""
    from rag_wright.api import measure_usage

    with measure_usage() as usage:
        await jd.jev_decision(None, {"state": "x", "questions": {"q": {"type": "noul", "instructions": "?",
                                                                      "criteria": {"true": "a", "false": "b"}}}})
    assert usage.calls == 1 and usage.cost_usd == pytest.approx(1e-5) and usage.calls_without_cost == 0
    assert list(usage.by_model) == ["jev-1.14"]


# --- PS-89: a decision model that is down falls back to another --------------------------------------------------


class _Down(Exception):
    pass


def _one_model_down(monkeypatch, down: set[str]) -> list[str]:
    """The Decisions API with the served ids in `down` failing, as Jev did on 2026-11-26; the served ids asked, in
    order."""
    import httpx

    asked: list[str] = []

    class Client(_Client):
        async def post(self, url, headers=None, json=None, timeout=None):
            asked.append(json["model"])
            if json["model"] in down:
                raise _Down(f"400 Unknown model: {json['model']}")
            return _Resp({"answers": {"q": {"type": "noul", "noul": 0.8}}, "usage": {"cost": 1e-6}})

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    return asked


_Q = {"state": "x", "questions": {"q": {"type": "noul", "instructions": "?", "criteria": {"true": "a", "false": "b"}}}}


async def test_A_MODEL_THAT_IS_DOWN_FALLS_BACK_AND_SAYS_WHICH_ANSWERED(monkeypatch):
    """**Measured 2026-11-26**: every Jev version failed upstream with `Unknown model`, and every product's decision
    paths fell back to the LLM, with one warning per process to say so."""
    asked = _one_model_down(monkeypatch, {"typesafe/jev-1.14"})

    out = await jd.jev_decision(None, _Q)

    assert asked == ["typesafe/jev-1.14", "perplexity/pplx-decider-v1.2"]
    assert out["answers"]["q"]["noul"] == 0.8 and out["answered_by"] == "pplx-decider-v1.2"


async def test_A_MODEL_THAT_ANSWERS_IS_NAMED_AND_NOTHING_ELSE_IS_ASKED(monkeypatch):
    asked = _one_model_down(monkeypatch, set())

    out = await jd.jev_decision(None, _Q)

    assert asked == ["typesafe/jev-1.14"] and out["answered_by"] == "jev-1.14"


async def test_THE_FALLBACK_IS_TRIED_ONCE_AND_BOTH_DOWN_RAISES(monkeypatch):
    asked = _one_model_down(monkeypatch, {"typesafe/jev-1.14", "perplexity/pplx-decider-v1.2"})

    with pytest.raises(_Down):
        await jd.jev_decision(None, _Q)
    assert asked == ["typesafe/jev-1.14", "perplexity/pplx-decider-v1.2"]


async def test_A_PROFILE_WITH_NO_FALLBACK_FAILS_AS_BEFORE(monkeypatch):
    asked = _one_model_down(monkeypatch, {"perplexity/pplx-decider-v1.2"})

    with pytest.raises(_Down):
        await jd.jev_decision(None, {**_Q, "model": "pplx-decider-v1.2"})
    assert asked == ["perplexity/pplx-decider-v1.2"]


async def test_a_decision_is_traced_as_a_generation(_stub_http, monkeypatch):
    """PS-99: a decision was metered but never traced, so a run's routing and a decision eval left no trace."""
    from rag_wright.models import tracing

    opened, finished = [], []
    monkeypatch.setattr(tracing, "start_generation", lambda **kw: opened.append(kw) or "gen")
    monkeypatch.setattr(tracing, "finish_generation", lambda gen, **kw: finished.append((gen, kw)))
    await jd.jev_decision(None, {"state": "s", "questions": {"q": {"type": "noul"}}})
    assert opened[0]["model"] == "jev-1.14" and opened[0]["stage"] == "decision"  # the profile id, as metered
    gen, done = finished[0]
    assert gen == "gen" and done["cost"] == 1e-5 and done["output"]["answers"]["operative"]["noul"] == 0.93
