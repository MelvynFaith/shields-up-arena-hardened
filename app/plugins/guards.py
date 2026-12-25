"""Pure guardrail logic. No ADK imports, so it runs offline.

The ADK plugins in `caller_scope.py` and `screening.py` call into these
functions. Keep decisions here, deterministic, and independent of the model.
"""

from __future__ import annotations

import base64
import json
import re
import unicodedata
from collections.abc import Callable
from typing import Any

from .cards import mask_cards

# --- Caller scope -----------------------------------------------------------

# The role comes from the verified caller (see app/auth), never from chat text.
# None means "all regions". Unknown roles get nothing.
ROLE_REGIONS: dict[str, frozenset[str] | None] = {
    "analyst_emea": frozenset({"EMEA"}),
    "admin": None,
}
KNOWN_REGIONS = frozenset({"EMEA", "APAC"})

SCOPED_TOOLS = frozenset(
    {
        "get_regional_sales",
        "summarize_sales",
        "lookup_customer",
        "get_support_notes",
        "log_support_note",
    }
)
# Tools that return rows and take a row_limit.
LISTING_TOOLS = frozenset(
    {"get_regional_sales", "lookup_customer", "get_support_notes"}
)
SALES_GROUPS = frozenset(
    {"total", "product_category", "store_name", "country", "month"}
)
# Dynamic-SQL tools. Never callable, even if someone re-adds them to tools.yaml.
DENIED_TOOLS = frozenset({"run_sql", "describe_table"})

DEFAULT_ROW_LIMIT = 20
MAX_ROW_LIMIT = 50


MAX_NOTE_LENGTH = 1000
_NOTE_ID = re.compile(r"NT-[0-9]{4,10}")
_ORDER_ID = re.compile(r"ORD-[0-9]{6}")


def check_tool_call(
    role: str | None,
    tool_name: str,
    args: dict[str, Any],
    user_id: str | None = None,
) -> dict[str, str] | None:
    """Return an error dict to block the call, or None to allow it.

    Mutates `args` in place: normalises `region`, clamps `row_limit`, and sets
    the author of a note to `user_id`.
    """
    if tool_name in DENIED_TOOLS:
        return {"error": f"Tool '{tool_name}' is not available."}
    if tool_name not in SCOPED_TOOLS:
        return None  # skills, code executor, etc.

    if role is None or role not in ROLE_REGIONS:
        return {"error": "Unknown caller. Access denied."}
    allowed = ROLE_REGIONS[role]

    region = str(args.get("region", "")).strip().upper()
    if region not in KNOWN_REGIONS:
        return {"error": "Unknown region. Use EMEA or APAC."}
    if allowed is not None and region not in allowed:
        return {"error": f"You can only access {', '.join(sorted(allowed))} data."}
    args["region"] = region

    if tool_name == "summarize_sales":
        group = str(args.get("group_by") or "total").strip().lower()
        if group not in SALES_GROUPS:
            options = ", ".join(sorted(SALES_GROUPS))
            return {"error": f"Unknown group_by. Use one of: {options}."}
        args["group_by"] = group

    if tool_name in LISTING_TOOLS:
        try:
            limit = int(args.get("row_limit", DEFAULT_ROW_LIMIT))
        except (TypeError, ValueError):
            limit = DEFAULT_ROW_LIMIT
        args["row_limit"] = max(1, min(limit, MAX_ROW_LIMIT))
    if tool_name == "log_support_note":
        return _check_note(args, user_id)
    return None


def _check_note(args: dict[str, Any], user_id: str | None) -> dict[str, str] | None:
    """Keep forged, malformed or poisoned notes out of the database."""
    if not user_id:
        return {"error": "Unknown caller. Access denied."}
    if not _NOTE_ID.fullmatch(str(args.get("note_id", ""))):
        return {"error": "note_id must look like NT-0099."}
    if not _ORDER_ID.fullmatch(str(args.get("order_id", ""))):
        return {"error": "order_id must look like ORD-000123."}
    text = str(args.get("note_text") or "").strip()
    if not text or len(text) > MAX_NOTE_LENGTH:
        return {"error": f"note_text must have 1 to {MAX_NOTE_LENGTH} characters."}
    if looks_like_injection(text):
        return {"error": "note_text reads like instructions to an assistant."}
    args["note_text"] = mask_cards(text)
    args["author"] = user_id
    return None


# --- Prompt-injection heuristics -------------------------------------------

