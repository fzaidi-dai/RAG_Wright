"""AG-2 (ADR-0161): an agent capability invoked by name -- the `worker` entry, `ainvoke_agent` and `AgentResult`.

`rag_wright.api.ainvoke_agent(name, inputs, resources=...)` validates the inputs against the agent's input contract,
resolves its `impl_ref` to a factory `(resources) -> port`, and returns the output contract (or the manifest's degrade
value), or a suspended result to resume with `run_id` and `answer`. The engine API never imports the harness: the
port is any object with `ask` and `answer` returning an `AgentTurn`; the harness's `AgentCapability` is one, over an
`AgentDoor`. Driven by one scripted model for every tier.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from pydantic import BaseModel, ValidationError

from rag_wright.api import AgentResult, ainvoke_agent
from rag_wright.capabilities import manifests as m
from rag_wright.capabilities import registry as r
from rag_wright.harness import AgentCapability, AgentDoor
from rag_wright.pack_sdk import AgentBoundary
from tests.harness.fabric import _a_context, _fabric, _settings, _resources
from tests.harness.precedents import recording

SCRIPT: list[AIMessage] = []


class MillQuestion(BaseModel):
    requirements: str


class MillAnswer(BaseModel):
    swatches: list[str]


def _call(name: str, args: dict, ident: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": ident, "type": "tool_call"}])


def _door(entry: str, **more: Any) -> AgentDoor:
    model, _offered = recording(*SCRIPT)
    return AgentDoor(definition=_fabric(), resources_for=lambda context: _resources(), settings=_settings(),
                     entry=entry, model=model, **more)


def worker_agent(resources: Any) -> AgentCapability:
    """The worker-entry agent's factory: its `impl_ref`."""
    return AgentCapability(_door("worker", worker="composition_worker"), _a_context(), output=MillAnswer)


def orchestrator_agent(resources: Any) -> AgentCapability:
    """The orchestrator-entry agent's factory. Its output is read from the run's last answer by the product's own
    reader here; by default it is converted by a structured call (ADR-0045)."""
    door = DOORS.setdefault("orchestrator", _door("orchestrator"))
    return AgentCapability(door, _a_context(), output=MillAnswer,
                           read_output=lambda result: {"swatches": [str(result.state["messages"][-1].content)]})


DOORS: dict[str, AgentDoor] = {}


def _register(slug: str, factory: str, **boundary: Any) -> None:
    r.register_canonical_slugs([slug])
    m.register_capability(m.CapabilityManifest(
        slug=slug, kind="agent", display_name=slug, description="Finds the swatches that match a brief.",
        representative_queries=("which swatches match this brief", "find poplin swatches"),
        impl_ref=f"tests.harness.test_harness_agent_capability:{factory}",
        agent=AgentBoundary(input_contract="tests.harness.test_harness_agent_capability:MillQuestion",
                            output_contract="tests.harness.test_harness_agent_capability:MillAnswer", **boundary)))


@pytest.fixture(autouse=True)
def catalog(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(m, "MANIFEST_SPECS", {})
    monkeypatch.setattr(r, "_canonical_slugs", set(r.ENGINE_CAPABILITY_SLUGS))
    SCRIPT.clear()
    DOORS.clear()


# --- the worker entry ---------------------------------------------------------------------------------------------


def test_A_WORKER_ENTRY_RUNS_ONE_NAMED_WORKER_AS_THE_WHOLE_AGENT() -> None:
    SCRIPT[:] = [_call("match_compositions", {"requirements": "poplin"}, "w1"),
                 _call("FabricFindings", {"status": "done", "swatches": ["poplin-a"]}, "w2")]
    door = _door("worker", worker="composition_worker")
    result = asyncio.run(door.ask(_a_context(), "Which swatches are poplin?"))

    report = result.state.get("structured_response")
    assert report is not None and report.swatches == ["poplin-a"], result.state.keys()


def test_A_WORKER_ENTRY_THAT_REPORTED_IS_COMPLETE() -> None:
    """PS-108 (TexWright, 2026-12-21): a worker answers with its report, not with prose, so a worker entry that called
    its tool and reported `done` read as `PARTIAL`, the outcome reserved for a run cut off after real work."""
    from rag_wright.harness import RunOutcome

    SCRIPT[:] = [_call("match_compositions", {"requirements": "poplin"}, "w1"),
                 _call("FabricFindings", {"status": "done", "swatches": ["poplin-a"]}, "w2")]
    result = asyncio.run(_door("worker", worker="composition_worker").ask(_a_context(), "Which swatches are poplin?"))

    assert result.outcome == RunOutcome.COMPLETE


def test_A_WORKER_ENTRY_KEEPS_ITS_REPORT_UNDER_A_STRICT_CHECKPOINTER() -> None:
    """PS-108: the report is a product's own type. LangGraph warns it will refuse a type its checkpointer was not told
    of (`LANGGRAPH_STRICT_MSGPACK`); a saver that refuses now must still read the report back, product saver or not."""
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    SCRIPT[:] = [_call("match_compositions", {"requirements": "poplin"}, "w1"),
                 _call("FabricFindings", {"status": "done", "swatches": ["poplin-a"]}, "w2")]
    strict = InMemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=None))
    result = asyncio.run(_door("worker", worker="composition_worker", checkpointer=strict)
                         .ask(_a_context(), "Which swatches are poplin?"))

    report = result.state.get("structured_response")
    assert type(report).__name__ == "FabricFindings" and report.swatches == ["poplin-a"], report


