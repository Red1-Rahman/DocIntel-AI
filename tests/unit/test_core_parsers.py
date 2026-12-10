from datetime import date
from decimal import Decimal

import pytest

from docintel.core.dates import parse_date
from docintel.core.numbers import parse_amount


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1,234.56", "1234.56"),
        ("1.234,56", "1234.56"),
        ("1,234", "1234"),
        ("1 234,56", "1234.56"),
        ("1'234.56", "1234.56"),
        ("1\u2019234.56", "1234.56"),
        ("$1,234.56", "1234.56"),
        ("€ 1.234,56", "1234.56"),
        ("(123.00)", "-123.00"),
        ("123.00-", "-123.00"),
        ("-42.00", "-42.00"),
        ("1.234.567", "1234567"),
        ("1,234,567", "1234567"),
        ("12,50", "12.50"),
        ("0", "0"),
    ],
)
def test_parse_amount_formats(raw: str, expected: str) -> None:
    assert parse_amount(raw) == Decimal(expected)


@pytest.mark.parametrize("raw", ["", "abc", "12x", "NaN", "Infinity", "(10", "1.2.3.4", "."])
def test_parse_amount_rejects_invalid(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_amount(raw)


@pytest.mark.parametrize(
    ("raw", "expected", "ambiguous"),
    [
        ("2025-03-04", date(2025, 3, 4), False),
        ("31/12/2025", date(2025, 12, 31), False),
        ("12/31/2025", date(2025, 12, 31), False),
        ("03/04/2025", date(2025, 4, 3), True),
        ("13/04/2025", date(2025, 4, 13), False),
    ],
)
def test_parse_date_formats(raw: str, expected: date, ambiguous: bool) -> None:
    parsed = parse_date(raw)
    assert parsed.value == expected
    assert parsed.ambiguous is ambiguous


@pytest.mark.parametrize(
    "raw", ["", "2025-02-30", "31/31/2025", "31/02/2025", "1-2-2025", "no date"]
)
def test_parse_date_rejects_invalid(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_date(raw)
