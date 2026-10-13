"""Phase 3 financial engine: exact money parsing, the Money type and integer-only ratios."""

from __future__ import annotations

import random
from dataclasses import FrozenInstanceError
from decimal import Decimal

import pytest

from books_support import round_ratio
from gambit.books.contracts import Money
from gambit.books.metrics import ratio
from gambit.books.normalize import AmountError, parse_amount, to_minor


@pytest.mark.parametrize(
    "text, expected",
    [
        ("1234.50", Decimal("1234.50")),
        ("1,234.50", Decimal("1234.50")),
        ("$1,234.50", Decimal("1234.50")),
        ("-1,234.50", Decimal("-1234.50")),
        ("(1,234.50)", Decimal("-1234.50")),
        ("($1,234.50)", Decimal("-1234.50")),
        ("-$5", Decimal("-5")),
        ("1,000,000", Decimal("1000000")),
        (".5", Decimal("0.5")),
        ("  42  ", Decimal("42")),
        ("0", Decimal("0")),
        ("0.00", Decimal("0")),
        ("(0.00)", Decimal("0")),
        ("-0", Decimal("0")),
    ],
)
def test_parse_amount_accepts_unambiguous_forms(text, expected):
    assert parse_amount(text) == expected


def test_parse_amount_keeps_blank_distinct_from_zero():
    assert parse_amount("") is None
    assert parse_amount("   ") is None
    assert parse_amount("0") is not None
    assert parse_amount("0") == 0


@pytest.mark.parametrize(
    "bad",
    ["=1+1", "12x", "1.2.3", "1,23", "1,2345", "1.234,56", "--5", "(-5)", "5-", "EUR 5", "\u20ac5",
     "1e3", "NaN", "Infinity", "-", "$", "()", "1 000", "+5", "0x10", "\u0661\u0662\u0663",
     "1,234,5", "9" * 60],
)
def test_parse_amount_rejects_ambiguous_or_unsafe_text(bad):
    with pytest.raises(AmountError) as caught:
        parse_amount(bad)
    assert caught.value.code == "INVALID_AMOUNT"


def test_parse_amount_never_returns_a_float():
    assert type(parse_amount("1,234.56")) is Decimal


@pytest.mark.parametrize(
    "value, scale, minor",
    [
        (Decimal("1.50"), 1, 150),
        (Decimal("-1234.56"), 1, -123456),
        (Decimal("0"), 1, 0),
        (Decimal("1.2345"), 1_000, 123_450),  # thousands
        (Decimal("1.23456"), 1_000, 123_456),
        (Decimal("2"), 1_000_000, 200_000_000),  # millions
        (Decimal("1.500"), 1, 150),  # trailing zeros are not excess precision
    ],
)
def test_to_minor_is_exact_for_declared_units(value, scale, minor):
    assert to_minor(value, scale, "USD") == minor


@pytest.mark.parametrize(
    "value, scale", [(Decimal("1.005"), 1), (Decimal("0.001"), 1), (Decimal("1.234567"), 1_000)]
)
def test_to_minor_refuses_to_round(value, scale):
    with pytest.raises(AmountError) as caught:
        to_minor(value, scale, "USD")
    assert caught.value.code == "EXCESS_PRECISION"


def test_to_minor_rejects_amounts_outside_the_supported_range():
    with pytest.raises(AmountError) as caught:
        to_minor(Decimal("10000000000000.01"), 1, "USD")
    assert caught.value.code == "INVALID_AMOUNT"


def test_money_rejects_floats_bools_and_unsupported_currency():
    with pytest.raises(TypeError):
        Money(1.5, "USD")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        Money(True, "USD")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Money(100, "JPY")  # GBP and EUR are supported since 2026-10-12


def test_money_is_immutable():
    amount = Money(100, "USD")
    with pytest.raises((FrozenInstanceError, AttributeError)):
        amount.minor = 5  # type: ignore[misc]


def test_money_formatting_is_exact():
    assert Money(9_500_000, "USD").format() == "95000.00"
    assert Money(0, "USD").format() == "0.00"
    assert Money(5, "USD").format() == "0.05"
    assert Money(-3_000_000, "USD").format() == "-30000.00"
    assert Money(9_500_000, "USD").display() == "$95,000.00"
    assert Money(-120_000, "USD").display() == "-$1,200.00"
    huge = Money(10**15, "USD")
    assert huge.format() == "10000000000000.00"  # no scientific notation, no lost digits


def test_ratio_golden_values_and_half_even_rounding():
    assert format(ratio(6_000_000, 9_500_000), "f") == "0.631579"
    assert format(ratio(-1, 3), "f") == "-0.333333"
    assert format(ratio(0, 5), "f") == "0.000000"
    # exact ties round to the even neighbour
    assert format(ratio(1, 2_000_000), "f") == "0.000000"
    assert format(ratio(3, 2_000_000), "f") == "0.000002"


def test_ratio_requires_a_positive_denominator():
    for denominator in (0, -5):
        with pytest.raises(ValueError):
            ratio(1, denominator)


def test_ratio_matches_an_independent_fraction_oracle_on_seeded_random_cases():
    rng = random.Random(20240607)
    for _ in range(2000):
        numerator = rng.randint(-10**9, 10**9)
        denominator = rng.randint(1, 10**9)
        assert format(ratio(numerator, denominator), "f") == round_ratio(numerator, denominator)