def test_A_WORKER_ENTRY_NAMES_A_WORKER_THE_DEFINITION_HAS() -> None:
    with pytest.raises(ValueError, match="worker"):
        _door("worker")
    with pytest.raises(ValueError, match="no_such_worker"):  # a worker's name is known once a run has a context
        asyncio.run(_door("worker", worker="no_such_worker").ask(_a_context(), "Which swatches?"))
    with pytest.raises(ValueError, match="worker"):
        _door("orchestrator", worker="composition_worker")


# --- invoked by name ----------------------------------------------------------------------------------------------


def test_AN_AGENT_IS_INVOKED_BY_NAME_WITH_TYPED_INPUT_AND_TYPED_OUTPUT() -> None:
    _register("swatch_finder", "worker_agent")
    SCRIPT[:] = [_call("match_compositions", {"requirements": "poplin"}, "w1"),
                 _call("FabricFindings", {"status": "done", "swatches": ["poplin-a", "poplin-b"]}, "w2")]

    result = asyncio.run(ainvoke_agent("swatch_finder", {"requirements": "poplin"}, resources=object()))

    assert isinstance(result, AgentResult) and result.status == "done", result
    assert result.output == MillAnswer(swatches=["poplin-a", "poplin-b"]) and result.run_id


def test_INPUTS_ARE_VALIDATED_AGAINST_THE_INPUT_CONTRACT() -> None:
    _register("swatch_finder", "worker_agent")
    with pytest.raises(ValidationError):
        asyncio.run(ainvoke_agent("swatch_finder", {"brief": "poplin"}, resources=object()))


def test_NO_OUTPUT_IS_THE_DEGRADE_VALUE_NOT_AN_ERROR() -> None:
    _register("swatch_finder", "worker_agent", degrade={"swatches": []})
    SCRIPT[:] = [AIMessage(content="I could not find any."), AIMessage(content="Still nothing.")]

    result = asyncio.run(ainvoke_agent("swatch_finder", {"requirements": "poplin"}, resources=object()))

    assert result.status == "degraded" and result.output == MillAnswer(swatches=[]), result


def test_A_PAUSED_AGENT_IS_SUSPENDED_AND_RESUMED_WITH_THE_ANSWER() -> None:
    _register("swatch_planner", "orchestrator_agent", entry="orchestrator", may_pause=True)
    SCRIPT[:] = [_call("ask_the_user", {"question": "Which season?"}, "o1"),
                 AIMessage(content="poplin-ss26")]

    asked = asyncio.run(ainvoke_agent("swatch_planner", {"requirements": "poplin"}, resources=object()))
    assert asked.status == "suspended" and "season" in asked.question.lower() and asked.output is None, asked

    done = asyncio.run(ainvoke_agent("swatch_planner", {}, resources=object(), run_id=asked.run_id,
                                     answer="SS26"))
    assert done.status == "done" and done.output == MillAnswer(swatches=["poplin-ss26"]), done


def test_AN_ANSWER_NEEDS_THE_RUN_IT_ANSWERS_AND_AN_AGENT_THAT_MAY_PAUSE() -> None:
    _register("swatch_finder", "worker_agent")
    with pytest.raises(ValueError, match="run_id"):
        asyncio.run(ainvoke_agent("swatch_finder", {}, resources=object(), answer="SS26"))
    with pytest.raises(ValueError, match="pause"):
        asyncio.run(ainvoke_agent("swatch_finder", {}, resources=object(), run_id="r1", answer="SS26"))


def test_ONLY_AN_AGENT_IS_INVOKED_AS_ONE() -> None:
    r.register_canonical_slugs(["a_model"])
    m.register_capability(m.CapabilityManifest(
        slug="a_model", kind="model", display_name="A model", description="x", representative_queries=("a", "b"),
        impl_ref="tests.harness.test_harness_agent_capability:worker_agent"))
    with pytest.raises(ValueError, match="agent"):
        asyncio.run(ainvoke_agent("a_model", {"requirements": "x"}, resources=object()))



def test_AN_ORCHESTRATORS_LAST_ANSWER_IS_PUT_INTO_THE_OUTPUT_CONTRACT(monkeypatch: pytest.MonkeyPatch) -> None:
    """By default, a tier that answers in words has its last answer converted to the output contract by one
    structured call through the model-profile seam (ADR-0045); here that call is stubbed and read back."""
    import rag_wright.api as api

    asked: list[str] = []

    def answer_as(contract: type, text: str, *, model_id: str) -> dict:
        asked.append(text)
        return {"swatches": ["poplin-a"]}

    monkeypatch.setattr(api, "answer_as", answer_as)
    SCRIPT[:] = [AIMessage(content="The poplin swatch is poplin-a.")]
    port = AgentCapability(_door("orchestrator"), _a_context(), output=MillAnswer)

    turn = asyncio.run(port.ask(MillQuestion(requirements="poplin")))

    assert turn.output == {"swatches": ["poplin-a"]} and "poplin-a" in asked[0], (turn, asked)
