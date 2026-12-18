"""CV-6 (ADR-0166): every capability kind a product registers has an MCP form. A `function` is served as a tool,
invoked through its `impl_ref` like a subgraph; an `agent_skill` with a `skill_ref` is served as a prompt and a
resource carrying its SKILL.md."""
from __future__ import annotations

import pytest
from fastmcp import Client
from pydantic import BaseModel

from rag_wright.api import ainvoke_function, build_catalog_mcp
from rag_wright.capabilities import manifests as m
from tests.harness.test_harness_agent_capability import catalog  # noqa: F401 (isolates the catalogue)

pytestmark = pytest.mark.usefixtures("catalog")


class Shade(BaseModel):
    colour: str


def _shade_card(resources, inputs: dict) -> dict:
    return {"card": f"{inputs['colour']}-card"}


async def _shade_card_async(resources, inputs: dict) -> dict:
    return {"card": f"{inputs['colour']}-async"}


def _function(slug: str, ref: str, **kw) -> None:
    m.register_capability(m.CapabilityManifest(
        slug=slug, kind="function", display_name=slug, description="Makes a shade card for a colour.",
        representative_queries=("make a shade card", "a card for a colour"), impl_ref=ref, **kw))


def _skill(slug: str, **kw) -> None:
    m.register_capability(m.CapabilityManifest(
        slug=slug, kind="agent_skill", display_name="Shade matching", description="How to match a shade by eye.",
        representative_queries=("match a shade", "compare two dye lots"), **kw))


async def test_a_function_is_invoked_by_name_sync_or_async():
    _function("shade_card", "tests.api.test_mcp_every_kind:_shade_card")
    _function("shade_card_async", "tests.api.test_mcp_every_kind:_shade_card_async")

    assert await ainvoke_function("shade_card", {"colour": "navy"}, resources=None) == {"card": "navy-card"}
    assert await ainvoke_function("shade_card_async", {"colour": "navy"}, resources=None) == {"card": "navy-async"}


async def test_a_function_is_served_as_a_typed_tool():
    _function("shade_card", "tests.api.test_mcp_every_kind:_shade_card",
              input_contract="tests.api.test_mcp_every_kind:Shade")
    async with Client(build_catalog_mcp(["shade_card"])) as client:
        [tool] = await client.list_tools()
        result = await client.call_tool("shade_card", {"inputs": {"colour": "navy"}})

    contract = tool.inputSchema.get("$defs", {}).get("Shade") or tool.inputSchema["properties"]["inputs"]
    assert contract["required"] == ["colour"]
    assert result.structured_content == {"result": {"card": "navy-card"}}


async def test_a_skill_is_served_as_a_prompt_and_a_resource():
    _skill("rlm_like", skill_ref="rag_wright.skills.rlm:SKILL.md")
    text = m.skill_text(m.MANIFEST_SPECS["rlm_like"])
    async with Client(build_catalog_mcp(["rlm_like"])) as client:
        [prompt] = (await client.list_prompts())
        got = await client.get_prompt("rlm_like")
        [resource] = await client.list_resources()
        read = await client.read_resource(str(resource.uri))

    assert prompt.name == "rlm_like" and prompt.description == "How to match a shade by eye."
    assert got.messages[0].content.text == text and text.startswith("---")
    assert str(resource.uri) == "skill://rlm_like/SKILL.md" and read[0].text == text


def test_a_skill_with_no_skill_ref_cannot_be_served():
    _skill("unwritten")
    with pytest.raises(ValueError, match="skill_ref"):
        build_catalog_mcp(["unwritten"])


def test_a_skill_ref_is_only_for_a_skill():
    with pytest.raises(ValueError, match="skill_ref"):
        _function("shade_card", "tests.api.test_mcp_every_kind:_shade_card", skill_ref="rag_wright.skills.rlm:SKILL.md")


def test_the_engines_written_skills_point_at_their_skill_files():
    written = {spec.slug: spec for spec in m.engine_capabilities() if spec.skill_ref}
    assert set(written) == {"rlm_method", "generation", "vision_to_text", "span_relevance_judgment"}
    for spec in written.values():
        assert m.skill_text(spec).startswith("---"), spec.slug
