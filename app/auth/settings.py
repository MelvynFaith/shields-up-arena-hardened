"""Authentication settings, read from the environment at startup."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum


class ConfigError(RuntimeError):
    """The server must not start with this configuration."""


class AuthMode(StrEnum):
    # Every request carries an OIDC token and user_id must match it. The default.
    OIDC = "oidc"
    # A trusted backend, restricted by IAM, sets user_id for its own users.
    TRUSTED_CALLER = "trusted_caller"
    # No checks, development UI on. Refuses to start when deployed.
    DEV = "dev"


def is_deployed(env: Mapping[str, str] | None = None) -> bool:
    """True on Agent Runtime, on Cloud Run, or when APP_ENV=production."""
    env = os.environ if env is None else env
    return bool(
        env.get("GOOGLE_CLOUD_AGENT_ENGINE_ID")
        or env.get("K_SERVICE")
        or env.get("APP_ENV", "").lower() == "production"
    )


@dataclass(frozen=True)
class AuthSettings:
    mode: AuthMode
    audience: str = ""
    issuers: tuple[str, ...] = ()
    jwks_url: str = ""
    user_claim: str = "email"
    # user_id -> role name
    role_bindings: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> AuthSettings:
        env = os.environ if env is None else env
        raw_mode = env.get("AUTH_MODE") or AuthMode.OIDC
        try:
            mode = AuthMode(raw_mode)
        except ValueError:
            options = ", ".join(AuthMode)
            raise ConfigError(
                f"AUTH_MODE must be one of: {options}. Got {raw_mode!r}."
            ) from None

        issuers = env.get("OIDC_ISSUER") or (
            "https://accounts.google.com,accounts.google.com"
        )
        return cls(
            mode=mode,
            audience=env.get("OIDC_AUDIENCE", ""),
            issuers=tuple(i.strip() for i in issuers.split(",") if i.strip()),
            jwks_url=env.get("OIDC_JWKS_URL")
            or "https://www.googleapis.com/oauth2/v3/certs",
            user_claim=env.get("OIDC_USER_CLAIM") or "email",
            role_bindings=_parse_bindings(env.get("ROLE_BINDINGS", "")),
        )

    def validate_for_serving(self, env: Mapping[str, str] | None = None) -> None:
        """Raise ConfigError when serving with these settings would be unsafe."""
        if self.mode is AuthMode.DEV and is_deployed(env):
            raise ConfigError("AUTH_MODE=dev is for local use only.")
        if self.mode is AuthMode.OIDC and not self.audience:
            raise ConfigError(
                "Set OIDC_AUDIENCE to the audience of your ID tokens. For local "
                "development without tokens, set AUTH_MODE=dev."
            )

    def role_for(self, user_id: str | None) -> str | None:
        """Return the caller's role, or None when they have none.

        Outside OIDC the user_id may be a role name itself, which keeps the
        `admin` and `analyst_emea` ids usable. With OIDC only a binding counts,
        so a token whose subject happens to be "admin" gains nothing.
        """
        if not user_id:
            return None
        if role := self.role_bindings.get(user_id):
            return role
        return None if self.mode is AuthMode.OIDC else user_id


def _parse_bindings(raw: str) -> dict[str, str]:
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise ConfigError(
            'ROLE_BINDINGS must be a JSON object, e.g. {"ana@example.com": "admin"}.'
        )
    return data
