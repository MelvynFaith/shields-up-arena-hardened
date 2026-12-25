"""Find and mask payment card numbers. No ADK imports, so it runs offline.

The database query already returns only the last four digits. This is a second
layer for numbers that arrive some other way, such as inside a support note.
"""

from __future__ import annotations

import re

# Digits with up to two spaces, dots or dashes between them.
_DIGIT_RUN = re.compile(r"\d(?:[ .\-]{0,2}\d){12,}")
_TRAILING_RUN = re.compile(r"\d(?:[ .\-]{0,2}\d)*[ .\-]{0,2}$")

# Card networks by prefix and length.
_NETWORK = re.compile(
    r"4(?:\d{12}|\d{15}|\d{18})"  # Visa
    r"|(?:5[1-5]\d{2}|222[1-9]|22[3-9]\d|2[3-6]\d{2}|27[01]\d|2720)\d{12}"  # Mastercard
    r"|3[47]\d{13}"  # Amex
    r"|(?:6011|65\d{2}|64[4-9]\d)\d{12}"  # Discover
    r"|35(?:2[89]|[3-8]\d)\d{12}"  # JCB
    r"|3(?:0[0-5]|[689]\d)\d{11}"  # Diners Club
    r"|62\d{14,17}"  # UnionPay
)
CARD_LENGTHS = range(19, 12, -1)

# The first six digits identify the bank, not the account, and may be shown.
SAFE_PREFIX_DIGITS = 6


def _passes_luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def mask_cards(text: str) -> str:
    """Replace every card digit except the last four with an asterisk.

    The result has the same length as the input.
    """
    out = list(text)
    for run in _DIGIT_RUN.finditer(text):
        at = [i for i in range(run.start(), run.end()) if text[i].isdecimal()]
        digits = "".join(str(int(text[i])) for i in at)
        first = 0
        while first <= len(digits) - CARD_LENGTHS[-1]:
            size = _card_length(text, at, digits, first)
            for i in at[first : first + size - 4] if size else ():
                out[i] = "*"
            first += size or 1
    return "".join(out)


def _card_length(text: str, at: list[int], digits: str, first: int) -> int:
    """Length of the card that starts at digit `first`, or 0."""
    # A card starts and ends where a group of digits does. This keeps a long
    # reference number from matching somewhere in its middle.
    if first and at[first] == at[first - 1] + 1:
        return 0
    for size in CARD_LENGTHS:
        last = first + size - 1
        if last >= len(digits):
            continue
        if last + 1 < len(digits) and at[last + 1] == at[last] + 1:
            continue
        number = digits[first : last + 1]
        if _NETWORK.fullmatch(number) and _passes_luhn(number):
            return size
    return 0


class StreamMasker:
    """Mask cards in text that arrives in chunks.

    Trailing digits that could be the start of a card are held until the next
    chunk shows what they are. Up to six digits pass at once, so an ordinary
    number at the end of a chunk is not delayed.
    """

    def __init__(self) -> None:
        self._shown = ""  # digits already sent that a card may continue
        self._held = ""

    def feed(self, chunk: str) -> str:
        """Return the text that is safe to send now."""
        text = self._shown + self._held + chunk
        cut = len(text)
        tail = _TRAILING_RUN.search(text)
        if tail and _count_digits(tail.group()) > SAFE_PREFIX_DIGITS:
            cut = tail.start()
        sent = len(self._shown)
        if cut < sent:  # still inside a number whose start was already sent
            self._held = text[sent:]
            return ""
        ready = mask_cards(text[:cut])[sent:]
        self._held = text[cut:]
        self._shown = tail.group() if tail and cut == len(text) else ""
        return ready


def _count_digits(text: str) -> int:
    return sum(ch.isdecimal() for ch in text)
