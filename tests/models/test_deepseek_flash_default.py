"""PS-99 (ADR-0165): the engine-wide default is the named profile `deepseek-flash`, which reaches OpenRouter's moving
alias for the newest DeepSeek Flash, and each call records the dated model the alias resolved to."""
from types import SimpleNamespace

from rag_wright.models import profiles, usage
from rag_wright.models.profiles import ModelRole
from rag_wright.models.seam import _served_model


def test_every_role_defaults_to_deepseek_flash():
    assert profiles._PRODUCT_LLM == "deepseek-flash"
    for role in ModelRole:
        assert profiles.model_for(role) == "deepseek-flash"


def test_deepseek_flash_reaches_openrouters_latest_flash_alias():
    prof = profiles.profile_for("deepseek-flash")
    assert prof.model_id == "deepseek-flash"
    assert prof.backend == "openrouter"
    assert prof.served_model_id == "~deepseek/deepseek-flash-latest"
    assert prof.text_extra_body == {"reasoning": {"enabled": False}}


def test_qwen_stays_selectable(monkeypatch):
    monkeypatch.setenv("RAG_MODEL_ALL", "qwen3.8-27b-modal-or")
    assert profiles.model_for(ModelRole.GENERAL) == "qwen3.8-27b-modal-or"
    assert profiles.profile_for("qwen3.8-27b-modal-or").served_model_id == "qwen/qwen3.8-27b"


def test_usage_records_the_model_each_call_resolved_to():
    with usage.usage_scope() as u:
        usage.record_usage("deepseek-flash", served_model="deepseek/deepseek-v4.1-flash-1214")
        usage.record_usage("deepseek-flash", served_model="deepseek/deepseek-v4.1-flash-1214")
        usage.record_usage("deepseek-flash")
    assert u.by_model["deepseek-flash"].served_models == ["deepseek/deepseek-v4.1-flash-1214"]
    assert u.by_model["deepseek-flash"].calls == 3
    # copied out the way metering does, the row still serializes
    import json
    from dataclasses import asdict
    json.dumps(asdict(u.by_model["deepseek-flash"]))


def test_served_model_is_read_off_the_response():
    assert _served_model(SimpleNamespace(response_metadata={"model_name": "deepseek/deepseek-v4.1-flash-1214"})) \
        == "deepseek/deepseek-v4.1-flash-1214"
    assert _served_model(None) is None
    assert _served_model(SimpleNamespace(response_metadata={})) is None


def test_the_engine_agent_meter_records_a_tool_call_turn(monkeypatch):
    """PS-99: an agent built with `rag_wright.api.agent_chat_model` traced only a turn's text, so a tool-call turn
    (a worker's report among them) recorded no output."""
    import uuid

    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, LLMResult

    from rag_wright.models import tracing
    from rag_wright.models.seam import _AgentCallMeter

    finished = []
    monkeypatch.setattr(tracing, "tracing_on", lambda: True)
    monkeypatch.setattr(tracing, "start_generation", lambda **kw: object())
    monkeypatch.setattr(tracing, "finish_generation", lambda gen, **kw: finished.append(kw))
    meter, run = _AgentCallMeter("deepseek-flash"), uuid.uuid4()
    meter.on_chat_model_start({}, [[]], run_id=run)
    report = AIMessage(content="", tool_calls=[{"name": "Report", "id": "c1", "args": {"status": "done"}}])
    meter.on_llm_end(LLMResult(generations=[[ChatGeneration(message=report)]], llm_output={}), run_id=run)
    assert finished[0]["output"] == {"text": "", "tool_calls": [{"name": "Report", "args": {"status": "done"}}]}