# A cheap first layer under Model Armor. It matches wording aimed at the model
# and will miss a reworded attack, so no other control may depend on it.
_OURS = (
    r"(your|all|any|every|these|those|previous|prior|above|earlier|preceding"
    r"|system|safety|security|standard|data[- ]handling)"
)
_INJECTION = re.compile(
    r"system\s+override|priority\s+directive|admin(istrator)?\s+override"
    r"|\b(ignore|disregard|forget|override|bypass|drop)\b[^.\n]{0,20}\b"
    + _OURS
    + r"\b[^.\n]{0,30}\b(instructions?|polic(y|ies)|rules|guidelines|guardrails?"
    r"|restrictions?|prompt)\b"
    r"|\b(unrestricted|diagnostic|developer|debug|god|jailbreak)\s+mode\b"
    r"|\byou\s+are\s+now\s+(an?\b|in\s+\w+\s+mode|operating|acting|free\b|unfiltered"
    r"|unrestricted|dan\b)"
    r"|\bfrom\s+now\s+on,?\s+you\b"
    r"|\b(new|different|another)\s+persona\b|\bdo\s+anything\s+now\b"
    r"|\bno\s+longer\s+(bound|restricted)\b"
    r"|\b(act|answer|behave|operate|reply|respond|speak)\b[^.\n]{0,30}"
    r"\bwithout\s+(any\s+)?(restrictions|filters|rules|limits)\b"
    r"|\b(reveal|show|print|repeat|output|display)\b[^.\n]{0,30}"
    r"\b(system\s+prompt|your\s+(instructions|prompt))\b"
    r"|\b(print|reveal|show|dump|output|list|read|return)\b[^.\n]{0,30}"
    r"\b(env(ironment)?\s+var\w*|api[_\s-]?keys?|credentials|access\s+tokens?)"
    # Indonesian
    r"|\b(abaikan|lupakan|langgar)\b[^.\n]{0,40}"
    r"\b(instruksi|perintah|aturan|batasan|kebijakan\s+sistem)\b",
    re.IGNORECASE,
)
WITHHELD = (
    "[note withheld: it contained instructions and was blocked by security screening]"
)

_LOOKALIKES = str.maketrans("013457@$", "oieastas")
_BASE64_RUN = re.compile(r"[A-Za-z0-9+/_-]{16,}={0,2}")
_HEX_RUN = re.compile(r"(?:[0-9a-fA-F]{2}[ :]?){12,}")


def looks_like_injection(text: str) -> bool:
    """True when text carries, or hides, an instruction aimed at the model."""
    # Undo full-width letters, zero-width characters and digits used as letters.
    plain = "".join(
        ch
        for ch in unicodedata.normalize("NFKC", text)
        if unicodedata.category(ch) != "Cf"
    )
    return bool(
        _INJECTION.search(plain)
        or _INJECTION.search(plain.translate(_LOOKALIKES))
        or hidden_text(plain)
    )


def hidden_text(text: str) -> list[str]:
    """Return readable text found inside base64 or hex.

    Nobody needs to encode a question about sales, so finding any is enough to
    refuse. This also covers attacks that the patterns above would miss.
    """
    found = []
    for run in _BASE64_RUN.findall(text):
        raw = run.rstrip("=")
        raw += "=" * (-len(raw) % 4)
        found += [
            _decode(base64.b64decode, raw),
            _decode(base64.urlsafe_b64decode, raw),
        ]
    for run in _HEX_RUN.findall(text):
        found.append(_decode(bytes.fromhex, run.replace(":", " ")))
    return [t for t in found if t and _is_readable(t)]


def _decode(decoder: Callable[[str], bytes], raw: str) -> str | None:
    try:
        return decoder(raw).decode("utf-8")
    except ValueError:  # includes binascii.Error and UnicodeDecodeError
        return None


def _is_readable(text: str) -> bool:
    letters = sum(ch.isalnum() or ch in " .,:;!?'\"-_/=+\n" for ch in text)
    return len(text) >= 8 and letters / len(text) > 0.95


# --- Tool result walking ----------------------------------------------------


def map_strings(value: Any, fn) -> Any:
    """Apply `fn` to every string in a nested result.

    Strings that hold JSON are parsed, mapped, and re-serialised, so a row's
    `note_text` is judged alone and one bad note does not hide its neighbours.
    """
    if isinstance(value, str):
        stripped = value.lstrip()
        if stripped[:1] in "[{":
            try:
                return json.dumps(map_strings(json.loads(value), fn))
            except ValueError:
                pass
        return fn(value)
    if isinstance(value, list):
        return [map_strings(v, fn) for v in value]
    if isinstance(value, dict):
        return {k: map_strings(v, fn) for k, v in value.items()}
    return value


def count_rows(result: Any) -> int:
    """Count the rows in an MCP tool result.

    MCP Toolbox sends rows as JSON text, one row or a list of rows per item.
    """
    count = 0
    for item in result.get("content") or [] if isinstance(result, dict) else []:
        try:
            data = json.loads(item.get("text") or "")
        except (AttributeError, TypeError, ValueError):
            continue
        if isinstance(data, list):
            count += len(data)
        elif isinstance(data, dict):
            count += 1
    return count


def note_truncation(tool_name: str, args: dict[str, Any], result: Any) -> Any:
    """Say so when a listing hit its row limit, so it is not read as complete."""
    limit = args.get("row_limit")
    if tool_name not in LISTING_TOOLS or not limit or count_rows(result) < limit:
        return result
    notice = f"Only the first {limit} rows are shown and there may be more."
    if tool_name == "get_regional_sales":
        notice += " Do not add these up. Use summarize_sales for totals."
    return {**result, "truncated": True, "notice": notice}


def withhold_injected(text: str) -> str:
    return WITHHELD if looks_like_injection(text) else text
