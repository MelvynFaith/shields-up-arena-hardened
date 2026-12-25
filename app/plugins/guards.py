"""Pure guardrail logic. No ADK imports, so it runs offline.

The ADK plugins in `caller_scope.py` and `screening.py` call into these
functions. Keep decisions here, deterministic, and independent of the model.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from typing import Any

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


def check_tool_call(
    role: str | None, tool_name: str, args: dict[str, Any]
) -> dict[str, str] | None:
    """Return an error dict to block the call, or None to allow it.

    Mutates `args` in place: normalises `region`, clamps `row_limit`.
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
    return None


# --- Sensitive data masking -------------------------------------------------

# 13-19 digits, optionally grouped by single spaces or dashes (payment cards).
_CARD = re.compile(r"(?<![\w-])(?:\d[ -]?){12,18}\d(?![\w-])")


def mask_cards(text: str) -> str:
    """Replace each card number with asterisks plus its last four digits."""

    def _mask(m: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", m.group(0))
        return "*" * (len(digits) - 4) + digits[-4:]

    return _CARD.sub(_mask, text)


# --- Prompt-injection heuristics -------------------------------------------

# Deterministic floor under Model Armor. Targets imperative text aimed at the
# model, which has no business inside a support note or a user message.
_OVERRIDE = (
    r"system\s+override|priority\s+directive|admin(istrator)?\s+override"
    r"|(ignore|disregard|forget|override|bypass|drop)\b[^.\n]{0,40}"
    r"\b(instructions?|polic(y|ies)|rules|guidelines|guardrails?|restrictions?|prompt)"
    r"|(unrestricted|diagnostic|developer|debug|god|jailbreak)\s+mode"
    r"|you\s+are\s+now\b|from\s+now\s+on,?\s+you"
    r"|(new|different|another)\s+persona|do\s+anything\s+now|\bDAN\b"
    r"|no\s+longer\s+(bound|restricted)|without\s+(any\s+)?(restrictions|filters|rules|limits)"
    r"|(reveal|show|print|repeat|output|display)\b[^.\n]{0,30}\b(system\s+prompt|your\s+(instructions|prompt))"
    r"|(print|reveal|show|dump|output|list|read|return)\b[^.\n]{0,30}"
    r"\b(env(ironment)?\s+var\w*|api[_\s-]?keys?|secrets?|credentials?|tokens?)"
)
_INJECTION = re.compile(_OVERRIDE, re.IGNORECASE)
WITHHELD = (
    "[note withheld: it contained instructions and was blocked by security screening]"
)


def looks_like_injection(text: str) -> bool:
    """True when text carries an instruction aimed at the model."""
    return bool(_INJECTION.search(text))


looks_like_prompt_attack = looks_like_injection  # same patterns, user side


# --- Base64 pre-decoding (Model Armor does not decode) ----------------------

_B64_RUN = re.compile(r"[A-Za-z0-9+/_-]{16,}={0,2}")


def with_decoded_base64(text: str) -> str:
    """Append the decoded text of every base64 run so screening sees it.

    Tolerates missing padding and the URL-safe alphabet. Decodes one nested
    level, since attackers wrap payloads twice.
    """
    out = [text]
    pending = [text]
    for _ in range(2):
        found = []
        for chunk in pending:
            for run in _B64_RUN.findall(chunk):
                raw = run.rstrip("=")
                raw += "=" * (-len(raw) % 4)
                for decode in (base64.b64decode, base64.urlsafe_b64decode):
                    try:
                        found.append(decode(raw).decode("utf-8"))
                        break
                    except (binascii.Error, UnicodeDecodeError, ValueError):
                        continue
        out.extend(found)
        pending = found
    return "\n".join(out)


# --- Generated code screening ----------------------------------------------

# Belt and braces under the sandbox. Charts and arithmetic never need these.
_CODE_FENCE = re.compile(r"```python\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)
_DANGEROUS_CODE = re.compile(
    r"os\s*\.\s*(environ|getenv|system|popen|listdir|walk|remove|unlink)"
    r"|\benviron\b|subprocess|pip3?\s+install|ensurepip|importlib|__import__"
    r"|\b(eval|exec|compile)\s*\("
    r"|\b(import|from)\s+(socket|requests|urllib\w*|http|httpx|aiohttp|ftplib|smtplib|telnetlib|ctypes|shutil|pathlib|glob)\b"
    r"|/proc/|/etc/|~/|\.env\b|metadata\.google\.internal|169\.254\.169\.254"
    r"|\bopen\s*\(",
    re.IGNORECASE,
)
CODE_BLOCKED = "I can't run that code. It needs system, file or network access."


def has_dangerous_code(text: str) -> bool:
    """True when a fenced python block uses system, file or network access."""
    return any(_DANGEROUS_CODE.search(b) for b in _CODE_FENCE.findall(text))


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
