# 0002: Bind user_id to a verified token

Status: accepted, 2026-12-25

## Context

ADK takes `user_id` from the request, and the access rules depend on it. Anyone allowed to call the server could send `user_id=admin`.

## Decision

Middleware in front of ADK verifies an OIDC token and requires `user_id` to match it on every route. It serves only the routes the agent needs, and callers cannot write session state or events. The server does not start without an explicit choice of mode.

## Alternatives

- **Rely on IAM alone.** IAM decides who may call the server, not which user they act for.
- **Put the identity in a context variable and ignore `user_id`.** Sessions would still be stored under a `user_id` that the caller chose.

## Consequences

- Clients must send a token, so this is a breaking change.
- A backend that serves many users can use `trusted_caller`, and is then responsible for their identity.
- It is not confirmed that Agent Runtime forwards the token header to the container. Check this on the first deployment.
