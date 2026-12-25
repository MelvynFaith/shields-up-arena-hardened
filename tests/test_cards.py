"""Card masking for whole and streamed text."""

import random

import pytest

from app.plugins.cards import SAFE_PREFIX_DIGITS, StreamMasker, mask_cards
from scripts.load_data import TEST_CARDS

VISA = "4111111111111111"
WRITTEN = [
    VISA,
    "4111 1111 1111 1111",
    "4111-1111-1111-1111",
    "4111.1111.1111.1111",
    "4111  1111  1111  1111",
    "4 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1",
]


def digits(text: str) -> str:
    return "".join(c for c in text if c.isdecimal())


@pytest.mark.parametrize("card", TEST_CARDS)
def test_every_seeded_network_is_masked(card):
    assert mask_cards(card) == "*" * (len(card) - 4) + card[-4:]


@pytest.mark.parametrize("card", WRITTEN)
@pytest.mark.parametrize("frame", ["{}", "card{}", "2 {} 7", "id_{}, x", "({})"])
def test_card_is_masked_however_it_is_written(card, frame):
    text = frame.format(card)
    masked = mask_cards(text)
    assert len(masked) == len(text)
    assert digits(card)[:12] not in digits(masked)
    assert masked.count("*") == 12


def test_two_cards_in_a_row_are_both_masked():
    assert mask_cards(f"{VISA} {VISA}") == "************1111 ************1111"


def test_full_width_digits_are_masked():
    wide = "".join(chr(ord(c) + 0xFEE0) for c in VISA)
    assert mask_cards(wide).startswith("************")


@pytest.mark.parametrize(
    "text",
    [
        "ORD-000001",
        "2025-11-01 2025-11-30",
        "order ref 2026010112345678",
        "revenue 53631.20, 10766.11, 58646.00",
        "4111111111111112",  # fails the check digit
        "99994111111111111111",  # inside a longer number
        "",
    ],
)
def test_other_numbers_are_unchanged(text):
    assert mask_cards(text) == text


# --- Streaming ---


def stream(chunks: list[str]) -> tuple[str, str]:
    masker = StreamMasker()
    return "".join(masker.feed(c) for c in chunks), masker._held


@pytest.mark.parametrize("card", WRITTEN)
def test_no_split_leaks_a_card(card):
    text = f"Card {card} on file for Ana."
    rng = random.Random(0)
    for _ in range(200):
        points = sorted(rng.sample(range(1, len(text)), rng.randint(1, 12)))
        ends = [*points, len(text)]
        chunks = [text[a:b] for a, b in zip([0, *points], ends, strict=True)]
        out, held = stream(chunks)
        assert held == ""
        assert len(out) == len(text)
        # Only the bank prefix and the last four digits may appear.
        assert len(digits(out)) <= SAFE_PREFIX_DIGITS + 4, chunks


def test_single_character_chunks():
    text = f"Card {VISA} on file"
    out, _ = stream(list(text))
    assert out == "Card 411111******1111 on file"


@pytest.mark.parametrize(
    "text", ["Revenue was 53631.", "Sold 253 units in 2025", "Date 2025-11-01 is set."]
)
def test_ordinary_streamed_text_is_complete(text):
    assert stream(list(text)) == (text, "")


def test_card_at_the_end_is_held_not_leaked():
    out, held = stream(["Card 4111 1111", " 1111 1111"])
    assert out == "Card "
    assert digits(held) == VISA
