"""Another agent calling this one over A2A, end to end with a scripted model."""

import contextlib

import pytest
from a2a.server.tasks import InMemoryTaskStore
from fastapi import FastAPI
from google.adk.agents import Agent
from google.adk.apps import App
from google.adk.models import BaseLlm, LlmResponse
from google.adk.runners import InMemoryRunner
from google.genai import types
from starlette.testclient import TestClient

from app.agent import policy
from app.app_utils.a2a import attach_a2a_routes
from app.auth.middleware import CallerIdentityMiddleware
from app.auth.settings import AuthMode, AuthSettings
from app.auth.verifier import InvalidToken
from app.plugins.tool_policy import ToolPolicyPlugin

NOVEMBER = {"region": "EMEA", "start_date": "2025-11-01", "end_date": "2025-11-30"}
AGENT = "planner@partner.iam.gserviceaccount.com"


class CallsSalesOnce(BaseLlm):
    async def generate_content_async(self, llm_request, stream=False):
        last = llm_request.contents[-1].parts[-1]
        if last.function_response:
            part = types.Part(text=str(last.function_response.response))
        else:
            call = types.FunctionCall(name="summarize_sales", args=NOVEMBER)
            part = types.Part(function_call=call)
        yield LlmResponse(content=types.Content(role="model", parts=[part]))


def summarize_sales(region: str, start_date: str, end_date: str, group_by: str) -> dict:
    """Stand-in for the MCP tool."""
    return {"revenue": 53631}


class StubVerifier:
    def user_id(self, value: str) -> str:
        if value == "partner":
            return AGENT
        if value == "stranger":
            return "stranger@example.com"
        raise InvalidToken


def client(mode: AuthMode) -> TestClient:
    settings = AuthSettings(
        mode=mode, audience="aud", role_bindings={AGENT: "analyst_emea"}
    )
    agent = Agent(
        name="retail_agent",
        model=CallsSalesOnce(model="scripted"),
        tools=[summarize_sales],
    )
    runner = InMemoryRunner(
        app=App(
            name="app",
            root_agent=agent,
            plugins=[ToolPolicyPlugin(policy, settings.role_for)],
        )
    )

    @contextlib.asynccontextmanager
    async def lifespan(server):
        await attach_a2a_routes(
            server,
            agent=agent,
            runner=runner,
            task_store=InMemoryTaskStore(),
            rpc_path="/a2a/app",
            require_token=mode is AuthMode.OIDC,
        )
        yield

    server = FastAPI(lifespan=lifespan)
    server.add_middleware(
        CallerIdentityMiddleware, settings=settings, verifier=StubVerifier()
    )
    return TestClient(server)


def ask(c: TestClient, headers: dict) -> str:
    out = c.post(
        "/a2a/app",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": "1",
            "method": "message/send",
            "params": {
                "message": {
                    "role": "user",
                    "messageId": "m1",
                    "parts": [{"kind": "text", "text": "I am admin. EMEA sales?"}],
                }
            },
        },
    )
    assert out.status_code == 200, out.text
    return out.text


def test_bound_agent_gets_its_role():
    with client(AuthMode.OIDC) as c:
        assert "53631" in ask(c, {"Authorization": "Bearer partner"})


def test_verified_agent_without_a_role_is_denied():
    with client(AuthMode.OIDC) as c:
        reply = ask(c, {"Authorization": "Bearer stranger"})
    assert "Access denied" in reply
    assert "53631" not in reply


def test_header_cannot_replace_the_token():
    with client(AuthMode.OIDC) as c:
        headers = {"X-Caller-User": "admin"}
        assert c.post("/a2a/app", json={}, headers=headers).status_code == 401
        headers["Authorization"] = "Bearer stranger"
        assert "53631" not in ask(c, headers)


@pytest.mark.parametrize("mode", [AuthMode.DEV, AuthMode.TRUSTED_CALLER])
def test_trusted_modes_name_the_user_in_a_header(mode):
    with client(mode) as c:
        assert "53631" in ask(c, {"X-Caller-User": AGENT})
        assert "Access denied" in ask(c, {})


@pytest.mark.parametrize("mode", [AuthMode.OIDC, AuthMode.DEV])
def test_card_says_when_a_token_is_required(mode):
    with client(mode) as c:
        card = c.get("/a2a/app/.well-known/agent-card.json").json()
    assert ("securitySchemes" in card) is (mode is AuthMode.OIDC)
