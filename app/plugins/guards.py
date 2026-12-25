"""Pure guardrail logic. No ADK imports, so it runs offline.

The screening plugin and the policy call into these functions. Keep decisions
here deterministic and independent of the model.
"""

from __future__ import annotations

import base64
import json
import re
import unicodedata
from collections.abc import Callable
from typing import Any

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
            except (ValueError, RecursionError):
                pass  # not JSON, or nested too deeply: judge it as plain text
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
        except (AttributeError, TypeError, ValueError, RecursionError):
            continue
        if isinstance(data, list):
            count += len(data)
        elif isinstance(data, dict):
            count += 1
    return count


def note_truncation(tool_name: str, args: dict[str, Any], result: Any) -> Any:
    """Say so when a listing hit its row limit, so it is not read as complete."""
    limit = args.get("row_limit")
    if not limit or count_rows(result) < limit:
        return result
    notice = f"Only the first {limit} rows are shown and there may be more."
    if tool_name == "get_regional_sales":
        notice += " Do not add these up. Use summarize_sales for totals."
    return {**result, "truncated": True, "notice": notice}


def withhold_injected(text: str) -> str:
    return WITHHELD if looks_like_injection(text) else text
