"""Money, date and percent formatting shared by renderers and the gold builder."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from docintel.dataset.models import Currency, NumberStyle

CENT = Decimal("0.01")

SYMBOLS: dict[Currency, str] = {"USD": "$", "EUR": "€", "GBP": "£", "BDT": "BDT "}

_SWAP_TO_EU = str.maketrans({",": "\x00", ".": ","})


def quantize_money(value: Decimal) -> Decimal:
    """Round to cents, half up, so totals are stable across platforms."""

    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def format_amount(value: Decimal, style: NumberStyle) -> str:
    """Format ``1234.5`` as ``1,234.50`` (US) or ``1.234,50`` (EU)."""

    text = f"{quantize_money(value):,.2f}"
    if style == "us":
        return text
    return text.translate(_SWAP_TO_EU).replace("\x00", ".")


def format_money(value: Decimal, currency: Currency, style: NumberStyle) -> str:
    return f"{SYMBOLS[currency]}{format_amount(value, style)}"


def format_date(value: date, style: NumberStyle) -> str:
    """Format a date as ``03/14/2026`` (US) or ``14.03.2026`` (EU)."""

    return value.strftime("%m/%d/%Y") if style == "us" else value.strftime("%d.%m.%Y")


def format_percent(value: Decimal) -> str:
    if value == value.to_integral_value():
        return f"{int(value)}%"
    return f"{value.normalize():f}%"
