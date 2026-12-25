"""Bind every request to a verified caller before ADK sees it.

ADK takes `user_id` from the request, and the caller-scope plugin trusts it.
This middleware is what makes that safe: `user_id` must equal the identity in
the token. Only the routes listed here are served.
"""

from __future__ import annotations

import json
import re
from typing import Any

from starlette.authentication import SimpleUser
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .settings import AuthMode, AuthSettings
from .verifier import InvalidToken, KeysUnavailable, TokenVerifier

MAX_BODY_BYTES = 1_000_000

PUBLIC = re.compile(r"/(health|version)|/a2a/[^/]+/\.well-known/agent-card\.json")
RUN = re.compile(r"/run(_sse)?")
SESSIONS = re.compile(r"/apps/[^/]+/users/(?P<user>[^/]+)/sessions(/[^/]+)?")
ENGINE = re.compile(r"/api/(stream_)?reasoning_engine")
A2A = re.compile(r"/a2a/[^/]+")

USER_KEYS = ("user_id", "userId")
# Session state and events are the agent's own record. A caller who can write
# them could forge tool results or approvals.
FORBIDDEN_KEYS = (
    "state",
    "events",
    "state_delta",
    "stateDelta",
    "session_events",
)
ENGINE_METHODS = frozenset(
    {
        "stream_query",
        "async_stream_query",
        "get_session",
        "list_sessions",
        "create_session",
        "delete_session",
        "async_get_session",
        "async_list_sessions",
        "async_create_session",
        "async_delete_session",
    }
)


class Rejected(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


class CallerIdentityMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        settings: AuthSettings,
        verifier: TokenVerifier | None = None,
    ) -> None:
        self.app = app
        self.settings = settings
        self.verifier = verifier
        if settings.mode is AuthMode.OIDC and verifier is None:
            self.verifier = TokenVerifier(settings)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan" or self.settings.mode is AuthMode.DEV:
            if scope["type"] == "http":
                _set_declared_user(scope)
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":  # /run_live is not supported
            await send({"type": "websocket.close", "code": 1008})
            return
        try:
            receive = await self._authorize(scope, receive)
        except Rejected as e:
            headers = {"WWW-Authenticate": "Bearer"} if e.status == 401 else None
            response = JSONResponse({"detail": e.detail}, e.status, headers=headers)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)

    async def _authorize(self, scope: Scope, receive: Receive) -> Receive:
        path, method = scope["path"], scope["method"]
        if method in ("GET", "HEAD") and PUBLIC.fullmatch(path):
            return receive

        session = SESSIONS.fullmatch(path)
        is_run = method == "POST" and RUN.fullmatch(path)
        is_engine = method == "POST" and ENGINE.fullmatch(path)
        is_a2a = method == "POST" and A2A.fullmatch(path)
        is_session = session and method in ("GET", "POST", "DELETE")
        if not (is_run or is_engine or is_a2a or is_session):
            raise Rejected(404, "Not found")

        if self.settings.mode is AuthMode.TRUSTED_CALLER:
            _set_declared_user(scope)
            return receive

        user_id = await self._verified_user(Headers(scope=scope))
        # A2A messages carry no user_id. The A2A server reads this user instead
        # and ADK runs the request as them.
        scope["user"] = SimpleUser(user_id)
        if is_a2a:
            return receive
        if session and session["user"] != user_id:
            raise Rejected(403, "user_id does not match the caller")
        if method != "POST":
            return receive

        raw = await _read_body(receive)
        body = _parse_object(raw)
        if is_engine:
            if body.get("class_method") not in ENGINE_METHODS:
                raise Rejected(403, "This method is not available")
            body = body.get("input") or {}
            if not isinstance(body, dict):
                raise Rejected(400, "input must be a JSON object")
        if is_run or is_engine:
            _check_user(body, user_id)
        if any(body.get(key) for key in FORBIDDEN_KEYS):
            raise Rejected(403, "Session state and events cannot be set by callers")
        return _replay(raw, receive)

    async def _verified_user(self, headers: Headers) -> str:
        # Cloud Run and Agent Runtime use Authorization for their own IAM check,
        # so the caller's token may arrive in X-Caller-Token instead.
        token = headers.get("x-caller-token")
        if not token:
            scheme, _, token = headers.get("authorization", "").partition(" ")
            if scheme.lower() != "bearer":
                token = ""
        token = token.strip()
        if not token:
            raise Rejected(401, "Missing bearer token")
        assert self.verifier is not None
        try:
            return await run_in_threadpool(self.verifier.user_id, token)
        except InvalidToken:
            raise Rejected(401, "Invalid token") from None
        except KeysUnavailable:
            raise Rejected(503, "Cannot verify tokens right now") from None


def _set_declared_user(scope: Scope) -> None:
    """Use X-Caller-User as the A2A user, in the modes that trust the caller."""
    if user_id := Headers(scope=scope).get("x-caller-user"):
        scope["user"] = SimpleUser(user_id)


def _check_user(body: dict[str, Any], user_id: str) -> None:
    # Check both spellings: ADK accepts either, so one must not hide the other.
    claimed = [body[key] for key in USER_KEYS if key in body]
    if not claimed or any(value != user_id for value in claimed):
        raise Rejected(403, "user_id does not match the caller")


def _parse_object(raw: bytes) -> dict[str, Any]:
    if not raw.strip():
        return {}
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):  # RecursionError: nested too deeply
        raise Rejected(400, "Body must be JSON") from None
    if body is None:
        return {}
    if not isinstance(body, dict):
        raise Rejected(400, "Body must be a JSON object")
    return body


async def _read_body(receive: Receive) -> bytes:
    chunks: list[bytes] = []
    size = 0
    while True:
        message = await receive()
        if message["type"] != "http.request":
            raise Rejected(400, "Client disconnected")
        chunk = message.get("body", b"")
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise Rejected(413, "Body is too large")
        chunks.append(chunk)
        if not message.get("more_body"):
            return b"".join(chunks)


def _replay(raw: bytes, receive: Receive) -> Receive:
    sent = False

    async def replay() -> Message:
        nonlocal sent
        if sent:
            return await receive()
        sent = True
        return {"type": "http.request", "body": raw, "more_body": False}

    return replay
