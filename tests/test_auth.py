"""Caller identity: settings, token checks and request binding."""

import json
import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from app.auth.middleware import MAX_BODY_BYTES, CallerIdentityMiddleware
from app.auth.settings import AuthMode, AuthSettings, ConfigError
from app.auth.verifier import InvalidToken, KeysUnavailable, TokenVerifier

ANA = "ana@example.com"
AUDIENCE = "https://agent.example.com"
OIDC = AuthSettings.from_env({"OIDC_AUDIENCE": AUDIENCE})

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


# --- Settings ---


def test_default_mode_is_oidc_and_needs_an_audience():
    settings = AuthSettings.from_env({})
    assert settings.mode is AuthMode.OIDC
    with pytest.raises(ConfigError, match="OIDC_AUDIENCE"):
        settings.validate_for_serving({})


@pytest.mark.parametrize(
    "env",
    [
        {"K_SERVICE": "x"},
        {"GOOGLE_CLOUD_AGENT_ENGINE_ID": "1"},
        {"APP_ENV": "production"},
    ],
)
def test_dev_mode_refuses_to_start_when_deployed(env):
    with pytest.raises(ConfigError, match="local"):
        AuthSettings.from_env({"AUTH_MODE": "dev"}).validate_for_serving(env)


@pytest.mark.parametrize(
    "env", [{"AUTH_MODE": "none"}, {"ROLE_BINDINGS": "[1]"}, {"ROLE_BINDINGS": "x"}]
)
def test_bad_settings_are_rejected(env):
    with pytest.raises(ConfigError):
        AuthSettings.from_env(env)


def test_roles_come_from_bindings():
    env = {"ROLE_BINDINGS": json.dumps({ANA: "analyst_emea"})}
    settings = AuthSettings.from_env(env)
    assert settings.role_for(ANA) == "analyst_emea"
    assert settings.role_for("other@example.com") is None
    assert settings.role_for(None) is None
    # A verified subject called "admin" is not the admin role.
    assert settings.role_for("admin") is None
    assert AuthSettings(mode=AuthMode.DEV).role_for("admin") == "admin"


# --- Token verification ---


def token(key=KEY, algorithm="RS256", **changes) -> str:
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com",
        "aud": AUDIENCE,
        "sub": "123",
        "email": ANA,
        "email_verified": True,
        "iat": now,
        "exp": now + 600,
    }
    claims.update(changes)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm=algorithm)


class Keys:
    def get_signing_key_from_jwt(self, _token):
        return SimpleNamespace(key=KEY.public_key())


def test_valid_token_gives_the_email():
    assert TokenVerifier(OIDC, Keys()).user_id(token()) == ANA


@pytest.mark.parametrize(
    "changes",
    [
        {"aud": "https://other.example.com"},
        {"iss": "https://evil.example.com"},
        {"exp": int(time.time()) - 3600},
        {"exp": None},
        {"email": None},
        {"email_verified": False},
        {"email_verified": "true"},
        {"key": OTHER_KEY},
        {"key": "x" * 32, "algorithm": "HS256"},
        {"key": None, "algorithm": "none"},
    ],
)
def test_bad_token_is_rejected(changes):
    with pytest.raises(InvalidToken):
        TokenVerifier(OIDC, Keys()).user_id(token(**changes))


def test_garbage_token_is_rejected_without_a_key_lookup():
    with pytest.raises(InvalidToken):
        TokenVerifier(OIDC).user_id("not-a-token")


def test_deeply_nested_token_is_rejected():
    # PyJWT before 2.15 raised RecursionError here, before any signature check.
    header = jwt.utils.base64url_encode(b'{"alg":"RS256","kid":"k","typ":"JWT"}')
    payload = jwt.utils.base64url_encode(b"[" * 100_000 + b"]" * 100_000)
    nested = b".".join([header, payload, b"c2ln"]).decode()
    with pytest.raises(InvalidToken):
        TokenVerifier(OIDC).user_id(nested)


# --- Request binding ---


class StubVerifier:
    def user_id(self, value: str) -> str:
        if value == "keys-down":
            raise KeysUnavailable
        if value != "ana":
            raise InvalidToken
        return ANA


async def echo(request):
    raw = await request.body()
    return JSONResponse({"reached": True, "body": raw.decode()})


def client(settings: AuthSettings = OIDC) -> TestClient:
    methods = ["GET", "POST", "PATCH", "DELETE"]
    inner = Starlette(routes=[Route("/{path:path}", echo, methods=methods)])
    return TestClient(CallerIdentityMiddleware(inner, settings, StubVerifier()))


AUTH = {"Authorization": "Bearer ana"}
SESSIONS = f"/apps/app/users/{ANA}/sessions"


