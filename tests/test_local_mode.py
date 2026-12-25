"""Local mode: the same tools and controls on made-up data."""

import json

import pytest
from google.adk.models import Gemini

from app import agent as agent_module
from app.auth.settings import ConfigError
from local_dev.toolbox import FakeToolbox, definitions


@pytest.fixture
def local(monkeypatch):
    monkeypatch.setenv("LOCAL_MODE", "true")
    monkeypatch.delenv("LOCAL_MODEL", raising=False)
    return monkeypatch


def test_local_mode_is_off_by_default(monkeypatch):
    monkeypatch.delenv("LOCAL_MODE", raising=False)
    assert not agent_module.is_local()


@pytest.mark.parametrize("name", ["K_SERVICE", "GOOGLE_CLOUD_AGENT_ENGINE_ID"])
def test_local_mode_refuses_to_run_when_deployed(local, name):
    local.setenv(name, "1")
    with pytest.raises(ConfigError, match="LOCAL_MODE"):
        agent_module.build_model()
    with pytest.raises(ConfigError, match="LOCAL_MODE"):
        agent_module.build_database_tools()


def test_local_model_does_not_use_google_cloud(local):
    model = agent_module.build_model()
    assert isinstance(model, Gemini)
    assert model.client_kwargs == {"enterprise": False}


def test_local_tools_match_the_deployed_ones(local):
    tools = agent_module.build_database_tools()
    assert {t.name for t in tools} == set(definitions())
    for tool in tools:
        schema = tool._get_declaration().parameters_json_schema
        assert set(schema["properties"]) == set(
            agent_module.policy.tools[tool.name].args
        )


async def test_local_results_look_like_mcp_results():
    tools = {t.name: t for t in FakeToolbox().as_adk_tools()}
    out = await tools["lookup_customer"].run_async(
        args={"region": "EMEA", "row_limit": 2}, tool_context=None
    )
    assert out["isError"] is False
    assert len(out["content"]) == 2
    assert json.loads(out["content"][0]["text"])["customer_id"].startswith("CUST-")


async def test_local_errors_look_like_mcp_errors():
    tools = {t.name: t for t in FakeToolbox().as_adk_tools()}
    note = {"note_id": "NT-0099", "order_id": "ORD-999999", "region": "EMEA"}
    out = await tools["log_support_note"].run_async(
        args={**note, "author": "a", "note_text": "b"}, tool_context=None
    )
    assert out["isError"] is True
    assert "No such order" in out["content"][0]["text"]
