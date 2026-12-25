"""Verify OIDC ID tokens."""

from __future__ import annotations

import jwt

from .settings import AuthSettings

ALGORITHMS = ["RS256", "ES256"]


class InvalidToken(Exception):
    """The token does not prove who the caller is."""


class KeysUnavailable(Exception):
    """The issuer's signing keys could not be fetched."""


class TokenVerifier:
    def __init__(self, settings: AuthSettings, jwks_client=None) -> None:
        self._settings = settings
        # Caches keys, so most requests need no network call.
        self._jwks = jwks_client or jwt.PyJWKClient(settings.jwks_url, timeout=5)

    def user_id(self, token: str) -> str:
        """Return the verified user id. Blocks while fetching keys."""
        try:
            key = self._jwks.get_signing_key_from_jwt(token)
        except jwt.PyJWKClientConnectionError as e:
            raise KeysUnavailable from e
        except jwt.PyJWTError as e:
            raise InvalidToken from e

        try:
            claims = jwt.decode(
                token,
                key.key,
                algorithms=ALGORITHMS,
                audience=self._settings.audience,
                issuer=list(self._settings.issuers),
                leeway=30,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
        except jwt.PyJWTError as e:
            raise InvalidToken from e

        claim = self._settings.user_claim
        if claim == "email" and claims.get("email_verified") is not True:
            raise InvalidToken("email is not verified")
        user_id = claims.get(claim)
        if not isinstance(user_id, str) or not user_id:
            raise InvalidToken(f"missing claim {claim}")
        return user_id