@pytest.mark.parametrize("path", ["/health", "/a2a/app/.well-known/agent-card.json"])
def test_discovery_and_health_are_public(path):
    assert client().get(path).status_code == 200


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({}, 401),
        ({"Authorization": "Basic ana"}, 401),
        ({"Authorization": "Bearer nope"}, 401),
        ({"Authorization": "Bearer keys-down"}, 503),
        (AUTH, 200),
        ({"X-Caller-Token": "ana", "Authorization": "Bearer iam-token"}, 200),
    ],
)
def test_token_is_required(headers, status):
    out = client().post("/run", json={"user_id": ANA}, headers=headers)
    assert out.status_code == status


def test_body_reaches_the_agent_unchanged():
    raw = json.dumps({"userId": ANA, "newMessage": {"parts": [{"text": "hé"}]}})
    out = client().post("/run_sse", content=raw.encode(), headers=AUTH)
    assert out.json()["body"] == raw


def test_deeply_nested_body_is_refused():
    raw = b'{"user_id": ' + b"[" * 100_000 + b"]" * 100_000 + b"}"
    assert client().post("/run", content=raw, headers=AUTH).status_code == 400


@pytest.mark.parametrize(
    "body",
    [
        {"user_id": "admin"},
        {"userId": "admin"},
        {"user_id": ANA, "userId": "admin"},
        {"user_id": None},
        {},
        {"user_id": ANA, "state_delta": {"x": 1}},
        {"user_id": ANA, "stateDelta": {"x": 1}},
    ],
)
def test_run_cannot_claim_another_user_or_set_state(body):
    assert client().post("/run", json=body, headers=AUTH).status_code == 403


@pytest.mark.parametrize("body", [b"[1]", b"{", b'"x"'])
def test_malformed_body_is_rejected(body):
    assert client().post("/run", content=body, headers=AUTH).status_code == 400


def test_large_body_is_rejected():
    body = b" " * (MAX_BODY_BYTES + 1)
    assert client().post("/run", content=body, headers=AUTH).status_code == 413


def test_sessions_belong_to_the_caller():
    c = client()
    assert c.get(SESSIONS, headers=AUTH).status_code == 200
    assert c.post(SESSIONS, headers=AUTH).status_code == 200
    assert c.get("/apps/app/users/admin/sessions", headers=AUTH).status_code == 403
    for body in ({"state": {"x": 1}}, {"events": [{}]}):
        assert c.post(SESSIONS, json=body, headers=AUTH).status_code == 403


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"class_method": "async_stream_query", "input": {"user_id": ANA}}, 200),
        ({"class_method": "async_stream_query", "input": {"user_id": "admin"}}, 403),
        ({"class_method": "async_stream_query", "input": {}}, 403),
        ({"class_method": "async_stream_query", "input": [1]}, 400),
        ({"class_method": "streaming_agent_run_with_events", "input": {}}, 403),
        (
            {
                "class_method": "create_session",
                "input": {"user_id": ANA, "state": {"x": 1}},
            },
            403,
        ),
    ],
)
def test_reasoning_engine_is_bound_too(body, status):
    out = client().post("/api/stream_reasoning_engine", json=body, headers=AUTH)
    assert out.status_code == status


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/dev-ui/"),
        ("GET", "/dev/apps/app/builder"),
        ("PATCH", f"{SESSIONS}/s1"),
        ("POST", f"{SESSIONS}/s1/rewind"),
        ("GET", f"{SESSIONS}/s1/artifacts"),
        ("GET", "/docs"),
    ],
)
@pytest.mark.parametrize("mode", [AuthMode.OIDC, AuthMode.TRUSTED_CALLER])
def test_other_routes_are_not_served(method, path, mode):
    settings = AuthSettings(mode=mode, audience=AUDIENCE)
    assert client(settings).request(method, path, headers=AUTH).status_code == 404


def test_trusted_caller_may_set_the_user():
    settings = AuthSettings(mode=AuthMode.TRUSTED_CALLER)
    assert client(settings).post("/run", json={"user_id": "admin"}).status_code == 200


def test_websocket_is_closed():
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect), client().websocket_connect("/run_live"):
        pass


# --- The real server ---


def test_real_server_in_oidc_mode(monkeypatch):
    import importlib

    from app import fast_api_app

    monkeypatch.setenv("AUTH_MODE", "oidc")
    monkeypatch.setenv("OIDC_AUDIENCE", AUDIENCE)
    monkeypatch.setattr(TokenVerifier, "user_id", lambda _self, _token: ANA)
    server = importlib.reload(fast_api_app).app
    try:
        c = TestClient(server)
        assert c.get("/health").status_code == 200
        assert c.get("/dev-ui/").status_code == 404
        assert c.post("/apps/app/users/admin/sessions").status_code == 401
        denied = c.post("/apps/app/users/admin/sessions", headers=AUTH)
        assert denied.status_code == 403
        assert c.post(SESSIONS, json={}, headers=AUTH).status_code == 200
    finally:
        monkeypatch.undo()
        importlib.reload(fast_api_app)
