"""One JSON line per security decision, without personal data.

Records who (as a pseudonym), which tool, which rule and the outcome. Never the
message, the arguments, the results or the user id.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import sys
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger("agent.audit")


def send_to_stdout() -> None:
    """Write each event as a bare JSON line, which Cloud Logging parses."""
    if logger.handlers:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


class AuditLog:
    def __init__(self, key: str | None = None) -> None:
        # Without a key, pseudonyms change at every restart. A plain hash would
        # not do: anyone could hash a list of email addresses and compare.
        key = key or os.environ.get("AUDIT_KEY") or secrets.token_hex(32)
        self._key = key.encode()

    def record(
        self,
        context: Any,
        event: str,
        outcome: str,
        rule: str,
        *,
        role: str | None = None,
        tool: str | None = None,
    ) -> None:
        """`context` is the ADK context of the callback."""
        session = getattr(context, "session", None)
        entry = {
            "time": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "severity": "INFO" if outcome in ("allowed", "approved") else "WARNING",
            "event": event,
            "outcome": outcome,
            "rule": rule,
            "tool": tool,
            "role": role,
            "caller": self._pseudonym(getattr(context, "user_id", None)),
            "session_id": getattr(session, "id", None),
            "invocation_id": getattr(context, "invocation_id", None),
        }
        logger.info(json.dumps({k: v for k, v in entry.items() if v is not None}))

    def _pseudonym(self, user_id: str | None) -> str | None:
        if not user_id:
            return None
        return hmac.new(self._key, user_id.encode(), hashlib.sha256).hexdigest()[:16]
